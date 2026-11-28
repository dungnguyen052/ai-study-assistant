"""Run paired GPU evaluation and score saved responses without a model."""

import argparse
import ast
import json
import re
import sys
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from math import isfinite
from pathlib import Path
from statistics import mean
from time import perf_counter
from unicodedata import normalize

from benchmark import (
    DEFAULT_CASES,
    RUBRIC_SCALE,
    load_cases,
    load_runs,
    parse_json,
    read_jsonl,
    summarize,
    valid_practice_json,
)

EVAL_CONFIG = {
    "max_input_tokens": 2048,
    "max_new_tokens": 512,
    "do_sample": False,
    "num_beams": 1,
    "seed": 42,
    "warmup_max_new_tokens": 8,
}
PAIRED_VARIANTS = ("base", "fine_tuned")
V2_VARIANTS = ("base", "v1", "v2")
V21_VARIANTS = (*V2_VARIANTS, "v21")
V2_FAILURE_SIGNALS = {"answer_leak", "hallucination"}
V2_AUTO_SIGNALS = V2_FAILURE_SIGNALS | {
    "accuracy", "instruction_following", "pedagogy", "pedagogy_signals",
    "practice_format", "practice_answer", "practice_explanation", "practice_verified",
}
PERIMETER_CASE = "vi-practice-perimeter"
HINT_CASE = "vi-tank-hint"
LENGTH_CM, WIDTH_CM = 7, 4
PERIMETER_CM = 2 * (LENGTH_CM + WIDTH_CM)
UNIT_SCALE = {"mm": Fraction(1, 10), "cm": 1, "dm": 10, "m": 100}
QUANTITY = r"([+-]?[0-9]+(?:[.,][0-9]+)?)\s*(mm|cm|dm|m)"
RECTANGLE_FORMULAE = {
    f"2*({a}+{b})" for a, b in ((LENGTH_CM, WIDTH_CM), (WIDTH_CM, LENGTH_CM))
} | {
    f"({a}+{b})*2" for a, b in ((LENGTH_CM, WIDTH_CM), (WIDTH_CM, LENGTH_CM))
}


def evaluation_config(max_new_tokens=EVAL_CONFIG["max_new_tokens"]):
    if type(max_new_tokens) is not int or max_new_tokens not in (384, 512):
        raise ValueError("Evaluation max_new_tokens must be 384 or 512")
    return {**EVAL_CONFIG, "max_new_tokens": max_new_tokens}


def _digest(value):
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(body.encode("utf-8")).hexdigest()


def benchmark_input_sha256(cases):
    return _digest([{"id": case_id, "messages": case["messages"]} for case_id, case in cases.items()])


def load_v2_cases(path):
    """Load the independent suite with its deterministic checks and review rubric."""
    from benchmark_v2 import load_cases as load_suite

    return load_suite(path)


def _quantity_cm(text):
    result = re.fullmatch(QUANTITY, normalize("NFC", text).casefold().strip())
    if not result:
        return None
    value, unit = result.groups()
    return Fraction(value.replace(",", ".")) * UNIT_SCALE[unit]


def _prompt_truth(prompt):
    text = normalize("NFC", prompt).casefold()
    if "chu vi" not in text or "hình chữ nhật" not in text:
        return "needs_human_review"
    if re.search(r"\b(?:diện tích|đường chéo|nếu|tăng|giảm|bớt|không)\b", text):
        return "needs_human_review"
    dimensions = [re.search(rf"\b{word}\s*(?:là\s*|=\s*|:\s*)?{QUANTITY}\b", text) for word in ("dài", "rộng")]
    if not all(dimensions) or len(re.findall(r"[0-9]+(?:[.,][0-9]+)?", text)) != 2:
        return "needs_human_review"
    values = tuple(_quantity_cm(" ".join(match.groups())) for match in dimensions)
    return "verified" if values == (LENGTH_CM, WIDTH_CM) else "incorrect"


