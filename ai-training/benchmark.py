"""Validate benchmark fixtures and summarize measured, optionally reviewed JSONL runs."""

import argparse
import json
import sys
from math import isfinite
from pathlib import Path
from statistics import mean
from unicodedata import normalize

DEFAULT_CASES = Path(__file__).with_name("benchmark.vi.jsonl")
VARIANTS = ("base", "fine_tuned", "base_rag", "fine_tuned_rag")
METRICS = ("latency_ms", "input_tokens", "output_tokens", "peak_vram_mib")
RUBRIC_SCALE = {
    0: "Không đạt hoặc có lỗi trọng yếu.",
    1: "Đạt một phần nhưng còn thiếu sót đáng kể.",
    2: "Đạt đầy đủ tiêu chí.",
}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def parse_json(value):
    return json.loads(value, object_pairs_hook=unique_object, parse_constant=reject_constant)


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            try:
                value = parse_json(line)
                if not isinstance(value, dict):
                    raise TypeError("Expected a JSON object")
                yield value
            except (TypeError, ValueError) as error:
                raise ValueError(f"{path}:{number}: {error}") from error


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def unique_ids(value):
    return isinstance(value, list) and all(nonblank(item) for item in value) and len(set(value)) == len(value)


def load_cases(path):
    cases = {}
    for case in read_jsonl(path):
        case_id = case.get("id")
        if not nonblank(case_id) or case_id in cases:
            raise ValueError(f"{path}: case IDs must be nonempty and unique")
        if not nonblank(case.get("category")) or not nonblank(case.get("reference")):
            raise ValueError(f"{case_id}: category and reference are required")
        messages = case.get("messages")
        if not isinstance(messages, list) or len(messages) != 2:
            raise ValueError(f"{case_id}: expected one system message and one user message")
        for message, role in zip(messages, ("system", "user")):
            if (
                not isinstance(message, dict) or set(message) != {"role", "content"}
                or message["role"] != role or not nonblank(message["content"])
            ):
                raise ValueError(f"{case_id}: invalid benchmark {role} message")
        rubric = case.get("rubric")
        if not isinstance(rubric, dict) or not rubric or not all(nonblank(key) and nonblank(value) for key, value in rubric.items()):
            raise ValueError(f"{case_id}: expected nonempty human review criteria")
        checks = case.get("checks", {})
        if not isinstance(checks, dict) or set(checks) - {"practice_json"} or type(checks.get("practice_json", False)) is not bool:
            raise ValueError(f"{case_id}: unknown or invalid mechanical checks")
        sources = case.get("rag_sources", [])
        if not isinstance(sources, list) or not all(
            isinstance(source, dict) and nonblank(source.get("id")) and nonblank(source.get("text"))
            for source in sources
        ):
            raise ValueError(f"{case_id}: invalid retrieval fixtures")
        source_ids = [source["id"] for source in sources]
        expected = case.get("expected_source_ids", [])
        if not unique_ids(source_ids) or not unique_ids(expected) or not set(expected).issubset(source_ids):
            raise ValueError(f"{case_id}: retrieval IDs must be unique and expected IDs must exist")
        cases[case_id] = case
    if not cases:
        raise ValueError(f"{path}: no benchmark cases found")
    return cases


def valid_practice_json(response):
    """Check strict JSON and the current API QuestionWrite constraints, separate from correctness."""
    try:
        payload = parse_json(response)
    except ValueError:
        return False
    required = {"prompt", "options", "correct_option_index"}
    if not isinstance(payload, dict) or not required <= payload.keys() <= required | {"explanation"}:
        return False
    prompt, options, index = (payload[name] for name in ("prompt", "options", "correct_option_index"))
    explanation = payload.get("explanation")
    return (
        nonblank(prompt) and len(prompt.strip()) <= 2_000
        and isinstance(options, list) and 2 <= len(options) <= 6
        and all(nonblank(choice) and len(choice.strip()) <= 500 for choice in options)
        and len({normalize("NFC", choice.strip()).casefold() for choice in options}) == len(options)
        and type(index) is int and 0 <= index < len(options)
        and (explanation is None or isinstance(explanation, str) and len(explanation.strip()) <= 3_000)
    )


