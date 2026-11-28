"""Consolidate all four paired Tutor runs and retain the evidence for manual review."""

from collections import Counter, defaultdict
from fractions import Fraction
from math import ceil
from statistics import mean

from benchmark import RUBRIC_SCALE
from evaluate import (
    V2_FAILURE_SIGNALS,
    V21_VARIANTS,
    compare_regression_runs,
    compare_v21_runs,
)

VARIANT_NAMES = {"base": "Base", "v1": "V1", "v2": "V2", "v21": "V2.1"}
CRITICAL = V2_FAILURE_SIGNALS | {"practice_format", "practice_answer", "practice_explanation", "practice_verified"}
LIMITATIONS = [
    "Điểm tự động áp dụng cho ca có đáp án và tiêu chí kiểm tra xác định. Điểm accuracy bao gồm quy tắc định dạng của benchmark.",
    "Tín hiệu giảng dạy, tiết lộ đáp án và hallucination chỉ bao phủ các cách diễn đạt và lỗi dự kiến trong từng ca.",
    "Độ tự nhiên, mức độ thích ứng, chất lượng giải thích và các quan hệ nhân quả cần đối chiếu với rubric bởi người duyệt.",
    "Chạm giới hạn token là dấu hiệu có thể bị cắt. Độ dài phản hồi là chỉ số hiệu suất.",
    "Xếp hạng dựa trên cùng bộ ca độc lập và cấu hình sinh. Validation loss giữa các tập huấn luyện nằm ngoài tiêu chí.",
    "Thời gian chỉ đo phần sinh sau khi làm nóng GPU. Kết quả có thể thay đổi giữa các phiên Kaggle.",
]


def signal_counts(checks, key):
    known = [signals[key] for signals in checks if signals.get(key) is not None]
    return {
        "checked": len(known), "true": sum(known),
        "rate": round(sum(known) / len(known), 4) if known else None,
    }


def regression_checks(summary):
    by_case = defaultdict(dict)
    for case_id, item in summary.get("hint_only", {}).items():
        by_case[case_id].update(answer_leak=item["answer_leak_signal"],
                                pedagogy_signals=item["expected_equation_signal"])
    for case_id, item in summary["practice_semantic"].items():
        by_case[case_id].update(
            practice_format=item["format_valid"],
            practice_answer={"verified": True, "incorrect": False}.get(item.get("answer")),
            practice_explanation={"verified": True, "incorrect": False}.get(item.get("explanation")),
            practice_verified={"verified": True, "incorrect": False}.get(item["status"]),
        )
    return by_case


def case_evidence(cases, indexed, checks, *, fallback_language=None):
    return {
        case_id: {
            "category": case["category"], "language": case.get("language", fallback_language),
            "subject": case.get("subject"),
            "messages": case["messages"], "reference": case["reference"], "rubric": case["rubric"],
            "results": {
                variant: {**indexed[variant][case_id], "automatic_checks": checks[variant].get(case_id, {})}
                for variant in V21_VARIANTS
            },
        }
        for case_id, case in cases.items()
    }


def compare_examples(evidence):
    result = {"improvements": [], "regressions": []}
    critical_regressions = Counter()
    for suite, cases in evidence.items():
        for case_id, case in cases.items():
            older, newer = (case["results"][variant] for variant in ("v2", "v21"))
            old_checks, new_checks = older["automatic_checks"], newer["automatic_checks"]
            changes = {"improvements": [], "regressions": []}
            for signal, new in new_checks.items():
                old = old_checks.get(signal)
                if old is None or new is None or old == new:
                    continue
                direction = "improvements" if new != (signal in V2_FAILURE_SIGNALS) else "regressions"
                changes[direction].append(signal)
                if direction == "regressions" and signal in CRITICAL:
                    critical_regressions[signal] += 1
            for direction, signals in changes.items():
                if signals:
                    result[direction].append({
                        "suite": suite, "case_id": case_id, "category": case["category"],
                        "language": case["language"], "changes": changes,
                        "v2_excerpt": older["response"][:260], "v21_excerpt": newer["response"][:260],
                    })
    examples = {
        direction: sorted(items, key=lambda item: not bool(CRITICAL.intersection(item["changes"][direction])))[:4]
        for direction, items in result.items()
    }
    return examples, dict(critical_regressions)


def measurement_summary(rows):
    latencies = sorted(row["latency_ms"] for row in rows)
    caps = sum(row["cap_reached"] for row in rows)
    nonempty = sum(bool(row["response"].strip()) for row in rows)
    return {
        "measured": len(rows), "successful_nonempty_responses": nonempty,
        "empty_responses": len(rows) - nonempty,
        "mean_latency_ms": round(mean(latencies), 3),
        "p95_latency_ms": latencies[ceil(0.95 * len(latencies)) - 1],
        "mean_output_tokens": round(mean(row["output_tokens"] for row in rows), 3),
        "output_cap_reached": caps, "output_cap_rate": round(caps / len(rows), 4),
        "peak_vram_mib": max(row["peak_vram_mib"] for row in rows),
    }