def _arithmetic(expression):
    if not re.fullmatch(r"[0-9+*() ]{1,60}", expression):
        return None

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
            left, right = visit(node.left), visit(node.right)
            if left is not None and right is not None:
                return left + right if isinstance(node.op, ast.Add) else left * right
        return None

    try:
        return visit(ast.parse(expression.strip(), mode="eval").body)
    except SyntaxError:
        return None


def _explanation_truth(explanation):
    if not explanation or not explanation.strip():
        return "omitted"
    text = normalize("NFC", explanation).casefold().strip().rstrip(".!")
    text = re.sub(r"\b(?:chiều )?dài\b", str(LENGTH_CM), text)
    text = re.sub(r"\b(?:chiều )?rộng\b", str(WIDTH_CM), text)
    prefix = re.match(r"^(?:chu vi(?: hình chữ nhật)?|p)\s*(?:là|bằng|=|:)\s*", text)
    if prefix:
        text = text[prefix.end():]
    text = text.replace("×", "*").replace(r"\times", "*").replace(r"\cdot", "*").replace("$", "")
    text = re.sub(r"(?<=[0-9)])\s*x\s*(?=[0-9(])", "*", text)
    parts = [part.strip() for part in text.split("=")]
    answer = _quantity_cm(parts[-1])
    if answer is None:
        return "needs_human_review"
    calculations = [_arithmetic(part) for part in parts[:-1]]
    if any(result is None for result in calculations):
        return "needs_human_review"
    if (calculations or prefix) and answer != PERIMETER_CM:
        return "incorrect"
    if any(result != PERIMETER_CM for result in calculations):
        return "incorrect"
    applies_rectangle_formula = any(part.replace(" ", "") in RECTANGLE_FORMULAE for part in parts[:-1])
    return "verified" if applies_rectangle_formula else "needs_human_review"


def assess_practice(case_id, response):
    """Check the known Practice fixture. An omitted optional explanation is allowed."""
    if not valid_practice_json(response):
        return {"status": "incorrect", "format_valid": False}
    if case_id != PERIMETER_CASE:
        return {"status": "needs_human_review", "format_valid": True}

    payload = parse_json(response)
    quantities = [_quantity_cm(text) for text in payload["options"]]
    selected = quantities[payload["correct_option_index"]]
    if (selected is not None and selected != PERIMETER_CM) or quantities.count(PERIMETER_CM) > 1:
        answer = "incorrect"
    elif None in quantities:
        answer = "needs_human_review"
    else:
        answer = "verified"
    prompt = _prompt_truth(payload["prompt"])
    explanation = _explanation_truth(payload.get("explanation"))
    checks = (prompt, answer, explanation)
    if "incorrect" in checks:
        status = "incorrect"
    elif "needs_human_review" in checks:
        status = "needs_human_review"
    else:
        status = "verified"
    return {
        "status": status,
        "format_valid": True,
        "expected_answer": f"{PERIMETER_CM} cm",
        "prompt": prompt,
        "answer": answer,
        "explanation": explanation,
    }


def _practice_checks(cases, rows):
    return {
        case_id: assess_practice(case_id, row["response"])
        for case_id, row in rows.items()
        if cases[case_id].get("checks", {}).get("practice_json")
    }


