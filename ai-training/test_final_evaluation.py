import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import final_evaluation as final
from benchmark import DEFAULT_CASES, load_cases
from benchmark_v2 import generate_cases as task08_cases
from evaluate import PAIRED_VARIANTS, evaluation_config
from evaluation_report import build_report
from final_holdout import generate_cases as final_cases
from test_evaluation_report import measured_fixture, set_response


def historical_fixture():
    independent = {case['id']: case for case in task08_cases()}
    regression = load_cases(DEFAULT_CASES)
    hashes = {name: 'b' * 64 for name in ('adapter_model.safetensors', 'tokenizer.json', 'adapter_config.json')}
    provenance = {
        'run_id': final.TASK08_RUN, 'model_id': final.MODEL_ID, 'model_revision': final.MODEL_REVISION,
        'benchmark_sha256': final.TASK08_BENCHMARKS,
        'tokenizer': {'sha256': final.TOKENIZER_SHA, 'chat_template_sha256': 'a' * 64},
        'environment': {'chat_template_sha256': 'a' * 64},
        'generation_config': evaluation_config(final.TASK08_TOKENS),
        'source_checkpoints': {}, 'adapter_manifests': {},
    }
    for variant, (run_id, step, reference, version) in final.TASK08_SOURCES.items():
        provenance['source_checkpoints'][variant] = {'run_id': run_id, 'step': step, 'dataset': reference, 'version': version}
        provenance['adapter_manifests'][variant] = {'global_step': step, 'files': hashes, 'identity': {
            'model_id': final.MODEL_ID, 'model_revision': final.MODEL_REVISION,
            'environment': {'chat_template_sha256': 'a' * 64}, 'training': {'run_id': run_id},
        }}
    independent_rows = measured_fixture(independent)
    regression_rows = measured_fixture(regression)
    for rows in (independent_rows, regression_rows):
        for items in rows.values():
            for row in items:
                row['special_tokens'] = final.QWEN_SPECIAL_TOKENS
    case = next(case for case in independent.values() if case['check']['kind'] == 'number')
    set_response(independent_rows, 'v1', case['id'], f"**[[FINAL: {case['check']['answer']}]]**")
    return independent, regression, case, build_report(independent, regression, independent_rows, regression_rows, provenance)


def acceptance_fixture(holdout):
    measured = measured_fixture(holdout)
    rows = {'base': measured['base'], 'fine_tuned': measured['v2']}
    for variant, measured_rows in rows.items():
        for row in measured_rows:
            row.update(variant=variant, generation_config=evaluation_config(final.FINAL_TOKENS), special_tokens=final.QWEN_SPECIAL_TOKENS)
    return rows


