import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import evaluate
import evaluate_kaggle as task
import kaggle_storage as storage
from test_kaggle_storage import FakeDataset
from train_sft import digest_file, json_file, publish_adapter

V2_REFERENCE = 'tndngnguyn205/ai-study-assistant-checkpoint'
V21_REFERENCE = 'tndngnguyn205/ai-study-assistant-v21-checkpoint'
SOURCE_FLAGS = ['--v2-checkpoint-dataset', V2_REFERENCE, '--v21-checkpoint-dataset', V21_REFERENCE]


class KaggleEvaluationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.run = self.work / 'kaggle-v21-eval-fixture'

    def test_reads_fixed_v21_version_and_rejects_wrong_step_and_loss(self):
        run_id, step, workflow, package, version = task.SOURCES['v21']
        weights = self.work / 'weights'
        weights.mkdir()
        for name in ('adapter_model.safetensors', 'tokenizer_config.json', 'tokenizer.json'):
            (weights / name).write_bytes(b'fixture')
        json_file(weights / 'adapter_config.json', {'base_model_name_or_path': task.MODEL_ID,
                                                   'revision': task.MODEL_REVISION, 'peft_type': 'LORA'})
        identity = {'model_id': task.MODEL_ID, 'model_revision': task.MODEL_REVISION,
                    'dataset_fingerprint': 'c' * 64, 'environment': {'chat_template_sha256': 'a' * 64},
                    'training': {'run_id': run_id, 'workflow_version': workflow, 'scope': 'full',
                                 'pilot_manifest_sha256': package}}
        origin = self.work / run_id
        origin.mkdir()
        publish_adapter(weights, origin / 'adapter', identity, step, validation_loss=0.4690631)
        bundle = self.work / 'source.bin'
        inventory = storage.inventory(origin)
        with zipfile.ZipFile(bundle, 'w') as zipped:
            for name in inventory:
                zipped.write(origin / name, name)
        index = {'version': 1, 'run_id': run_id, 'state': 'complete', 'files': inventory,
                 'bundle': {'size': bundle.stat().st_size, 'sha256': digest_file(bundle)}}
        raw = storage.json_bytes(index)

        def download(requested_version, name, folder, _limit):
            self.assertEqual(requested_version, 10)
            target = folder / name
            if name == storage.INDEX:
                target.write_bytes(raw)
            else:
                shutil.copyfile(bundle, target)
            return target

        remote = Mock()
        remote.head.return_value = 15
        remote.files.return_value = {storage.INDEX: len(raw), storage.BUNDLE: bundle.stat().st_size}
        remote.download.side_effect = download
        store = storage.KaggleRunStore(remote, self.work)
        target = self.work / 'loaded'
        target.mkdir()
        with patch.object(storage.KaggleRunStore, 'from_secret', return_value=store) as connect:
            manifest = task.retrieve_adapter('v21', None, target, self.work, reference=V21_REFERENCE)
        connect.assert_called_once_with(V21_REFERENCE, self.work)
        remote.files.assert_called_once_with(version)
        remote.upload.assert_not_called()
        remote.create_private.assert_not_called()
        task.verify_adapter('v21', manifest, chat_sha='a' * 64, training_fingerprint='c' * 64)
        self.assertEqual((target / 'adapter_model.safetensors').read_bytes(), b'fixture')
        with self.assertRaisesRegex(ValueError, 'step 400'):
            task.verify_adapter('v21', {**manifest, 'global_step': 700})
        with self.assertRaisesRegex(ValueError, 'validation loss'):
            task.verify_adapter('v21', {**manifest, 'selection': {'metric': 'eval_loss', 'value': 0.8}})
        with self.assertRaisesRegex(ValueError, 'dataset'):
            task.verify_adapter('v21', manifest, training_fingerprint='0' * 64)

    def test_manual_result_store_can_restore_same_session_after_cold_start(self):
        remote = FakeDataset()
        with (patch.object(storage.KaggleRunStore, 'from_secret', side_effect=lambda *_: storage.KaggleRunStore(remote, self.work)),
              patch.object(storage.time, 'sleep')):
            store = task.prepare_results('owner/eval-results', self.run, self.work)
            output = self.run / 'evaluation' / 'task08'
            output.mkdir(parents=True)
            task.result_state(output, {'configuration': 'fixture'})
            store.publish(self.run)
            cold_run = self.work / 'new-session' / self.run.name
            cold_run.parent.mkdir()
            restored = task.prepare_results('owner/eval-results', cold_run, self.work)
        self.assertEqual(restored.version, store.version)
        self.assertEqual(storage.inventory(cold_run), storage.inventory(self.run))

    def test_interrupted_generation_checkpoints_prefix_and_skips_verified_rows(self):
        output = self.run / 'evaluation' / 'task08'
        output.mkdir(parents=True)
        suites = {'independent': {f'i{index}': {'messages': []} for index in (1, 2)},
                  'regression-07a': {'r': {'messages': []}}}
        calls = []
        fail_once = True

        def generate(_model, _tokenizer, cases, *, variant, case_ids, on_row, **_):
            nonlocal fail_once
            for ident in case_ids:
                calls.append((variant, ident))
                if variant == 'v1' and ident == 'i2' and fail_once:
                    fail_once = False
                    raise RuntimeError('fixture generation interruption')
                on_row({'case_id': ident, 'variant': variant, 'response': 'fixture',
                        'generation_config': evaluate.evaluation_config(task.MAX_NEW_TOKENS),
                        'benchmark_input_sha256': evaluate.benchmark_input_sha256(cases)})

        adapters = {name: self.work / name for name in task.SOURCES}
        base = SimpleNamespace(config=SimpleNamespace(_commit_hash=task.MODEL_REVISION))
        wrappers = Mock(side_effect=lambda *_args, **_kwargs: SimpleNamespace(unload=lambda: base))
        torch = SimpleNamespace(cuda=SimpleNamespace(empty_cache=Mock()))
        state = task.result_state(output, {})
        store = Mock()
        with (patch.dict(sys.modules, {'peft': SimpleNamespace(PeftModel=SimpleNamespace(from_pretrained=wrappers))}),
              patch.object(task, 'quantized_base', return_value=base), patch.object(evaluate, 'generate_runs', side_effect=generate)):
            with self.assertRaisesRegex(RuntimeError, 'v1 / generation/independent'):
                task.evaluate_models(torch, object(), {}, adapters, suites, output, state, store, self.run)
            self.assertTrue((output / 'independent-v1.jsonl').is_file())
            self.assertEqual(json.loads((output / task.STATE).read_bytes())['errors'],
                             [{'variant': 'v1', 'stage': 'generation/independent', 'type': 'RuntimeError'}])
            self.assertGreater(store.publish.call_count, 0)
            rows = task.evaluate_models(torch, object(), {}, adapters, suites, output, state, store, self.run)
        self.assertEqual(calls.count(('v1', 'i1')), 1)
        self.assertEqual(calls.count(('v1', 'i2')), 2)
        self.assertEqual(calls.count(('base', 'i1')), 1)
        self.assertEqual(sum(len(item) for suite in rows.values() for item in suite.values()), 12)

    def test_completed_report_is_checked_before_reuse(self):
        state = task.result_state(self.work, {'variant': 'fixture'})
        report = self.work / task.REPORT
        json_file(report, {'result': 'pass'})
        state.update(status='completed', report_sha256=digest_file(report))
        json_file(self.work / task.STATE, state)
        self.assertEqual(task.result_state(self.work, {'variant': 'fixture'}), state)
        json_file(report, {'result': 'modified'})
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            task.result_state(self.work, {'variant': 'fixture'})

    def test_resume_accepts_previous_runner_only_with_identical_routes(self):
        description = {'source_checkpoints': {'v2': {'dataset': V2_REFERENCE}},
                       'code_sha256': {'evaluate_kaggle.py': 'e' * 64, 'evaluate.py': 'a' * 64}}
        old_session = {**description, 'code_sha256': {**description['code_sha256'],
                                                     'evaluate_kaggle.py': task.PRE_ROUTING_RUNNER_SHA256}}
        state = task.result_state(self.work, old_session)
        self.assertEqual(task.result_state(self.work, description), state)
        change = {**description, 'source_checkpoints': {'v2': {'dataset': 'wrong-owner/private'}}}
        with self.assertRaisesRegex(ValueError, 'Cấu hình thay đổi'):
            task.result_state(self.work, change)

    def test_result_route_cannot_target_a_source_checkpoint(self):
        errors = io.StringIO()
        with patch.object(task, 'locate_dataset') as locate, redirect_stderr(errors):
            self.assertEqual(task.main([*SOURCE_FLAGS, '--result-dataset', V2_REFERENCE]), 1)
        self.assertIn('ba Private Dataset riêng', errors.getvalue())
        locate.assert_not_called()

    def test_missing_v1_reports_attachment_before_any_gpu_or_kaggle_write(self):
        (self.work / 'working').mkdir()
        (self.work / 'input').mkdir()
        errors = io.StringIO()
        with (patch.object(task, 'KAGGLE_ROOT', self.work),
              patch.object(task, 'locate_dataset', return_value=self.work / 'input'),
              patch.object(task, 'runtime') as gpu, patch.object(task, 'prepare_results') as prepare,
              redirect_stderr(errors)):
            self.assertEqual(task.main([*SOURCE_FLAGS, '--result-dataset', 'owner/task08']), 1)
        self.assertIn(task.V1_RUN_ID + '/adapter', errors.getvalue())
        gpu.assert_not_called()
        prepare.assert_not_called()


if __name__ == '__main__':
    unittest.main()