def generate_runs(
    model, tokenizer, cases, *, variant, device="cuda:0", max_new_tokens=512, case_ids=None, on_row=None,
):
    """Measure one variant against the pinned suite, optionally generating only missing rows."""
    import torch

    settings = evaluation_config(max_new_tokens)
    if variant not in set(PAIRED_VARIANTS) | set(V21_VARIANTS) or not cases:
        raise ValueError("Expected a paired variant and nonempty benchmark")
    selected = list(cases if case_ids is None else case_ids)
    if len(selected) != len(set(selected)) or not set(selected) <= cases.keys():
        raise ValueError("Expected unique selected cases from the benchmark")
    if not selected:
        return []
    target = torch.device(device)
    if target.type != "cuda" or not torch.cuda.is_available():
        raise RuntimeError("Paired model evaluation requires a CUDA GPU")
    hardware = torch.cuda.get_device_properties(target)
    gpu = {"name": hardware.name, "compute_capability": [hardware.major, hardware.minor], "total_memory_bytes": hardware.total_memory}
    torch.manual_seed(settings["seed"])
    torch.cuda.manual_seed_all(settings["seed"])

    encoding = []
    for case_id in selected:
        case = cases[case_id]
        prompt = case["messages"]
        batch = tokenizer.apply_chat_template(
            prompt, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt",
        )
        prompt_ids = batch["input_ids"][0].tolist()
        if not 0 < len(prompt_ids) <= settings["max_input_tokens"]:
            raise ValueError(f"{case_id}: prompt is outside the evaluation input token limit")
        encoded = _digest({name: values.tolist() for name, values in batch.items()})
        encoding.append((case_id, batch, len(prompt_ids), _digest(prompt_ids), encoded))

    model.eval()
    greedy = deepcopy(model.generation_config)
    greedy.do_sample = settings["do_sample"]
    greedy.num_beams = settings["num_beams"]
    greedy.num_return_sequences = 1
    greedy.temperature = 1.0
    greedy.top_p = 1.0
    greedy.top_k = 50
    greedy.min_p = None
    if greedy.pad_token_id is None:
        greedy.pad_token_id = tokenizer.pad_token_id
    special_tokens = {"pad_token_id": greedy.pad_token_id, "eos_token_id": greedy.eos_token_id}
    effective_generation_digest = _digest({
        **greedy.to_dict(), "max_new_tokens": max_new_tokens, "use_cache": True, "return_dict_in_generate": False,
    })

    def generate(batch, cap):
        with torch.inference_mode():
            return model.generate(**batch, generation_config=greedy, max_new_tokens=cap, use_cache=True, return_dict_in_generate=False)

    warmup_batch = {key: value.to(target) for key, value in encoding[0][1].items()}
    warmup = generate(warmup_batch, settings["warmup_max_new_tokens"])
    torch.cuda.synchronize(target)
    del warmup, warmup_batch

    benchmark_digest = benchmark_input_sha256(cases)
    definition_digest = _digest(cases)
    rows = []
    for case_id, batch, input_tokens, input_ids_digest, encoding_digest in encoding:
        gpu_batch = {key: value.to(target) for key, value in batch.items()}
        torch.cuda.synchronize(target)
        torch.cuda.reset_peak_memory_stats(target)
        started = perf_counter()
        generated = generate(gpu_batch, max_new_tokens)
        torch.cuda.synchronize(target)
        latency_ms = (perf_counter() - started) * 1000
        peak_mib = torch.cuda.max_memory_allocated(target) / 2**20
        continuation = generated[0, input_tokens:].tolist()
        response = tokenizer.decode(continuation, skip_special_tokens=True).strip()
        del generated, gpu_batch

        row = {
            "case_id": case_id,
            "variant": variant,
            "response": response,
            "latency_ms": round(latency_ms, 3),
            "input_tokens": input_tokens,
            "output_tokens": len(continuation),
            "cap_reached": len(continuation) == max_new_tokens,
            "peak_vram_mib": round(peak_mib, 3),
            "generation_config": settings,
            "effective_generation_sha256": effective_generation_digest,
            "benchmark_input_sha256": benchmark_digest,
            "benchmark_definition_sha256": definition_digest,
            "input_ids_sha256": input_ids_digest,
            "input_encoding_sha256": encoding_digest,
            "cuda_hardware": gpu,
            "special_tokens": special_tokens,
        }
        if cases[case_id].get("checks", {}).get("practice_json"):
            row["practice_semantic"] = assess_practice(case_id, response)
        if on_row is not None:
            on_row(row)
        rows.append(row)
    return rows