def load_runs(paths, cases):
    runs = {variant: {} for variant in VARIANTS}
    for path in paths:
        for run in read_jsonl(path):
            case_id, variant = run.get("case_id"), run.get("variant")
            if not nonblank(case_id) or case_id not in cases or variant not in VARIANTS:
                raise ValueError(f"{path}: unknown case_id or variant")
            record = f"{path}: {variant}/{case_id}"
            if case_id in runs[variant]:
                raise ValueError(f"{record}: duplicate run")
            if not isinstance(run.get("response"), str):
                raise TypeError(f"{record}: response must be a string")
            for name in METRICS:
                value = run.get(name)
                if value is None:
                    continue
                valid_number = type(value) is int or type(value) is float and isfinite(value)
                if not valid_number or value < 0 or (name.endswith("_tokens") and type(value) is not int):
                    raise ValueError(f"{record}: invalid {name}")
            retrieved = run.get("retrieved_source_ids")
            if retrieved is not None and (not unique_ids(retrieved) or retrieved and not variant.endswith("_rag")):
                raise ValueError(f"{record}: invalid retrieved_source_ids")
            scores = run.get("human_scores")
            if scores is not None and (not isinstance(scores, dict) or any(
                key not in cases[case_id]["rubric"] or type(value) is not int or value not in RUBRIC_SCALE
                for key, value in scores.items()
            )):
                raise ValueError(f"{record}: human_scores must use case criteria with integer grades 0–2")
            runs[variant][case_id] = run
    return runs


def summarize(runs, cases):
    metrics, judgments = {}, []
    for name in METRICS:
        values = [run[name] for run in runs.values() if run.get(name) is not None]
        metrics[name] = {
            "samples": len(values),
            "mean": round(mean(values), 3) if values else None,
            "max": max(values) if values else None,
        }
    practice_total = practice_valid = expected_ids = retrieved_hits = 0
    for case_id, run in runs.items():
        case = cases[case_id]
        scores = run.get("human_scores") or {}
        if scores.keys() == case["rubric"].keys():
            judgments.append(mean(scores.values()))
        if case.get("checks", {}).get("practice_json"):
            practice_total += 1
            practice_valid += valid_practice_json(run["response"])
        if run["variant"].endswith("_rag") and run.get("retrieved_source_ids") is not None:
            expected = set(case.get("expected_source_ids", []))
            expected_ids += len(expected)
            retrieved_hits += len(expected.intersection(run["retrieved_source_ids"]))
    reviewed_mean = round(mean(judgments), 3) if judgments else None
    return {
        "status": "not_run" if not runs else "measured" if len(runs) == len(cases) else "partial",
        "cases_with_runs": len(runs),
        "measurements": metrics,
        "practice_json": {"cases": practice_total, "valid": practice_valid if practice_total else None},
        "retrieval": {
            "labeled_source_ids": expected_ids,
            "hits": retrieved_hits if expected_ids else None,
            "recall": round(retrieved_hits / expected_ids, 3) if expected_ids else None,
        },
        "human_review": {
            "cases_fully_reviewed": len(judgments),
            "reviewed_mean_0_to_2": reviewed_mean,
            "benchmark_mean_0_to_2": reviewed_mean if len(judgments) == len(cases) else None,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Validate fixture IDs, prompts, rubric, and sources.")
    commands.add_parser("rubric", help="Show references and criteria for manual review.")
    comparison = commands.add_parser("compare", help="Summarize supplied measurements and grades.")
    comparison.add_argument("runs", type=Path, nargs="*", help="Measured JSONL records, one row per case and variant.")
    args = parser.parse_args()

    try:
        cases = load_cases(args.cases)
        if args.command == "validate":
            output = {"valid": True, "benchmark_cases": len(cases)}
        elif args.command == "rubric":
            output = {
                "scale": RUBRIC_SCALE,
                "cases": {case_id: {"reference": case["reference"], "rubric": case["rubric"]} for case_id, case in cases.items()},
            }
        else:
            runs = load_runs(args.runs, cases)
            output = {"benchmark_cases": len(cases), "variants": {variant: summarize(rows, cases) for variant, rows in runs.items()}}
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
