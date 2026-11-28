import json
import unittest

from benchmark import DEFAULT_CASES, load_cases
from benchmark_v2 import generate_cases
from evaluate import (
    HINT_CASE,
    PERIMETER_CASE,
    V21_VARIANTS,
    _digest,
    benchmark_input_sha256,
    evaluation_config,
)
from evaluation_report import build_report


def measured_fixture(cases):
    input_sha, definition_sha = benchmark_input_sha256(cases), _digest(cases)
    return {variant: [
        {
            "case_id": case_id, "variant": variant, "response": "Fixture only.",
            "generation_config": evaluation_config(384), "effective_generation_sha256": "a" * 64,
            "benchmark_input_sha256": input_sha, "benchmark_definition_sha256": definition_sha,
            "input_ids_sha256": "b" * 64, "input_encoding_sha256": "c" * 64, "input_tokens": 20,
            "output_tokens": 384 if variant == "v1" else 40, "cap_reached": variant == "v1",
            "latency_ms": 20.0, "peak_vram_mib": 100.0,
            "cuda_hardware": {"name": "Fixture only"}, "special_tokens": {"pad_token_id": 1, "eos_token_id": 2},
        }
        for case_id in cases
    ] for variant in V21_VARIANTS}


def set_response(rows, variant, case_id, response):
    next(row for row in rows[variant] if row["case_id"] == case_id)["response"] = response


class ConsolidatedReportTests(unittest.TestCase):
    def setUp(self):
        self.independent = {case["id"]: case for case in generate_cases()}
        self.regression = load_cases(DEFAULT_CASES)
        self.independent_rows = measured_fixture(self.independent)
        self.regression_rows = measured_fixture(self.regression)

    def build(self, **provenance):
        return build_report(self.independent, self.regression, self.independent_rows, self.regression_rows, provenance)

    def test_report_contains_544_verifiable_rows_and_separates_human_judgment(self):
        report = self.build(errors=[{"variant": "v21", "stage": "load"}])
        self.assertEqual(report["cases_per_variant"], 136)
        self.assertEqual(report["successful_responses"], 544)
        self.assertEqual([len(suite) for suite in report["per_question"].values()], [128, 8])
        results = report["per_question"]["regression_07a"][HINT_CASE]["results"]
        self.assertEqual(tuple(results), V21_VARIANTS)
        self.assertIn("automatic_checks", results["v21"])
        self.assertIn("vi", report["automatic_checks_by_language"])
        self.assertIn("en", report["automatic_checks_by_language"])
        self.assertEqual(report["comparison_table"][1]["output_cap_rate"], 1.0)
        self.assertEqual(report["comparison_table"][3]["logged_error_events"], 1)
        self.assertEqual(report["comparison_table"][3]["errors_by_stage"], {"load": 1})
        self.assertEqual(report["independent"]["variants"]["v21"]["human_review_by_dimension"]["teaching_quality"],
                         {"cases_reviewed": 0, "mean_0_to_2": None})
        self.assertIsNone(report["decision"]["general_teaching_winner"])
        json.dumps(report, allow_nan=False)

    def test_pair_examples_show_both_corrected_index_and_leaked_hint(self):
        practice = {
            "prompt": "Chu vi hình chữ nhật dài 7 cm và rộng 4 cm là bao nhiêu?",
            "options": ["22 cm", "20 cm", "11 cm"], "explanation": "Chu vi = 2 × (7 + 4) = 22 cm.",
        }
        for variant, index in (("v2", 1), ("v21", 0)):
            set_response(self.regression_rows, variant, PERIMETER_CASE,
                         json.dumps({**practice, "correct_option_index": index}, ensure_ascii=False))
        set_response(self.regression_rows, "v2", HINT_CASE, "Viết phương trình 12 + 3t = 30 rồi trừ 12 hai vế.")
        set_response(self.regression_rows, "v21", HINT_CASE, "Viết phương trình 12 + 3t = 30. Đáp số là 6 phút.")
        report = self.build()
        examples = report["paired_examples_v21_vs_v2"]
        self.assertIn(PERIMETER_CASE, {item["case_id"] for item in examples["improvements"]})
        hint = next(item for item in examples["regressions"] if item["case_id"] == HINT_CASE)
        self.assertIn("6 phút", hint["v21_excerpt"])
        self.assertEqual(report["decision"]["v21_critical_regressions_vs_v2"], {"answer_leak": 1})

    def test_ranking_prefers_verified_answer_over_length_and_cap(self):
        case = next(case for case in self.independent.values() if case["category"] == "math_logic")
        set_response(self.independent_rows, "v1", case["id"], f"[[FINAL: {case['check']['answer']}]]")
        report = self.build()
        self.assertEqual(report["decision"]["strongest_on_measured_checks"], ["v1"])
        self.assertGreater(report["comparison_table"][1]["mean_output_tokens"], 40)

    def test_rejects_partial_evaluation_and_cross_suite_generation_change(self):
        missing = self.independent_rows["v21"].pop()
        with self.assertRaisesRegex(ValueError, "missing, duplicate or unexpected"):
            self.build()
        self.independent_rows["v21"].append(missing)
        for rows in self.regression_rows.values():
            for row in rows:
                row["effective_generation_sha256"] = "d" * 64
        with self.assertRaisesRegex(ValueError, "cấu hình sinh khác nhau"):
            self.build()


if __name__ == "__main__":
    unittest.main()