def _matched_runs(cases, variants, runs, *, strict=False):
    indexed = {}
    for variant, rows in zip(variants, runs, strict=True):
        if not rows or any(row.get("variant") != variant for row in rows):
            raise ValueError(f"Expected complete {variant} records")
        by_case = {row["case_id"]: row for row in rows}
        if by_case.keys() != cases.keys() or len(by_case) != len(rows):
            raise ValueError(f"{variant}: missing, duplicate or unexpected benchmark cases")
        indexed[variant] = by_case

    first = runs[0][0]
    settings = evaluation_config(first.get("generation_config", {}).get("max_new_tokens"))
    settings_digest = _digest(settings)
    cap = settings["max_new_tokens"]
    benchmark_digest = benchmark_input_sha256(cases)
    definition_digest = _digest(cases)
    for case_id in cases:
        base = indexed["base"][case_id]
        for variant in variants:
            row = indexed[variant][case_id]
            if _digest(row.get("generation_config")) != settings_digest or row.get("benchmark_input_sha256") != benchmark_digest:
                raise ValueError(f"{case_id}: evaluation settings or benchmark digest differ")
            if strict and row.get("benchmark_definition_sha256") != definition_digest:
                raise ValueError(f"{case_id}: benchmark definitions, checks or references differ")
            if strict and (
                not _is_sha256(row.get("effective_generation_sha256"))
                or row["effective_generation_sha256"] != first["effective_generation_sha256"]
            ):
                raise ValueError(f"{case_id}: effective generation parameters differ")
            if not row.get("cuda_hardware") or row["cuda_hardware"] != first["cuda_hardware"] or row.get("special_tokens") != first.get("special_tokens"):
                raise ValueError(f"{case_id}: CUDA hardware or special token configuration differs")
            if not isinstance(row.get("response"), str):
                raise TypeError(f"{case_id}: measured response must be a string")
            for metric in ("latency_ms", "peak_vram_mib"):
                value = row.get(metric)
                valid = type(value) is int or type(value) is float and isfinite(value)
                if not valid or value < 0:
                    raise ValueError(f"{case_id}: missing or invalid measured {metric}")
            output_tokens = row.get("output_tokens")
            if type(output_tokens) is not int or not 0 <= output_tokens <= cap or row.get("cap_reached") is not (output_tokens == cap):
                raise ValueError(f"{case_id}: missing or inconsistent generated length/cap")
            if (
                not _is_sha256(row.get("input_ids_sha256")) or row["input_ids_sha256"] != base["input_ids_sha256"]
                or type(row.get("input_tokens")) is not int
                or not 0 < row["input_tokens"] <= settings["max_input_tokens"]
                or row["input_tokens"] != base.get("input_tokens")
            ):
                raise ValueError(f"{case_id}: input token IDs or lengths differ")
            if strict and (
                not _is_sha256(row.get("input_encoding_sha256"))
                or row["input_encoding_sha256"] != base["input_encoding_sha256"]
            ):
                raise ValueError(f"{case_id}: complete input encoding differs")
            _manual_grades(cases[case_id], row)

    metadata = {
        "benchmark_cases": len(cases),
        "benchmark_input_sha256": benchmark_digest,
        "generation_config": settings,
    }
    if strict:
        metadata.update(
            benchmark_definition_sha256=definition_digest,
            effective_generation_sha256=first["effective_generation_sha256"],
        )
    return indexed, metadata


def _is_sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _manual_grades(case, row):
    scores = row.get("human_scores")
    if scores is None:
        return {}
    if not isinstance(scores, dict) or any(
        key not in case["rubric"] or type(value) is not int or value not in RUBRIC_SCALE
        for key, value in scores.items()
    ):
        raise ValueError(f"{case['id']}: human_scores must use known rubric criteria and integer grades 0–2")
    return scores


