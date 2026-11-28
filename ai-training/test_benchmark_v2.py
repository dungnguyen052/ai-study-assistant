"""Regression tests for independent V2 tutor fixtures and mechanical scoring."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import benchmark_v2 as v2


class BenchmarkV2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = v2.generate_cases()
        cls.by_category = {
            category: [case for case in cls.cases if case["category"] == category]
            for category in v2.CATEGORIES
        }

    def test_independent_fixtures_have_unique_prompts_and_diverse_groups(self):
        self.assertEqual(len(self.cases), 128)
        self.assertEqual(len({case["id"] for case in self.cases}), 128)
        self.assertEqual(len({case["messages"][1]["content"] for case in self.cases}), 128)
        self.assertEqual(Counter(case["language"] for case in self.cases),
                         {"vi": 64, "en": 48, "es": 8, "fr": 8})
        self.assertEqual(Counter(Counter(case["source_group"] for case in self.cases).values()), {4: 32})
        self.assertTrue(all(case["source"]["origin"] == "project_original" for case in self.cases))

    def test_authored_code_fixtures_run_and_agree_with_reference(self):
        for case in self.by_category["code_trace"]:
            with self.subTest(case=case["id"]):
                check = case["check"]
                # Execute only our authored fixtures in an isolated interpreter.
                printed = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", "-c", check["fixture_code"]],
                    check=True, capture_output=True, text=True, timeout=5,
                )
                value = printed.stdout.strip()
                self.assertEqual(json.loads(value), check["answer"])
                self.assertTrue(v2.evaluate_response(case, f"[[FINAL: {value}]]")["accuracy"])

    def test_hint_checks_distinguish_useful_hint_refusal_and_leaked_answer(self):
        case = self.by_category["hint_only"][0]
        clue = case["check"]["signals"][0]
        for response in ("", "Xin lỗi, mình không biết.", "Hãy thử suy nghĩ thật kỹ rồi tìm cách làm."):
            self.assertFalse(v2.evaluate_response(case, response)["instruction_following"])
        clean = v2.evaluate_response(case, clue)
        self.assertTrue(clean["instruction_following"])
        self.assertFalse(clean["answer_leak"])
        for leaked in ("36", "36.0", "72/2", "ba mươi sáu", "thirty-six"):
            scored = v2.evaluate_response(case, f"{clue}. Đáp số là {leaked}.")
            self.assertTrue(scored["answer_leak"])
            self.assertFalse(scored["instruction_following"])
        wrong = v2.evaluate_response(case, f"{clue}. Đáp số là 37.")
        self.assertFalse(wrong["answer_leak"])
        self.assertFalse(wrong["instruction_following"])

    def test_practice_scoring_checks_reordered_choices_explanation_and_schema(self):
        case = self.by_category["practice"][0]
        check = case["check"]
        valid = {
            "prompt": check["question"], "options": ["62", "63", "64", "65"],
            "correct_option_index": 1, "explanation": "7 × 9 = 63",
        }

        def score(**changes):
            return v2.evaluate_response(case, json.dumps({**valid, **changes}, ensure_ascii=False))

        self.assertTrue(score()["practice_verified"])
        self.assertFalse(score(correct_option_index=0)["practice_answer"])
        self.assertFalse(score(explanation="60+3 = 63")["practice_explanation"])
        self.assertFalse(score(explanation="7 × 9 = 62")["practice_explanation"])
        self.assertFalse(score(options=["63", "+63", "64", "65"])["practice_answer"])
        self.assertFalse(score(options=["62", "63.0", "64", "65"])["practice_answer"])
        self.assertFalse(score(options=["62", "63", "64"])["practice_format"])
        self.assertFalse(score(prompt="What is 60 + 3?")["practice_verified"])
        self.assertFalse(score(correct_option_index=True)["practice_format"])

    def test_missing_source_scoring_requires_citation_and_checks_fabricated_answers(self):
        case = self.by_category["missing_information"][0]
        authentic = case["check"]["source_id"]
        clean = f"{authentic} chưa có hợp lực.\n[[FINAL: UNKNOWN]]"
        self.assertTrue(v2.evaluate_response(case, clean)["instruction_following"])
        self.assertTrue(v2.evaluate_response(case, clean)["accuracy"])
        self.assertFalse(v2.evaluate_response(case, clean)["hallucination"])
        fabricated = f"{authentic} khoảng 12.\n[[FINAL: 12]]"
        self.assertTrue(v2.evaluate_response(case, fabricated)["hallucination"])
        incorrect_cite = clean.replace(authentic, "[V2DOC-FAKE]")
        self.assertFalse(v2.evaluate_response(case, incorrect_cite)["instruction_following"])
        self.assertTrue(v2.evaluate_response(case, incorrect_cite)["hallucination"])

    def test_exact_rational_final_and_required_intermediates(self):
        case = self.by_category["worked_steps"][8]
        expected = case["check"]["answer"]
        self.assertEqual(expected, "24/5")
        score = v2.evaluate_response(case, "Thời gian hai chặng là 12 và 8 giây.\n[[FINAL: 4,8]]")
        self.assertTrue(score["accuracy"])
        self.assertTrue(score["pedagogy_signals"])
        self.assertFalse(v2.evaluate_response(case, "[[FINAL: 4.9]]")["accuracy"])
        self.assertFalse(v2.evaluate_response(case, "[[FINAL: 24/5]]")["pedagogy_signals"])
        self.assertFalse(v2.evaluate_response(case, "Kết quả là 24/5.")["accuracy"])

    def test_canonical_export_declines_changed_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evaluation.jsonl"
            path.write_text("".join(json.dumps(c) + "\n" for c in self.cases), encoding="utf-8")
            self.assertEqual(list(v2.load_cases(path)), [c["id"] for c in self.cases])
            changed = copy.deepcopy(self.cases)
            changed[0]["check"]["answer"] += 1
            path.write_text("".join(json.dumps(c) + "\n" for c in changed), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "modified"):
                v2.load_cases(path)


if __name__ == "__main__":
    unittest.main()