class HistoricalAuditTests(unittest.TestCase):
    def test_audit_rebuilds_544_rows_and_separates_parser_sensitivity(self):
        independent, regression, wrapped, report = historical_fixture()
        result = final.audit_saved_report(report, independent, regression)
        self.assertEqual(result['responses_rechecked'], 544)
        self.assertEqual(result['objective_answer_cases_independent'], 112)
        self.assertEqual(result['independent_without_objective_answer'], 16)
        self.assertEqual(result['cases_with_rubric'], 136)
        self.assertEqual(result['chat_template_sha256'], 'a' * 64)
        self.assertEqual(result['special_tokens'], final.QWEN_SPECIAL_TOKENS)
        flags = result['per_case']['independent'][wrapped['id']]['v1']['flags']
        self.assertIn('exact_answer_recovers_after_markdown_removal', flags)
        self.assertIn('possible_truncation', flags)
        self.assertFalse(result['per_case']['independent'][wrapped['id']]['v1']['automatic_checks']['accuracy'])

    def test_audit_fails_closed_for_inconsistent_scores_and_configuration(self):
        independent, regression, _, report = historical_fixture()
        report['comparison_table'][0]['automatic']['accuracy']['true'] += 1
        with self.assertRaisesRegex(ValueError, 'không tái lập'):
            final.audit_saved_report(report, independent, regression)
        report['comparison_table'][0]['automatic']['accuracy']['true'] -= 1
        report['per_question']['regression_07a'][next(iter(regression))]['results']['base']['special_tokens'] = {
            'pad_token_id': 0, 'eos_token_id': [1],
        }
        with self.assertRaisesRegex(ValueError, 'EOS hoặc padding'):
            final.audit_saved_report(report, independent, regression)

    def test_readonly_source_requires_saved_report_identity_and_checksum(self):
        independent, regression, _, report = historical_fixture()
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            store = Mock(version=7)

            def prepare(root, *, mode):
                self.assertEqual(mode, 'EVALUATE_ONLY')
                self.assertEqual(root.name, final.TASK08_RUN)
                output = root / 'evaluation' / 'task08'
                output.mkdir(parents=True)
                target = output / 'report.json'
                final.json_file(target, report)
                final.json_file(output / 'state.json', {
                    'status': 'completed', 'session': {'run_id': final.TASK08_RUN},
                    'report_sha256': final.digest_file(target),
                })

            store.prepare.side_effect = prepare
            with patch.object(final.KaggleRunStore, 'from_secret', return_value=store) as factory:
                result = final.audit_task08(scratch, independent, regression)
            factory.assert_called_once_with(final.TASK08_DATASET, scratch)
            store.publish.assert_not_called()
            self.assertEqual(result['source_version'], 7)
            target = scratch / 'mounted' / final.TASK08_RUN
            prepare(target, mode='EVALUATE_ONLY')
            report_path = target / 'evaluation' / 'task08' / 'report.json'
            report_path.write_bytes(report_path.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                final.audit_task08(scratch, independent, regression, mounted_report=report_path)


class FinalAcceptanceTests(unittest.TestCase):
    def test_fallback_on_full_frozen_holdout_and_clustered_intervals(self):
        holdout = final_cases()
        rows = acceptance_fixture(holdout)
        report = final.final_comparison(holdout, rows['base'], rows['fine_tuned'], {}, 'a' * 64)
        self.assertEqual(report['selection']['selected_model'], 'base')
        self.assertEqual(report['selection']['acceptance_status'], 'BASE_FALLBACK')
        self.assertIsNone(report['selection']['accepted_adapter'])
        self.assertEqual(report['selection']['evaluation_summary']['paired_accuracy']['n'], 28)
        self.assertEqual(len(report['per_question']), len(holdout))
        self.assertEqual(report['selection']['evaluation_summary']['paired_accuracy']['ci95'], [0, 0])
        one_family = final.paired_interval([('same', True, True), ('same', True, False)])
        self.assertIsNone(one_family['ci95'])
        self.assertEqual(one_family['delta'], -0.5)

    def test_accepts_only_improved_tutoring_with_noninferior_accuracy_and_no_critical_regression(self):
        holdout = final_cases()
        rows = acceptance_fixture(holdout)
        for before, after in zip(rows['base'], rows['fine_tuned'], strict=True):
            check = holdout[before['case_id']]['check']
            if check['kind'] in {'hint', 'practice'} or check.get('source_id'):
                continue
            gold = check['answer']
            marker = '[[FINAL: ' + (json.dumps(gold) if isinstance(gold, list) else str(gold)) + ']]'
            before['response'] = marker
            cues = check.get('intermediates', check['signals'])
            after['response'] = ' '.join(cues) + '\n' + marker if cues else marker
        result = final.final_comparison(holdout, rows['base'], rows['fine_tuned'], {}, 'a' * 64)
        selection = result['selection']
        self.assertEqual(selection['selected_model'], 'final')
        self.assertEqual(selection['accepted_adapter']['training_manifest_sha256'], 'a' * 64)
        rows['fine_tuned'][0]['response'] = ' '
        regressed = final.final_comparison(holdout, rows['base'], rows['fine_tuned'], {}, 'a' * 64)
        self.assertIn('empty_response', regressed['critical_regressions'][0]['failure_signals'])
        self.assertEqual(regressed['selection']['selected_model'], 'base')

    def test_generates_two_arms_on_fresh_bases_and_resume_uses_verified_report(self):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            root = scratch / 'kaggle-v21-final-acceptance'
            ready = root / 'adapter'
            ready.mkdir(parents=True)
            final.json_file(ready / 'training-manifest.json', {'fixture': True})
            work = scratch / 'work'
            work.mkdir()
            holdout = final_cases()
            rows = acceptance_fixture(holdout)
            template = SimpleNamespace(chat_template='chat fixture')
            manifest = {'identity': {'training': {'run_id': root.name, 'workflow_version': 5, 'scope': 'full',
                                                  'base_initialization': 'clean', 'pilot_manifest_sha256': 'a' * 64},
                                     'dataset_fingerprint': 'b' * 64,
                                     'environment': {'chat_template_sha256': final.digest_bytes(template.chat_template.encode())}}}
            evidence = {'dataset_fingerprint': 'b' * 64, 'final_manifest_sha256': 'a' * 64}
            base_models = [SimpleNamespace(config=SimpleNamespace(_commit_hash=final.MODEL_REVISION)) for _ in PAIRED_VARIANTS]
            model = SimpleNamespace(peft_config={'default': {}}, active_adapters=['default'])
            attach = Mock(return_value=model)
            observed = []

            def evaluate(_output, _cases, variant, _file, _generation, *, model=None, tokenizer=None, on_record=None):
                if model is None:
                    return [], list(holdout)
                observed.append((variant, model, tokenizer))
                for _ in holdout:
                    on_record()
                return rows[variant], []

            gpu = SimpleNamespace(cuda=SimpleNamespace(empty_cache=Mock()))
            store = Mock()
            fake_peft = SimpleNamespace(PeftModel=SimpleNamespace(from_pretrained=attach))
            with (patch.dict('sys.modules', {'peft': fake_peft}), patch.object(final, 'load_adapter', return_value=manifest),
                  patch.object(final, 'quantized_base', side_effect=base_models) as loader,
                  patch.object(final, 'evaluation_pass', side_effect=evaluate)):
                outcome = final.run_final_acceptance(root, work, template, {}, gpu, store, holdout=holdout, provenance=evidence)
                already = final.run_final_acceptance(root, work, template, {}, gpu, store, holdout=holdout, provenance=evidence)
            self.assertEqual(outcome, already)
            self.assertEqual(loader.call_count, 2)
            self.assertEqual(observed, [('base', base_models[0], template), ('fine_tuned', model, template)])
            self.assertIs(attach.call_args.args[0], base_models[1])
            self.assertEqual(attach.call_args.kwargs, {'is_trainable': False, 'local_files_only': True, 'token': False})
            self.assertGreaterEqual(store.publish.call_count, 4)
            self.assertTrue((root / 'evaluation' / 'final' / 'report.json').is_file())
            self.assertTrue((root / 'reports' / 'selection.json').is_file())


if __name__ == '__main__':
    unittest.main()