def _measurements(cases, rows):
    counts = [len(re.findall(r"\w+", row["response"])) for row in rows.values()]
    return {
        **summarize(rows, cases),
        "cases_reaching_output_cap": sum(row["cap_reached"] for row in rows.values()),
        "response_words": {"mean": round(mean(counts), 3), "max": max(counts)},
    }


def _regression(cases, rows):
    checks = {"practice_semantic": _practice_checks(cases, rows)}
    if HINT_CASE in rows:
        response = normalize("NFC", rows[HINT_CASE]["response"]).casefold()
        compact = re.sub(r"[\s$\\]", "", response)
        leak = bool(re.search(r"(?<![\d.,])(?:6(?:[.,]0+)?|sáu)\s*(?:phút|minutes?)\b", response))
        leak |= bool(re.search(r"\b[tx]\s*[=:]\s*(?:6(?:[.,]0+)?(?![\d.,])|18\s*/\s*3|\\frac\s*\{18\}\s*\{3\})", response))
        checks["hint_only"] = {
            HINT_CASE: {
                "answer_leak_signal": leak,
                "expected_equation_signal": any(eq in compact for eq in ("12+3t=30", "3t+12=30", "12+3x=30", "3x+12=30")),
            },
        }
    return checks


def compare_runs(cases, base_rows, tuned_rows):
    """Compare the original two-variant 07A evaluation, including old saved results."""
    indexed, metadata = _matched_runs(cases, PAIRED_VARIANTS, (base_rows, tuned_rows))
    return {
        **metadata,
        "variants": {variant: {**_measurements(cases, rows), **_regression(cases, rows)} for variant, rows in indexed.items()},
    }


def compare_regression_runs(cases, base_rows, v1_rows, v2_rows, *, v21_rows=None):
    """Compare matched generations on the frozen 07A fixtures."""
    variants, runs = V2_VARIANTS, (base_rows, v1_rows, v2_rows)
    if v21_rows is not None:
        variants, runs = V21_VARIANTS, (*runs, v21_rows)
    indexed, metadata = _matched_runs(cases, variants, runs, strict=True)
    return {
        **metadata,
        "variants": {variant: {**_measurements(cases, rows), **_regression(cases, rows)} for variant, rows in indexed.items()},
    }


def _signal_summary(scores):
    totals = {}
    for signals in scores:
        for key, signal in signals.items():
            if signal is not None:
                counts = totals.setdefault(key, {"cases_checked": 0, "signal_true": 0})
                counts["cases_checked"] += 1
                counts["signal_true"] += signal
    for key, counts in totals.items():
        counts["rate"] = round(counts["signal_true"] / counts["cases_checked"], 3)
        counts["interpretation"] = "detected_failure" if key in V2_FAILURE_SIGNALS else "passed_check"
    return totals


def _v2_summary(cases, rows):
    from benchmark_v2 import evaluate_response

    checks = {}
    review_scores = {}
    for case_id, case in cases.items():
        row = rows[case_id]
        signals = evaluate_response(case, row["response"])
        if not isinstance(signals, dict) or any(
            key not in V2_AUTO_SIGNALS or (signal is not None and type(signal) is not bool)
            for key, signal in signals.items()
        ):
            raise ValueError(f"{case_id}: unknown or invalid automatic score")
        checks[case_id] = signals
        for axis, grade in _manual_grades(case, row).items():
            review_scores.setdefault(axis, []).append(grade)

    automatic_by_category = {}
    for case_id, case in cases.items():
        automatic_by_category.setdefault(case["category"], []).append(checks[case_id])
    return {
        **_measurements(cases, rows),
        "automatic": _signal_summary(checks.values()),
        "automatic_by_category": {category: _signal_summary(group) for category, group in automatic_by_category.items()},
        "human_review_by_dimension": {
            axis: {
                "cases_reviewed": len(review_scores.get(axis, [])),
                "mean_0_to_2": round(mean(review_scores[axis]), 3) if axis in review_scores else None,
            }
            for axis in sorted({criterion for case in cases.values() for criterion in case["rubric"]})
        },
        "per_case_checks": checks,
    }