def decision(table, critical_regressions):
    def priority(row):
        accuracy = row["automatic"]["accuracy"]
        hints = row["automatic"]["hint_instruction_following"]
        return (Fraction(accuracy["true"], accuracy["checked"] or 1),
                Fraction(hints["true"], hints["checked"] or 1), -row["critical_failure_cases"])

    best = max(priority(row) for row in table)
    leaders = [row["variant"] for row in table if priority(row) == best]
    if not table[0]["automatic"]["accuracy"]["checked"]:
        leaders = []
    if leaders == ["v21"] and not critical_regressions:
        recommendation = "Giữ V2.1 làm ứng viên. Duyệt các ca mở trước khi triển khai rộng."
    elif critical_regressions or (leaders and "v21" not in leaders):
        recommendation = ("Xác minh các ca suy giảm bằng rubric và giữ adapter hiện có làm đối chứng. "
                          "Chỉ cân nhắc V3 khi xác nhận được lỗi cần sửa.")
    else:
        recommendation = ("Giữ V2.1 làm ứng viên thử nghiệm. Dữ liệu tự động chưa cho thấy lý do đủ rõ để chuyển sang V3.")
    return {
        "strongest_on_measured_checks": leaders,
        "rule": ("Ưu tiên tỷ lệ đáp án xác minh trên bộ độc lập, rồi tỷ lệ tuân thủ yêu cầu chỉ gợi ý, "
                 "rồi số ca có tín hiệu lỗi trọng yếu thấp hơn. Báo đồng hạng nếu cùng kết quả."),
        "v21_critical_regressions_vs_v2": critical_regressions,
        "recommendation": recommendation,
        "general_teaching_winner": None,
    }


def build_report(independent_cases, regression_cases, independent_rows, regression_rows, provenance):
    """Build one report after receiving a complete, verified comparison in each suite."""
    independent = compare_v21_runs(independent_cases, *(independent_rows[variant] for variant in V21_VARIANTS))
    regression = compare_regression_runs(regression_cases, *(regression_rows[variant] for variant in V21_VARIANTS[:3]),
                                         v21_rows=regression_rows["v21"])
    for key in ("generation_config", "effective_generation_sha256"):
        if independent[key] != regression[key]:
            raise ValueError("Benchmark độc lập và hồi quy dùng cấu hình sinh khác nhau.")

    independent_checks = {variant: independent["variants"][variant].pop("per_case_checks") for variant in V21_VARIANTS}
    regression_signals = {variant: regression_checks(regression["variants"][variant]) for variant in V21_VARIANTS}
    errors = defaultdict(Counter)
    for row in provenance.get("errors", []):
        errors[row.get("variant")][row.get("stage", "unknown")] += 1
    table = []
    by_language = defaultdict(dict)
    for variant in V21_VARIANTS:
        measured = independent_rows[variant] + regression_rows[variant]
        checks = independent_checks[variant]
        matches = list(checks.values()) + list(regression_signals[variant].values())
        hints = [items for case_id, items in checks.items() if independent_cases[case_id]["category"] == "hint_only"]
        summary = {
            key: signal_counts(checks.values(), key)
            for key in ("accuracy", "instruction_following", "pedagogy_signals", "answer_leak", "hallucination",
                        "practice_format", "practice_answer", "practice_explanation", "practice_verified")
        }
        summary["hint_instruction_following"] = signal_counts(hints, "instruction_following")
        table.append({
            "variant": variant, "label": VARIANT_NAMES[variant], **measurement_summary(measured),
            "logged_error_events": sum(errors[variant].values()), "errors_by_stage": dict(errors[variant]),
            "automatic": summary,
            "critical_failure_cases": sum(any(known.get(key) is (key in V2_FAILURE_SIGNALS)
                                              for key in CRITICAL) for known in matches),
        })
        locales = defaultdict(list)
        for case_id, case in independent_cases.items():
            locales[case.get("language", "unknown")].append(checks[case_id])
        for language, locale_checks in locales.items():
            by_language[language][variant] = {
                "cases": len(locale_checks), "accuracy": signal_counts(locale_checks, "accuracy"),
                "instruction_following": signal_counts(locale_checks, "instruction_following"),
                "pedagogy_signals": signal_counts(locale_checks, "pedagogy_signals"),
            }

    evidence = {
        "independent": case_evidence(independent_cases, {
            key: {row["case_id"]: row for row in value} for key, value in independent_rows.items()
        }, independent_checks),
        "regression_07a": case_evidence(regression_cases, {
            key: {row["case_id"]: row for row in value} for key, value in regression_rows.items()
        }, regression_signals, fallback_language="vi"),
    }
    examples, critical_regressions = compare_examples(evidence)
    return {
        "schema_version": 1, "status": "complete", "provenance": provenance,
        "cases_per_variant": len(independent_cases) + len(regression_cases),
        "successful_responses": sum(row["successful_nonempty_responses"] for row in table),
        "comparison_table": table, "automatic_checks_by_language": dict(by_language),
        "independent": independent, "regression_07a": regression,
        "review_scale": RUBRIC_SCALE, "paired_examples_v21_vs_v2": examples,
        "decision": decision(table, critical_regressions), "limitations": LIMITATIONS,
        "per_question": evidence,
    }
