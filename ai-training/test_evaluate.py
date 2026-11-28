import json
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import kaggle_storage
import train_sft as sft
from benchmark import DEFAULT_CASES, load_cases
from benchmark_v2 import generate_cases
from evaluate import (
    HINT_CASE,
    PERIMETER_CASE,
    V2_VARIANTS,
    V21_VARIANTS,
    _digest,
    assess_practice,
    benchmark_input_sha256,
    compare_regression_runs,
    compare_runs,
    compare_v2_runs,
    compare_v21_runs,
    evaluation_config,
)


class PracticeSemanticsTests(unittest.TestCase):
    def check_practice(self, **overrides):
        payload = {
            "prompt": "Chu vi hình chữ nhật dài 7 cm và rộng 4 cm là bao nhiêu?",
            "options": ["22 cm", "20 cm", "11 cm"],
            "correct_option_index": 0,
            "explanation": "Chu vi = 2 × (7 + 4) = 22 cm.",
            **overrides,
        }
        return assess_practice(PERIMETER_CASE, json.dumps(payload, ensure_ascii=False))

    def test_known_answer_and_arithmetic(self):
        result = self.check_practice()
        self.assertEqual((result["status"], result["answer"], result["explanation"]), ("verified", "verified", "verified"))

    def test_valid_json_with_wrong_selected_option(self):
        result = self.check_practice(correct_option_index=1)
        self.assertTrue(result["format_valid"])
        self.assertEqual(result["explanation"], "verified")
        self.assertEqual(result["answer"], "incorrect")
        self.assertEqual(result["status"], "incorrect")

    def test_equivalent_lengths_are_two_correct_choices(self):
        result = self.check_practice(options=["22 cm", "220 mm", "20 cm"])
        self.assertTrue(result["format_valid"])
        self.assertEqual(result["answer"], "incorrect")

    def test_false_intermediate_equation(self):
        result = self.check_practice(explanation="P = 2 × (7 + 4) = 2 × 12 = 22 cm.")
        self.assertEqual(result["explanation"], "incorrect")
        self.assertEqual(result["status"], "incorrect")

    def test_unverified_prose_requires_review(self):
        result = self.check_practice(explanation="Lấy chiều dài theo ghi chú buổi trước rồi suy ra kết quả.")
        self.assertEqual(result["status"], "needs_human_review")

    def test_optional_explanation_is_allowed(self):
        result = self.check_practice(explanation=None)
        self.assertEqual(result["explanation"], "omitted")
        self.assertEqual(result["status"], "verified")

    def test_changed_dimensions_fail_even_at_same_perimeter(self):
        result = self.check_practice(prompt="Chu vi hình chữ nhật dài 8 cm và rộng 3 cm là bao nhiêu?")
        self.assertEqual(result["prompt"], "incorrect")
        self.assertEqual(result["status"], "incorrect")

    def test_prompt_changes_what_must_be_calculated(self):
        result = self.check_practice(prompt="Hình chữ nhật dài 7 cm và rộng 4 cm. Nếu tăng chiều dài 1 cm thì chu vi là bao nhiêu?")
        self.assertEqual(result["status"], "needs_human_review")


class PairedEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.cases = {"vi-median": load_cases(DEFAULT_CASES)["vi-median"]}
        self.base = [{
            "case_id": "vi-median",
            "variant": "base",
            "response": "Test-only response",
            "generation_config": evaluation_config(384),
            "benchmark_input_sha256": benchmark_input_sha256(self.cases),
            "input_ids_sha256": "a" * 64,
            "input_tokens": 24,
            "output_tokens": 384,
            "latency_ms": 100.0,
            "peak_vram_mib": 100.0,
            "cap_reached": True,
            "cuda_hardware": {"name": "Test-only fixture"},
            "special_tokens": {"pad_token_id": 1, "eos_token_id": 1},
        }]
        self.tuned = deepcopy(self.base)
        self.tuned[0]["variant"] = "fine_tuned"

    def test_matched_pair_measures_cap_and_leaves_unreviewed_quality_empty(self):
        result = compare_runs(self.cases, self.base, self.tuned)
        self.assertEqual(result["generation_config"]["max_new_tokens"], 384)
        self.assertEqual(result["variants"]["base"]["cases_reaching_output_cap"], 1)
        self.assertIsNone(result["variants"]["fine_tuned"]["human_review"]["benchmark_mean_0_to_2"])

    def test_rejects_mismatched_caps(self):
        self.tuned[0]["generation_config"] = evaluation_config(512)
        with self.assertRaisesRegex(ValueError, "settings or benchmark digest differ"):
            compare_runs(self.cases, self.base, self.tuned)

    def test_rejects_mismatched_benchmark_digests(self):
        self.tuned[0]["benchmark_input_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "settings or benchmark digest differ"):
            compare_runs(self.cases, self.base, self.tuned)

    def test_rejects_mismatched_tokenized_inputs(self):
        self.tuned[0]["input_ids_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "input token IDs or lengths differ"):
            compare_runs(self.cases, self.base, self.tuned)

    def test_rejects_absent_or_nonfinite_measurements(self):
        for invalid in (None, -1, float("inf"), float("nan"), True):
            with self.subTest(invalid=invalid):
                self.tuned[0]["latency_ms"] = invalid
                with self.assertRaisesRegex(ValueError, "invalid measured latency_ms"):
                    compare_runs(self.cases, self.base, self.tuned)


class ThreeWayEvaluationTests(unittest.TestCase):
    def setUp(self):
        complete = load_cases(DEFAULT_CASES)
        self.cases = {key: complete[key] for key in (HINT_CASE, PERIMETER_CASE)}
        self.runs = tuple([
            {
                "case_id": key,
                "variant": variant,
                "response": "",
                "generation_config": evaluation_config(384),
                "effective_generation_sha256": "1" * 64,
                "benchmark_input_sha256": benchmark_input_sha256(self.cases),
                "benchmark_definition_sha256": _digest(self.cases),
                "input_ids_sha256": "2" * 64,
                "input_encoding_sha256": "3" * 64,
                "input_tokens": 24,
                "output_tokens": 16,
                "latency_ms": 100.0,
                "peak_vram_mib": 100.0,
                "cap_reached": False,
                "cuda_hardware": {"name": "Test-only fixture"},
                "special_tokens": {"pad_token_id": 1, "eos_token_id": 2},
            }
            for key in self.cases
        ] for variant in V2_VARIANTS)

    def test_frozen_case_flags_both_regressions(self):
        for i, rows in enumerate(self.runs):
            rows[0]["response"] = (
                "Viết $12 + 3t = 30$. Bạn hãy trừ 12 ở hai vế." if i != 1
                else "Ta có $12 + 3t = 30$, sau đó $t = 18 / 3$ nên cần 6 phút."
            )
            rows[1]["response"] = json.dumps({
                "prompt": "Chu vi hình chữ nhật dài 7 cm, rộng 4 cm là bao nhiêu?",
                "options": ["22 cm", "20 cm", "11 cm"],
                "correct_option_index": int(i == 1),
                "explanation": "Chu vi = 2 × (7 + 4) = 22 cm.",
            }, ensure_ascii=False)
        variants = compare_regression_runs(self.cases, *self.runs)["variants"]
        self.assertTrue(variants["v1"]["hint_only"][HINT_CASE]["answer_leak_signal"])
        self.assertEqual(variants["v1"]["practice_semantic"][PERIMETER_CASE]["answer"], "incorrect")
        self.assertFalse(variants["v2"]["hint_only"][HINT_CASE]["answer_leak_signal"])
        self.assertTrue(variants["v2"]["hint_only"][HINT_CASE]["expected_equation_signal"])
        self.assertEqual(variants["v2"]["practice_semantic"][PERIMETER_CASE]["status"], "verified")

    def test_mismatched_actual_parameters_are_rejected(self):
        self.runs[1][0]["effective_generation_sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "effective generation parameters differ"):
            compare_regression_runs(self.cases, *self.runs)

    def test_mismatched_attention_encoding_is_rejected(self):
        self.runs[2][0]["input_encoding_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "complete input encoding differs"):
            compare_regression_runs(self.cases, *self.runs)

    def test_changed_gold_with_same_prompts_is_rejected(self):
        self.cases[HINT_CASE]["reference"] = "A different gold response."
        with self.assertRaisesRegex(ValueError, "benchmark definitions, checks or references differ"):
            compare_regression_runs(self.cases, *self.runs)

    def test_partial_and_duplicate_variants_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing, duplicate or unexpected"):
            compare_regression_runs(self.cases, self.runs[0], self.runs[1], self.runs[2][:1])
        self.runs[0].append(deepcopy(self.runs[0][0]))
        with self.assertRaisesRegex(ValueError, "missing, duplicate or unexpected"):
            compare_regression_runs(self.cases, *self.runs)

    def test_auto_flags_and_human_axes_are_separate(self):
        self.runs[1][0]["response"] = "Test-only leak marker"
        self.runs[2][0]["human_scores"] = {"guidance": 2}

        def fixture_checks(case, response):
            if case["id"] == HINT_CASE:
                return {"answer_leak": bool(response), "pedagogy_signals": None}
            return {"accuracy": False, "hallucination": None}

        with patch.dict(sys.modules, {"benchmark_v2": SimpleNamespace(evaluate_response=fixture_checks)}):
            result = compare_v2_runs(self.cases, *self.runs)
        variants = result["variants"]
        hints = variants["v1"]["automatic"]["answer_leak"]
        self.assertEqual((hints["cases_checked"], hints["signal_true"], hints["interpretation"]), (1, 1, "detected_failure"))
        self.assertNotIn("pedagogy_signals", variants["v1"]["automatic"])
        self.assertEqual(variants["v2"]["human_review_by_dimension"]["guidance"], {"cases_reviewed": 1, "mean_0_to_2": 2})
        self.assertIsNone(variants["v2"]["human_review_by_dimension"]["accuracy"]["mean_0_to_2"])
        self.assertEqual(result["matched_case_changes"]["v2_vs_v1"]["answer_leak"], {
            "cases_matched": 1, "improved": 1, "regressed": 0, "unchanged": 0,
        })
        self.assertNotIn("hallucination", result["matched_case_changes"]["v2_vs_v1"])

    def test_invalid_human_scores_do_not_count(self):
        self.runs[0][0]["human_scores"] = {"guidance": True}
        with self.assertRaisesRegex(ValueError, "integer grades 0–2"):
            compare_regression_runs(self.cases, *self.runs)


class FourWayEvaluationTests(unittest.TestCase):
    def test_complete_kaggle_comparison_resumes_without_regenerating(self):
        project = Path(sft.__file__).parent
        run_id = 'kaggle-v21-evaluation-fixture'
        v1_id, v2_id = sft.V1_RUN_ID, 'kaggle-v2-evaluation-fixture'
        suite = ''.join(json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n'
                        for case in generate_cases()).encode()
        package = {'schema_version': 2, 'dataset': sft.V21_DATASET_TAG,
                   'sha256': {sft.V2_EVALUATION: sft.digest_bytes(suite)}, 'evaluation_cases': 128}
        manifest_bytes = sft.json_bytes(package)
        environment = {'chat_template_sha256': 'a' * 64}

        def unpack_dataset(_args, _datasets, _scratch, target, *, evaluation):
            self.assertTrue(evaluation)
            (target / 'manifest.json').write_bytes(manifest_bytes)
            (target / sft.V2_EVALUATION).write_bytes(suite)
            return package

        def fake_generate(_model, _tokenizer, cases, *, variant, case_ids, on_row, **options):
            configuration = evaluation_config(options['max_new_tokens'])
            prompts, definition = benchmark_input_sha256(cases), _digest(cases)
            for case_id in case_ids:
                on_row({
                    'case_id': case_id, 'variant': variant, 'response': '', 'generation_config': configuration,
                    'benchmark_input_sha256': prompts, 'benchmark_definition_sha256': definition,
                    'effective_generation_sha256': '1' * 64, 'input_ids_sha256': '2' * 64,
                    'input_encoding_sha256': '3' * 64, 'input_tokens': 24, 'output_tokens': 16,
                    'latency_ms': 1, 'peak_vram_mib': 10, 'cap_reached': False,
                    'cuda_hardware': {'name': 'test fixture'}, 'special_tokens': {'pad_token_id': 1, 'eos_token_id': 2},
                })

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            drive_run = root / run_id
            drive_run.mkdir()
            adapter_source = root / 'adapter-fixture'
            adapter_source.mkdir()
            for name in ('adapter_model.safetensors', 'tokenizer_config.json', 'tokenizer.json'):
                (adapter_source / name).write_bytes(b'example, not used for GPU inference')
            (adapter_source / 'adapter_config.json').write_bytes(sft.json_bytes({
                'base_model_name_or_path': sft.MODEL_ID, 'revision': sft.MODEL_REVISION, 'peft_type': 'LORA',
            }))
            v1 = root / 'input' / 'v1'
            v2 = root / 'input' / 'v2'
            v1.parent.mkdir()
            old_run = root / v2_id
            old_run.mkdir()
            for run, workflow, digest, target in (
                (v1_id, sft.WORKFLOW_VERSION, None, v1),
                (v2_id, sft.V2_WORKFLOW_VERSION, sft.KAGGLE_V2_MANIFEST_SHA256, old_run / 'adapter'),
                (run_id, sft.V21_WORKFLOW_VERSION, sft.digest_bytes(manifest_bytes), drive_run / 'adapter'),
            ):
                sft.publish_adapter(adapter_source, target, {
                    'model_id': sft.MODEL_ID, 'model_revision': sft.MODEL_REVISION, 'environment': environment,
                    'training': {'scope': 'full', 'run_id': run, 'workflow_version': workflow, 'pilot_manifest_sha256': digest},
                }, 10)
            v2.mkdir()
            bundle = v2 / kaggle_storage.BUNDLE
            files = kaggle_storage.inventory(old_run)
            with zipfile.ZipFile(bundle, 'w') as archive:
                for path in files:
                    archive.write(old_run / path, path)
            (v2 / kaggle_storage.INDEX).write_bytes(kaggle_storage.json_bytes({
                'version': 1, 'run_id': v2_id, 'state': 'complete', 'files': files,
                'bundle': {'size': bundle.stat().st_size, 'sha256': kaggle_storage.file_sha(bundle)},
            }))
            args = SimpleNamespace(runtime='kaggle', v1_run_id=v1_id, v2_run_id=v2_id, run_id=run_id,
                                   v1_adapter_root=str(v1), v2_adapter_root=str(v2), eval_session='v21-test', eval_max_new_tokens=384)
            torch = SimpleNamespace(cuda=SimpleNamespace(OutOfMemoryError=MemoryError))
            base = object()
            model = SimpleNamespace(from_pretrained=Mock(return_value=SimpleNamespace(unload=lambda: base)))
            with (
                patch.object(sft, 'KAGGLE_ROOT', root),
                patch.object(sft, 'load_tokenizer', return_value=(object(), {})),
                patch.object(sft, 'run_environment', return_value=environment),
                patch.object(sft, 'pilot_input_manifest', side_effect=unpack_dataset),
                patch.object(sft, 'quantized_base', return_value=base) as load_model,
                patch('evaluate.generate_runs', side_effect=fake_generate) as generate,
                patch.dict(sys.modules, {'peft': SimpleNamespace(PeftModel=model)}),
            ):
                sft.run_v2_eval(args, project, root, drive_run, root / 'input', torch, {})
                sft.run_v2_eval(args, project, root, drive_run, root / 'input', torch, {})
            load_model.assert_called_once()
            self.assertEqual(generate.call_count, 8)
            self.assertEqual(model.from_pretrained.call_count, 3)
            output = json.loads((drive_run / 'evaluation' / 'v21-test' / 'manifest.json').read_bytes())
            self.assertEqual(output['status'], 'completed')
            self.assertEqual(output['session']['schema_version'], 3)
            self.assertEqual(len(output['run_files']), 8)
            independent = output['comparison']['independent']
            self.assertEqual(set(independent['variants']), set(V21_VARIANTS))
            self.assertEqual(independent['benchmark_cases'], 128)
            self.assertEqual(output['comparison']['regression-07a']['benchmark_cases'], 8)
            self.assertSetEqual(set(independent['matched_case_changes']), {'v21_vs_base', 'v21_vs_v1', 'v21_vs_v2'})

    def test_fourth_variant_must_share_the_actual_generation_parameters(self):
        test = ThreeWayEvaluationTests()
        test.setUp()
        v21 = deepcopy(test.runs[-1])
        for row in v21:
            row['variant'] = 'v21'
            row['effective_generation_sha256'] = 'b' * 64
        with self.assertRaisesRegex(ValueError, 'effective generation parameters differ'):
            compare_v21_runs(test.cases, *test.runs, v21)


if __name__ == "__main__":
    unittest.main()