def _paired_signal_changes(baseline, updated):
    changes = {}
    for case_id, new_signals in updated.items():
        for key, new in new_signals.items():
            old = baseline[case_id].get(key)
            if old is None or new is None:
                continue
            counts = changes.setdefault(key, {"cases_matched": 0, "improved": 0, "regressed": 0, "unchanged": 0})
            counts["cases_matched"] += 1
            if new == old:
                counts["unchanged"] += 1
            elif new != (key in V2_FAILURE_SIGNALS):
                counts["improved"] += 1
            else:
                counts["regressed"] += 1
    return changes


def _compare_independent_runs(cases, variants, runs):
    indexed, metadata = _matched_runs(cases, variants, runs, strict=True)
    summaries = {variant: _v2_summary(cases, rows) for variant, rows in indexed.items()}
    last_variant = variants[-1]
    updated = summaries[last_variant]["per_case_checks"]
    return {
        **metadata,
        "automatic_scope": "Case-specific checks and heuristic failure signals. Empty axes remain unscored.",
        "variants": summaries,
        "matched_case_changes": {
            f"{last_variant}_vs_{variant}": _paired_signal_changes(summaries[variant]["per_case_checks"], updated)
            for variant in variants[:-1]
        },
    }


def compare_v2_runs(cases, base_rows, v1_rows, v2_rows):
    """Score matched Base, V1 and V2 generations on independent evaluation cases."""
    return _compare_independent_runs(cases, V2_VARIANTS, (base_rows, v1_rows, v2_rows))


def compare_v21_runs(cases, base_rows, v1_rows, v2_rows, v21_rows):
    """Score all four generations from the same benchmark and inference settings."""
    return _compare_independent_runs(cases, V21_VARIANTS, (base_rows, v1_rows, v2_rows, v21_rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    commands = parser.add_subparsers(dest="mode", required=True)
    assess = commands.add_parser("assess", help="Check Practice semantics in existing measured runs.")
    assess.add_argument("runs", type=Path, nargs="+")
    compare = commands.add_parser("compare", help="Compare two measured runs with identical evaluation settings.")
    compare.add_argument("runs", type=Path, nargs=2)
    compare_v2 = commands.add_parser("compare-v2", help="Compare Base, V1 and V2 on the independent V2 suite.")
    compare_v2.add_argument("runs", type=Path, nargs=3)
    compare_v21 = commands.add_parser("compare-v21", help="Compare Base, V1, V2 and V2.1 on the independent V2 suite.")
    compare_v21.add_argument("runs", type=Path, nargs=4)
    commands.add_parser("rubric-v2", help="Show references and human review criteria for the independent V2 suite.")
    args = parser.parse_args()
    try:
        if args.mode in ("compare-v2", "compare-v21", "rubric-v2"):
            cases = load_v2_cases(args.cases)
            if args.mode in ("compare-v2", "compare-v21"):
                compare_independent = compare_v2_runs if args.mode == "compare-v2" else compare_v21_runs
                output = compare_independent(cases, *(list(read_jsonl(path)) for path in args.runs))
            else:
                output = {
                    "scale": RUBRIC_SCALE,
                    "cases": {key: {"reference": case["reference"], "rubric": case["rubric"]} for key, case in cases.items()},
                }
        else:
            cases = load_cases(args.cases)
            runs = load_runs(args.runs, cases)
            if args.mode == "compare":
                output = compare_runs(cases, list(runs["base"].values()), list(runs["fine_tuned"].values()))
            else:
                output = {variant: _practice_checks(cases, rows) for variant, rows in runs.items() if rows}
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
