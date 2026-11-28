import json
import shutil
import stat
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import checkpoint
import kaggle_storage
import train_sft as sft
from checkpoint import CheckpointError
from evaluate import benchmark_input_sha256, evaluation_config
from test_dataset import example

PILOT_PERMISSION = 'AUTO_CURATED_PILOT | Tư liệu huấn luyện thử nghiệm đã kiểm tra tự động.'
HUMAN_PERMISSION = 'APPROVED | Bài tập gốc do người duyệt xác nhận.'
AUTO_PLAN = {'data_mode': sft.AUTO_CURATED_PILOT, 'scope': 'smoke', 'seed': 42}
HUMAN_PLAN = {'data_mode': sft.HUMAN_APPROVED, 'scope': 'smoke', 'seed': 42}


def make_records(permission=PILOT_PERMISSION, license_name='Apache-2.0'):
    return {name: [example(i, source_permission=permission, license=license_name)] for i, name in enumerate(sft.SPLITS)}


def jsonl(rows):
    return b''.join(json.dumps(row, ensure_ascii=False).encode() + b'\n' for row in rows)


class TrainingDataTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix='study-pilot-data-')
        self.addCleanup(fixture.cleanup)
        self.directory = Path(fixture.name)
        self.destination = self.directory / 'extracted'
        self.destination.mkdir()
        self.archive = self.directory / 'test-pilot.zip'

    def write_archive(self, *, rows=None, overrides=None, tamper=None, cc_name=None, symlink=False, duplicate=False, extra=None,
                      evaluation=None, v2_license=None):
        rows = rows or make_records()
        files = {name + '.jsonl': jsonl(records) for name, records in rows.items()}
        files.update({'ATTRIBUTION.txt': b'Fixture attribution.', 'LICENSE-APACHE-2.0.txt': b'Fixture Apache license.'})
        if cc_name:
            files[cc_name] = b'Fixture CC license.'
        if v2_license:
            files[v2_license] = b'Fixture V2 license.'
        fields = {}
        if evaluation is not None:
            files[sft.V2_EVALUATION] = evaluation
            fields = {'schema_version': 2, 'evaluation_cases': len(evaluation.splitlines())}
        manifest = {
            'data_mode': sft.AUTO_CURATED_PILOT,
            'seed': 42,
            'splits': {name: len(records) for name, records in rows.items()},
            'sha256': {name: sft.digest_bytes(payload) for name, payload in files.items()},
            **fields,
            **(overrides or {}),
        }
        files['manifest.json'] = json.dumps(manifest).encode()
        if tamper:
            files[tamper] += b'extra'
        with zipfile.ZipFile(self.archive, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, payload in files.items():
                if symlink and name == 'ATTRIBUTION.txt':
                    info = zipfile.ZipInfo(name)
                    info.create_system = 3
                    info.external_attr = (stat.S_IFLNK | 0o777) << 16
                    archive.writestr(info, payload)
                else:
                    archive.writestr(name, payload)
            if duplicate:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore', UserWarning)
                    archive.writestr('ATTRIBUTION.txt', b'duplicate')
            if extra:
                archive.writestr(extra, b'extra')
        return manifest

    def load_auto(self):
        manifest = sft.extract_pilot_zip(self.archive, self.destination)
        return sft.load_splits(self.directory, self.destination, AUTO_PLAN, pilot_manifest=manifest)

    def test_pilot_round_trip_verifies_manifest_and_preserves_test_split(self):
        manifest = self.write_archive()
        data = self.load_auto()
        self.assertEqual(set(data.splits), set(sft.SPLITS))
        self.assertEqual(data.manifest['data_mode'], sft.AUTO_CURATED_PILOT)
        self.assertEqual(data.manifest['pilot_package']['sha256'], manifest['sha256'])
        self.assertEqual(data.manifest['full_split_counts'], manifest['splits'])
        self.assertEqual(data.manifest['selected_counts'], {'train': 1, 'validation': 1})
        self.assertEqual([record.data['id'] for record in data.splits['test']], ['record-2'])

    def test_kaggle_pinned_zip_and_uploaded_flat_files_produce_same_manifest(self):
        self.write_archive(evaluation=b'{}\n')
        mount = self.directory / 'v2-input'
        mount.mkdir()
        original = mount / sft.KAGGLE_V2_ZIP
        self.archive.rename(original)
        with zipfile.ZipFile(original) as archive:
            manifest_sha = sft.digest_bytes(archive.read('manifest.json'))
            for name in archive.namelist():
                (mount / name).write_bytes(archive.read(name))
        args = SimpleNamespace(runtime='kaggle', dataset_zip=sft.KAGGLE_V2_ZIP)
        with patch.object(sft, 'KAGGLE_V2_MANIFEST_SHA256', manifest_sha):
            archived = sft.pilot_input_manifest(args, mount, self.directory, self.destination)
            destination = self.directory / 'flat'
            destination.mkdir()
            original.unlink()
            expanded = sft.pilot_input_manifest(args, mount, self.directory, destination)
            self.assertEqual(archived, expanded)
            self.assertEqual({p.name: p.read_bytes() for p in self.destination.iterdir()},
                             {p.name: p.read_bytes() for p in destination.iterdir()})
            self.assertFalse((destination / sft.V2_EVALUATION).exists())
            (mount / 'train.jsonl').write_bytes(b'corrupted')
            tampered = self.directory / 'tampered'
            tampered.mkdir()
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                sft.pilot_input_manifest(args, mount, self.directory, tampered)
            self.assertEqual(list(tampered.iterdir()), [])

    def test_kaggle_rejects_old_run_and_nonfull_configuration(self):
        common = [
            'NEW_RUN', '--runtime', 'kaggle', '--input-root', '/kaggle/input/v2',
            '--checkpoint-dataset', 'owner/checkpoint', '--dataset-zip', sft.KAGGLE_V2_ZIP,
            '--data-mode', 'AUTO_CURATED_PILOT', '--full', '--confirm-auto-curated-full',
        ]
        valid = sft.cli([*common, '--run-id', 'kaggle-v2-fixture'])
        sft.validate_runtime_options(valid)
        with self.assertRaisesRegex(ValueError, 'tiền tố'):
            sft.validate_runtime_options(sft.cli([*common, '--run-id', sft.V1_RUN_ID]))
        with self.assertRaisesRegex(ValueError, 'FULL V2'):
            sft.validate_runtime_options(sft.cli([*common, '--run-id', valid.run_id, '--epochs', '3']))

    def test_kaggle_attachment_stays_under_read_only_input(self):
        mount = self.directory / 'input'
        mount.mkdir()
        dataset = mount / 'owner' / 'v2'
        dataset.mkdir(parents=True)
        with patch.object(sft, 'KAGGLE_ROOT', self.directory):
            self.assertEqual(sft.kaggle_attachment(dataset), dataset.resolve())
            for bad in (mount, self.destination, Path('../v2')):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    sft.kaggle_attachment(bad)

    def test_zip_rejects_traversal_extras_duplicates_and_symlink(self):
        for kwargs in ({'extra': '../escape.txt'}, {'extra': 'notes.txt'}, {'duplicate': True}, {'symlink': True}):
            self.write_archive(**kwargs)
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, 'ZIP pilot'):
                self.load_auto()
            self.assertEqual(list(self.destination.iterdir()), [])
            self.assertFalse((self.directory / 'escape.txt').exists())

    def test_zip_bad_checksum_does_not_leave_partial_payload(self):
        self.write_archive(tamper='LICENSE-APACHE-2.0.txt')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.load_auto()
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_manifest_rejects_wrong_mode_seed_or_missing_attribution_hash(self):
        for overrides in ({'data_mode': sft.HUMAN_APPROVED}, {'seed': 43}, {'sha256': {}}):
            self.write_archive(overrides=overrides)
            with self.subTest(overrides=overrides), self.assertRaisesRegex(ValueError, 'Manifest'):
                self.load_auto()
            self.assertEqual(list(self.destination.iterdir()), [])

    def test_manifest_counts_and_cross_split_leakage_are_replayed_on_load(self):
        rows = make_records()
        self.write_archive(rows=rows, overrides={'splits': {'train': 1, 'validation': 1, 'test': 3}})
        with self.assertRaisesRegex(ValueError, 'Số dòng'):
            self.load_auto()

        rows['test'][0]['source_group'] = rows['train'][0]['source_group']
        self.write_archive(rows=rows)
        destination = self.directory / 'second'
        destination.mkdir()
        manifest = sft.extract_pilot_zip(self.archive, destination)
        with self.assertRaisesRegex(ValueError, 'nhóm nguồn'):
            sft.load_splits(self.directory, destination, AUTO_PLAN, pilot_manifest=manifest)

    def test_cc_pilot_requires_license_and_accepts_html(self):
        rows = make_records(license_name='CC BY-SA 3.0')
        self.write_archive(rows=rows)
        with self.assertRaisesRegex(ValueError, 'ZIP thiếu giấy phép CC BY-SA 3.0'):
            self.load_auto()
        self.write_archive(rows=rows, cc_name='LICENSE-CC-BY-SA-3.0.html')
        destination = self.directory / 'with-license'
        destination.mkdir()
        manifest = sft.extract_pilot_zip(self.archive, destination)
        data = sft.load_splits(self.directory, destination, AUTO_PLAN, pilot_manifest=manifest)
        self.assertEqual(data.manifest['data_mode'], sft.AUTO_CURATED_PILOT)

    def test_human_requires_provenance_and_explicit_confirmation(self):
        def put_splits(permission):
            for name, rows in make_records(permission).items():
                (self.destination / (name + '.jsonl')).write_bytes(jsonl(rows))

        put_splits(HUMAN_PERMISSION)
        with self.assertRaisesRegex(ValueError, 'HUMAN_APPROVED'):
            sft.load_splits(self.directory, self.destination, HUMAN_PLAN)
        data = sft.load_splits(self.directory, self.destination, HUMAN_PLAN, reviewed=True)
        self.assertEqual(data.manifest['data_mode'], sft.HUMAN_APPROVED)
        for permission in (PILOT_PERMISSION, 'Bài tập chưa có nhãn xác nhận', 'DRAFT | Bài tập gốc'):
            put_splits(permission)
            with self.subTest(permission=permission), self.assertRaises(ValueError):
                sft.load_splits(self.directory, self.destination, HUMAN_PLAN, reviewed=True)

    def test_auto_cannot_accept_approved_human_label(self):
        self.write_archive(rows=make_records(HUMAN_PERMISSION))
        with self.assertRaisesRegex(ValueError, 'cần nhãn AUTO_CURATED_PILOT'):
            self.load_auto()

    def test_preflight_scans_even_rows_not_selected_for_fit(self):
        sample = sft.PreparedData({'train': ['selected', 'unselected'], 'validation': ['eval'], 'test': ['heldout']}, ['selected'], ['eval'], {})
        encoded = {'input_ids': [11, 31, 32], 'labels': [sft.IGNORE_INDEX, 31, 32]}
        with patch.object(sft, 'encode_example', return_value=encoded) as encoder:
            train, validation, summary = sft.preflight_tokens(object(), sample, 1024)
        self.assertEqual([call.args[1] for call in encoder.call_args_list], ['selected', 'unselected', 'eval', 'heldout'])
        self.assertEqual((train, validation), ([encoded], [encoded]))
        self.assertEqual(summary['splits']['test'], {'rows': 1, 'max_tokens': 3, 'assistant_tokens': 2, 'masked_tokens': 1})

    def test_preflight_fails_closed_when_heldout_tokenization_is_invalid(self):
        sample = sft.PreparedData({'train': ['selected'], 'validation': ['eval'], 'test': ['heldout']}, ['selected'], ['eval'], {})
        encoded = {'input_ids': [11, 31, 32], 'labels': [sft.IGNORE_INDEX, 31, 32]}
        with (
            patch.object(sft, 'encode_example', side_effect=[encoded, encoded, ValueError('heldout quá dài')]),
            self.assertRaisesRegex(ValueError, 'heldout'),
        ):
            sft.preflight_tokens(object(), sample, 1024)

    def test_cli_modes_full_confirmation_and_identity_are_distinct(self):
        base = ['NEW_RUN', '--run-id', 'test-a']
        auto = [*base, '--data-mode', 'AUTO_CURATED_PILOT', '--dataset-zip', 'test-pilot.zip']
        for flags in ([*auto, '--full'], [*auto, '--reviewed'], [*auto, '--tokenizer-preflight'], [*base, '--sample', '--full']):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                sft.validate_data_options(sft.cli(flags))
        sft.validate_data_options(sft.cli([*auto, '--full', '--confirm-auto-curated-full']))
        sft.validate_data_options(sft.cli([*auto, '--full', '--preflight', '--tokenizer-preflight']))
        config = Path(sft.__file__).with_name('model-config.json')
        plan = sft.read_plan(config, sft.cli(auto))
        human = sft.read_plan(config, sft.cli([*base, '--dataset-folder', 'approved', '--reviewed']))
        self.assertEqual(plan['data_mode'], sft.AUTO_CURATED_PILOT)
        self.assertEqual(human['data_mode'], sft.HUMAN_APPROVED)
        self.assertGreater(plan['workflow_version'], 1)
        self.assertNotEqual(sft.json_bytes(plan), sft.json_bytes(human))

    def test_v2_package_hashes_and_counts_eval_without_writing_it_for_training(self):
        evaluation = b'{"id":"case one"}\n{"id":"case two"}'
        self.write_archive(evaluation=evaluation)
        data = self.load_auto()
        self.assertEqual(data.manifest['pilot_package']['schema_version'], 2)
        self.assertFalse((self.destination / sft.V2_EVALUATION).exists())
        self.assertEqual(set(data.splits), set(sft.SPLITS))
        output = self.directory / 'evaluation-extracted'
        output.mkdir()
        manifest = sft.extract_pilot_zip(self.archive, output, include_evaluation=True)
        self.assertEqual(manifest['evaluation_cases'], 2)
        self.assertEqual((output / sft.V2_EVALUATION).read_bytes(), evaluation)

    def test_v2_blocks_bad_eval_counts_digests_and_missing_licenses(self):
        eval_rows = b'{"id":"case"}\n'
        for kwargs, error in (
            ({'overrides': {'evaluation_cases': 2}}, 'Số ca đo|Số ca đánh giá'),
            ({'tamper': sft.V2_EVALUATION}, 'SHA-256'),
            ({'overrides': {'schema_version': 1}}, 'schema_version 2'),
        ):
            self.write_archive(evaluation=eval_rows, **kwargs)
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, error):
                self.load_auto()
            self.assertEqual(list(self.destination.iterdir()), [])
        self.write_archive(evaluation=eval_rows, rows=make_records(license_name='CC-BY-4.0'))
        with self.assertRaisesRegex(ValueError, 'thiếu giấy phép'):
            self.load_auto()

    def test_v2_identity_stays_distinct_and_protects_v1_run_id(self):
        config = Path(sft.__file__).with_name('model-config.json')
        args = sft.cli(['NEW_RUN', '--run-id', 'fresh-v2', '--data-mode', sft.AUTO_CURATED_PILOT,
                        '--dataset-zip', 'pilot.zip', '--full', '--confirm-auto-curated-full'])
        plan = sft.read_plan(config, args)
        old = sft.v2_plan(plan, SimpleNamespace(manifest={'pilot_package': {'manifest_sha256': 'a' * 64}}))
        self.assertEqual(plan, old)
        new = sft.v2_plan(plan, SimpleNamespace(
            manifest={'pilot_package': {'schema_version': 2, 'manifest_sha256': 'b' * 64}},
        ))
        self.assertEqual(new['evaluation'], 'epoch-validation-best')
        self.assertEqual(new['pilot_manifest_sha256'], 'b' * 64)
        self.assertEqual(new['workflow_version'], sft.V2_WORKFLOW_VERSION)
        with self.assertRaisesRegex(ValueError, 'Mã lượt V1'):
            sft.require_v2_run_id(new, sft.V1_RUN_ID)

    def test_v21_uses_a_distinct_full_training_plan(self):
        args = sft.cli(['NEW_RUN', '--runtime', 'kaggle', '--run-id', 'kaggle-v21-test',
                        '--input-root', '/kaggle/input/v21', '--checkpoint-dataset', 'auto',
                        '--dataset-zip', sft.KAGGLE_V21_ZIP, '--full', '--epochs', '5',
                        '--data-mode', sft.AUTO_CURATED_PILOT, '--confirm-auto-curated-full'])
        sft.validate_runtime_options(args)
        config = Path(sft.__file__).with_name('model-config.json')
        base = sft.read_plan(config, args)
        with self.assertRaisesRegex(ValueError, 'epoch'):
            sft.read_plan(config, SimpleNamespace(**{**vars(args), 'epochs': 6}))
        v2_args = SimpleNamespace(**{
            **vars(args), 'dataset_zip': sft.KAGGLE_V2_ZIP, 'run_id': 'kaggle-v2-test',
            'checkpoint_dataset': 'owner/v2-checkpoint',
        })
        with self.assertRaisesRegex(ValueError, 'số epoch'):
            sft.validate_runtime_options(v2_args)
        v2_base = sft.read_plan(config, SimpleNamespace(**{**vars(v2_args), 'epochs': 2}))
        package = {'schema_version': 2, 'manifest_sha256': 'a' * 64}
        v2 = sft.v2_plan(v2_base, SimpleNamespace(manifest={'pilot_package': package}))
        data = SimpleNamespace(train=[None] * 1600, manifest={
            'pilot_package': {**package, 'dataset': sft.V21_DATASET_TAG},
        })
        v21 = sft.v2_plan(base, data)
        self.assertEqual(v2['learning_rate'], 1e-4)
        self.assertEqual(v2['scheduler'], 'linear')
        self.assertNotIn('early_stopping_patience', v2)
        self.assertEqual(v21['workflow_version'], sft.V21_WORKFLOW_VERSION)
        self.assertEqual(v21['learning_rate'], 5e-5)
        self.assertEqual(v21['scheduler'], 'cosine')
        self.assertEqual(v21['warmup_ratio'], 0.03)
        self.assertEqual(v21['warmup_steps'], 0)
        self.assertEqual(v21['epochs'], 5)
        self.assertEqual((v21['max_steps'], v21['eval_steps'], v21['save_steps']), (1000, 100, 100))
        self.assertEqual((v21['early_stopping_patience'], v21['early_stopping_threshold']), (3, 0.001))
        for key in ('quant_type', 'assistant_labeling', 'gradient_accumulation_steps', 'evaluation'):
            self.assertEqual(v21[key], v2[key])
        with self.assertRaisesRegex(ValueError, 'mã lượt Kaggle mới'):
            sft.v2_plan({**base, 'run_id': 'kaggle-v2-old'}, data)
        data.train.append(None)
        with self.assertRaisesRegex(ValueError, 'hai nửa epoch'):
            sft.v2_plan(base, data)

    def test_v21_zip_is_pinned_and_marks_only_new_workflow(self):
        self.write_archive(evaluation=b'{}\n', overrides={'dataset': sft.V21_DATASET_TAG})
        archive = self.directory / sft.KAGGLE_V21_ZIP
        self.archive.rename(archive)
        with zipfile.ZipFile(archive) as source:
            digest = sft.digest_bytes(source.read('manifest.json'))
        args = SimpleNamespace(runtime='kaggle', dataset_zip=archive.name)
        with patch.object(sft, 'KAGGLE_V21_MANIFEST_SHA256', '0' * 64), self.assertRaisesRegex(ValueError, 'SHA-256'):
            sft.pilot_input_manifest(args, self.directory, self.directory, self.destination)
        with patch.object(sft, 'KAGGLE_V21_MANIFEST_SHA256', digest):
            manifest = sft.pilot_input_manifest(args, self.directory, self.directory, self.destination)
        data = sft.load_splits(self.directory, self.destination, {**AUTO_PLAN, 'scope': 'full'},
                               pilot_manifest=manifest)
        self.assertEqual(data.manifest['pilot_package']['dataset'], sft.V21_DATASET_TAG)
        self.assertEqual(data.manifest['pilot_package']['manifest_sha256'], digest)

    def test_v21_early_stopping_replays_persisted_history(self):
        plan = {'early_stopping_patience': 3, 'early_stopping_threshold': 0.001,
                'max_steps': 1000, 'eval_steps': 100, 'save_steps': 100}
        progress = {key: plan[key] for key in ('max_steps', 'eval_steps', 'save_steps')}
        improving = [{'step': 100, 'eval_loss': 1.0}, {'step': 100, 'loss': 0.2},
                     {'step': 200, 'eval_loss': 0.999}, {'step': 300, 'eval_loss': 0.9988},
                     {'step': 400, 'eval_loss': 0.99}]
        stale = [*improving, {'step': 500, 'eval_loss': 0.9901}, {'step': 600, 'eval_loss': 0.9899}]
        stopped = [*stale, {'step': 700, 'eval_loss': 0.9898}]
        self.assertIsNone(sft.early_stopping_step(stale, plan))
        self.assertEqual(sft.early_stopping_step(stopped, plan), 700)
        self.assertFalse(sft.terminal_checkpoint({**progress, 'global_step': 600, 'log_history': stale}, plan))
        self.assertTrue(sft.terminal_checkpoint({**progress, 'global_step': 700, 'log_history': stopped}, plan))
        self.assertFalse(sft.terminal_checkpoint({**progress, 'global_step': 700, 'log_history': stopped}, {}))
        decreasing = [{'step': step, 'eval_loss': 1 - step / 10_000} for step in range(100, 1001, 100)]
        self.assertIsNone(sft.early_stopping_step(decreasing, plan))
        self.assertTrue(sft.terminal_checkpoint({**progress, 'global_step': 1000, 'log_history': decreasing}, plan))
        with self.assertRaisesRegex(ValueError, 'lịch optimizer'):
            sft.terminal_checkpoint({**progress, 'max_steps': 600, 'global_step': 600}, plan)
        with self.assertRaisesRegex(ValueError, 'không khớp bước early stopping'):
            sft.terminal_checkpoint({**progress, 'global_step': 800, 'log_history': stopped}, plan)

    def test_v21_trainer_callback_stops_after_three_stale_validations_and_saves_strict_best(self):
        args = sft.cli(['NEW_RUN', '--run-id', 'kaggle-v21-callback', '--data-mode', sft.AUTO_CURATED_PILOT,
                        '--dataset-zip', sft.KAGGLE_V21_ZIP, '--full', '--epochs', '5'])
        base = sft.read_plan(Path(sft.__file__).with_name('model-config.json'), args)
        plan = sft.v2_plan(base, SimpleNamespace(train=[None] * 1600, manifest={'pilot_package': {
            'schema_version': 2, 'manifest_sha256': 'a' * 64, 'dataset': sft.V21_DATASET_TAG,
        }}))
        scaler = Mock()
        scaler.state_dict.return_value = {'scale': 1}

        class StubTrainer:
            def __init__(self, **options):
                self.args = options['args']
                self.callback = options['callbacks'][0]
                self.accelerator = SimpleNamespace(scaler=scaler)

        modules = {
            'numpy': SimpleNamespace(),
            'transformers': SimpleNamespace(
                Trainer=StubTrainer, TrainerCallback=object,
                TrainingArguments=lambda **arguments: SimpleNamespace(**arguments, world_size=1),
            ),
            'transformers.trainer': SimpleNamespace(safe_globals=Mock()),
        }
        work = self.destination / 'v21'
        publish = Mock()
        tokenizer = SimpleNamespace(pad_token_id=0)
        with patch.dict(sys.modules, modules):
            trainer, _ = sft.construct_trainer(None, None, tokenizer, plan, work, [], [], None, publish)
        self.assertEqual((trainer.args.lr_scheduler_type, trainer.args.warmup_ratio), ('cosine', 0.03))
        self.assertEqual((trainer.args.eval_strategy, trainer.args.save_strategy), ('steps', 'steps'))
        self.assertEqual((trainer.args.max_steps, trainer.args.eval_steps, trainer.args.save_steps), (1000, 100, 100))
        state = SimpleNamespace(global_step=100, max_steps=1000, epoch=0.5, eval_steps=100, save_steps=100,
                                best_metric=0.8, best_global_step=100, log_history=[{'eval_loss': 0.8, 'step': 100}])
        control = SimpleNamespace(should_training_stop=False, should_evaluate=False, should_save=False)
        callback = trainer.callback
        callback.on_train_begin(trainer.args, state, control)
        with self.assertRaisesRegex(RuntimeError, 'lịch optimizer'):
            callback.on_train_begin(trainer.args, SimpleNamespace(**{**vars(state), 'save_steps': 25}), control)
        callback.on_evaluate(trainer.args, state, control, {'eval_loss': 0.8})
        self.assertFalse(control.should_training_stop)
        callback.on_save(trainer.args, state, control)
        publish.assert_called_once_with(work / 'checkpoint-100', 0.8)

        for step, loss in ((200, 0.81), (300, 0.8), (400, 0.7999)):
            state.global_step, state.epoch = step, step / 200
            state.log_history.append({'eval_loss': loss, 'step': step})
            control.should_save = False
            callback.on_evaluate(trainer.args, state, control, {'eval_loss': loss})
            self.assertEqual(control.should_training_stop, step == 400)
        self.assertTrue(control.should_training_stop)
        self.assertTrue(control.should_save)
        # Transformers updates its strict best after on_evaluate and before on_save.
        state.best_metric, state.best_global_step = 0.7999, 400
        callback.on_save(trainer.args, state, control)
        publish.assert_called_with(work / 'checkpoint-400', 0.7999)

    def test_v21_four_way_evaluation_needs_two_distinct_read_only_references(self):
        flags = ['EVALUATE_ONLY', '--runtime', 'kaggle', '--run-id', 'kaggle-v21-test', '--input-root',
                 '/kaggle/input/v21', '--checkpoint-dataset', 'auto', '--dataset-zip', sft.KAGGLE_V21_ZIP,
                 '--v1-adapter-root', '/kaggle/input/adapters/v1', '--v1-run-id', 'run-v1']
        references = ['--v2-adapter-root', '/kaggle/input/adapters/v2', '--v2-run-id', 'kaggle-v2-test']
        args = sft.cli([*flags, *references])
        sft.validate_data_options(args)
        sft.validate_runtime_options(args)
        with self.assertRaisesRegex(ValueError, 'adapter V2'):
            sft.validate_runtime_options(sft.cli(flags))
        args.v2_run_id = args.v1_run_id
        with self.assertRaisesRegex(ValueError, 'mã lượt đối chứng riêng'):
            sft.validate_runtime_options(args)

    def continuation_fixture(self):
        args = sft.cli(['NEW_RUN', '--runtime', 'kaggle', '--run-id', sft.CONTINUATION_PREFIX + 'test',
                        '--input-root', '/kaggle/input/v21', '--checkpoint-dataset', 'auto',
                        '--dataset-zip', sft.KAGGLE_V21_ZIP, '--full', '--epochs', '2',
                        '--data-mode', sft.AUTO_CURATED_PILOT, '--confirm-auto-curated-full', '--continue-best'])
        sft.validate_runtime_options(args)
        project = Path(sft.__file__).parent
        data = SimpleNamespace(train=[None] * 1600, manifest={'pilot_package': {
            'schema_version': 2, 'manifest_sha256': sft.KAGGLE_V21_MANIFEST_SHA256, 'dataset': sft.V21_DATASET_TAG,
        }})
        base = sft.read_plan(project / 'model-config.json', args)
        plan = sft.v2_plan(base, data, continue_best=True)
        environment = {
            'provider': 'kaggle', 'chat_template_sha256': 'a' * 64,
            'packages': {**sft.PINS, 'tokenizers': 'fixture', 'torch': 'fixture'},
            'source_sha256': {'train_sft.py': sft.digest_file(project / 'train_sft.py'), 'dataset.py': 'b' * 64},
        }
        return args, data, plan, environment

    def test_continuation_schedule_and_release_gate_use_parent_baseline(self):
        args, _, plan, _ = self.continuation_fixture()
        self.assertEqual((plan['learning_rate'], plan['max_steps'], plan['eval_steps'], plan['save_steps']),
                         (1e-5, 400, 100, 100))
        raw_loss = 0.4690629
        origin = {'loss': raw_loss}
        continued = {**plan, 'continuation_origin': origin}
        history = [{'step': step, 'eval_loss': loss} for step, loss in ((100, .47), (200, .4693), (300, .4695))]
        self.assertEqual(sft.early_stopping_step(history, continued), 300)
        history[-1]['eval_loss'] = 0.467
        self.assertIsNone(sft.early_stopping_step(history, continued))
        self.assertFalse(sft.beats_continuation_source(0.469063, origin))
        self.assertFalse(sft.beats_continuation_source(raw_loss, origin))
        self.assertTrue(sft.beats_continuation_source(raw_loss - 1e-8, origin))
        args.run_id = sft.CONTINUATION_SOURCE_RUN
        with self.assertRaisesRegex(ValueError, 'mã riêng'):
            sft.validate_runtime_options(args)
        args.run_id = plan['run_id']
        args.checkpoint_dataset = 'owner/source'
        sft.validate_runtime_options(args)
        args.checkpoint_dataset = 'owner/bad ref'
        with self.assertRaisesRegex(ValueError, 'owner/slug'):
            sft.validate_runtime_options(args)

    def test_continuation_validates_destination_against_explicit_and_automatic_source(self):
        args, _, _, _ = self.continuation_fixture()
        run = self.directory / args.run_id
        args.checkpoint_dataset = 'owner/child'
        args.source_checkpoint_dataset = 'Owner/parent'
        remote = SimpleNamespace(owner='owner', reference='owner/child')
        destination = Mock(remote=remote)
        with patch.object(kaggle_storage.KaggleRunStore, 'from_secret', return_value=destination) as connect:
            self.assertIs(sft.prepare_kaggle_run(args, self.directory, run), destination)
            connect.assert_called_once_with('owner/child', self.directory)
            destination.prepare.assert_called_once_with(run, mode='NEW_RUN', require_fresh=True)
            destination.prepare.reset_mock()
            remote.reference = 'owner/parent'
            with self.assertRaisesRegex(ValueError, 'khác kho nguồn'):
                sft.prepare_kaggle_run(args, self.directory, run)
            args.source_checkpoint_dataset = 'auto'
            remote.reference = 'owner/' + kaggle_storage.run_dataset_slug(sft.CONTINUATION_SOURCE_RUN)
            with self.assertRaisesRegex(ValueError, 'khác kho nguồn'):
                sft.prepare_kaggle_run(args, self.directory, run)
            destination.prepare.assert_not_called()

    def test_continuation_verifies_completed_step_400_and_reads_source_store_only(self):
        _, data, plan, environment = self.continuation_fixture()
        fingerprint = sft.digest_bytes(sft.json_bytes(data.manifest))
        source = self.directory / 'candidate'
        source.mkdir()
        for name in ('adapter_model.safetensors', 'tokenizer_config.json', 'tokenizer.json'):
            (source / name).write_bytes(b'step 400 fixture')
        sft.json_file(source / 'adapter_config.json', {
            'base_model_name_or_path': sft.MODEL_ID, 'revision': sft.MODEL_REVISION, 'peft_type': 'LORA',
        })
        parent = self.directory / sft.CONTINUATION_SOURCE_RUN
        parent.mkdir()
        identity = {
            'model_id': sft.MODEL_ID, 'model_revision': sft.MODEL_REVISION, 'dataset_fingerprint': fingerprint,
            'training': {**plan, 'run_id': sft.CONTINUATION_SOURCE_RUN, 'epochs': 5, 'learning_rate': 5e-5},
            'environment': {**environment, 'source_sha256': {**environment['source_sha256'],
                                                            'train_sft.py': sft.CONTINUATION_SOURCE_TRAINER_SHA256}},
        }
        loss = 0.46906312
        sft.publish_adapter(source, parent / 'adapter', identity, 400, validation_loss=loss)
        parent_report = parent / 'reports' / 'new-run-700.json'
        report = {'identity': identity, 'status': 'completed', 'global_step': 700,
                  'selected_adapter': {'step': 400, 'loss': loss}}
        sft.json_file(parent_report, report)
        store = Mock()
        store.prepare.side_effect = lambda target, **_: shutil.copytree(parent, target)
        with patch('kaggle_storage.KaggleRunStore.from_secret', return_value=store) as connect:
            origin = sft.restore_continuation_source('auto', self.directory, self.destination,
                                                   fingerprint, plan, environment)
        connect.assert_called_once_with('auto', self.directory, run_id=sft.CONTINUATION_SOURCE_RUN)
        self.assertEqual(store.prepare.call_args.kwargs, {'mode': 'EVALUATE_ONLY'})
        store.publish.assert_not_called()
        self.assertEqual((origin['step'], origin['loss']), (400, loss))
        self.assertEqual((self.destination / 'adapter_model.safetensors').read_bytes(), b'step 400 fixture')
        with self.assertRaisesRegex(ValueError, 'dataset, tokenizer'):
            sft.load_continuation_adapter(parent, self.destination, '0' * 64, plan, environment)
        sft.json_file(parent_report, {**report, 'status': 'waiting_for_resume'})
        with self.assertRaisesRegex(ValueError, 'báo cáo đã hoàn thành'):
            sft.load_continuation_adapter(parent, self.destination, fingerprint, plan, environment)
        manifest_path = parent / 'adapter' / 'training-manifest.json'
        manifest = json.loads(manifest_path.read_bytes())
        sft.json_file(manifest_path, {**manifest, 'global_step': 700})
        with self.assertRaisesRegex(ValueError, 'step 400'):
            sft.load_continuation_adapter(parent, self.destination, fingerprint, plan, environment)

    def test_continued_peft_requires_exact_weights_and_trainable_adapter(self):
        _, _, plan, _ = self.continuation_fixture()
        base = SimpleNamespace(config=SimpleNamespace(use_cache=True))
        adapter = self.directory / 'seed'
        model = Mock()
        model.peft_config = {'default': SimpleNamespace(r=16, lora_alpha=32, lora_dropout=0.05,
                                                       bias='none', task_type='CAUSAL_LM')}
        model.named_parameters.return_value = [('q_proj.lora_A.default.weight', SimpleNamespace(requires_grad=True))]
        weight = Mock(dtype='float32')
        weights = {'q_proj.lora_A.weight': weight}
        peft = SimpleNamespace(
            LoraConfig=Mock(), PeftModel=SimpleNamespace(from_pretrained=Mock(return_value=model)),
            TaskType=SimpleNamespace(CAUSAL_LM='CAUSAL_LM'), get_peft_model=Mock(),
            get_peft_model_state_dict=Mock(return_value=weights), prepare_model_for_kbit_training=Mock(return_value=base),
        )
        loader = Mock(return_value=weights)
        torch = SimpleNamespace(equal=Mock(return_value=True))
        with patch.object(sft, 'quantized_base', return_value=base), patch.dict(sys.modules, {
            'peft': peft, 'safetensors.torch': SimpleNamespace(load_file=loader),
        }):
            self.assertIs(sft.training_model(torch, {}, plan, initial_adapter=adapter), model)
            peft.PeftModel.from_pretrained.assert_called_once_with(base, str(adapter), is_trainable=True,
                                                                  local_files_only=True)
            peft.get_peft_model.assert_not_called()
            peft.get_peft_model_state_dict.return_value = {}
            with self.assertRaisesRegex(ValueError, 'không nạp đúng'):
                sft.training_model(torch, {}, plan, initial_adapter=adapter)

    def test_continuation_terminal_resume_retains_only_better_adapter_and_is_idempotent(self):
        args, data, plan, environment = self.continuation_fixture()
        args.mode = 'RESUME'
        origin = {'run_id': sft.CONTINUATION_SOURCE_RUN, 'step': 400, 'loss': 0.46906315,
                  'manifest_sha256': 'c' * 64, 'adapter_sha256': 'd' * 64}
        identity = {'model_id': sft.MODEL_ID, 'model_revision': sft.MODEL_REVISION,
                    'dataset_fingerprint': sft.digest_bytes(sft.json_bytes(data.manifest)),
                    'training': {**plan, 'continuation_origin': origin}, 'environment': environment}
        torch = SimpleNamespace(cuda=SimpleNamespace(reset_peak_memory_stats=Mock(), max_memory_allocated=lambda _: 0))
        for loss, retained in ((0.4689, True), (0.469063, False)):
            with self.subTest(loss=loss):
                trial = self.directory / str(loss)
                run = trial / args.run_id
                run.mkdir(parents=True)
                sft.json_file(run / sft.CONTINUATION_SOURCE_FILE, origin)
                local = trial / 'checkpoint-300'
                local.mkdir()
                for name in checkpoint.REQUIRED_FILES | {'tokenizer.json', 'tokenizer_config.json'}:
                    (local / name).write_bytes(b'fixture, no optimizer or model loaded')
                sft.json_file(local / 'adapter_config.json', {
                    'base_model_name_or_path': sft.MODEL_ID, 'revision': sft.MODEL_REVISION, 'peft_type': 'LORA',
                })
                sft.json_file(local / 'trainer_state.json', {
                    'global_step': 300, 'max_steps': 400, 'eval_steps': 100, 'save_steps': 100,
                    'best_global_step': 300, 'best_metric': loss,
                    'log_history': [{'step': step, 'eval_loss': value}
                                    for step, value in ((100, .47), (200, .47), (300, loss))],
                })
                checkpoint.publish_checkpoint(local, run / 'checkpoints', identity)
                if retained:
                    sft.publish_best_candidate(local, run, trial, identity, loss)
                store = Mock()
                with (
                    patch.dict(sys.modules, {'transformers': SimpleNamespace(set_seed=Mock())}),
                    patch.object(sft, 'load_tokenizer', return_value=(object(), {})),
                    patch.object(sft, 'preflight_tokens', return_value=([], [], {})),
                    patch.object(sft, 'run_environment', return_value=environment),
                    patch.object(sft, 'training_model', side_effect=AssertionError('unexpected model load')),
                    patch.object(sft, 'restore_continuation_source', side_effect=AssertionError('unexpected parent read')),
                ):
                    sft.fit(args, trial, trial, run, data, plan, torch, {}, store=store)
                    sft.fit(args, trial, trial, run, data, plan, torch, {}, store=store)
                store.publish.assert_called_once_with(run)
                report = json.loads((run / 'reports' / sft.CONTINUATION_REPORT).read_bytes())
                self.assertEqual(report['validation_loss'], loss)
                self.assertEqual(report['retained_adapter'], retained)
                self.assertTrue(report['resume_proof']['finalized_without_optimizer_update'])
                self.assertEqual((run / 'adapter').is_dir(), retained)

    def test_v1_restore_fallback_keeps_all_but_the_audited_origin_source_digest(self):
        identity = {'training': {'workflow_version': sft.WORKFLOW_VERSION}, 'dataset_fingerprint': 'a' * 64,
                    'environment': {'source_sha256': {'train_sft.py': 'b' * 64, 'checkpoint.py': 'c' * 64}}}
        mismatch = CheckpointError('Checkpoint không tương thích với model, dataset, huấn luyện hoặc môi trường.')
        with patch('checkpoint.restore_checkpoint', side_effect=[mismatch, self.destination]) as restore:
            verified, legacy = sft.restore_training_checkpoint(self.directory, self.destination, identity, requested=25)
        self.assertEqual(restore.call_count, 2)
        self.assertEqual(verified, self.destination)
        self.assertEqual(legacy['environment']['source_sha256']['train_sft.py'], sft.V1_TRAINER_SHA256)
        self.assertEqual(legacy['environment']['source_sha256']['checkpoint.py'], 'c' * 64)
        self.assertEqual(legacy['dataset_fingerprint'], identity['dataset_fingerprint'])
        v2 = {**identity, 'training': {'workflow_version': sft.V2_WORKFLOW_VERSION}}
        with patch('checkpoint.restore_checkpoint', side_effect=mismatch) as restore, self.assertRaises(CheckpointError):
            sft.restore_training_checkpoint(self.directory, self.destination, v2, requested=None)
        restore.assert_called_once()

    def test_best_adapter_snapshot_precedes_rolling_checkpoint_and_can_promote_earlier(self):
        output = self.directory / 'run'
        output.mkdir()
        identity = {'model_id': sft.MODEL_ID, 'model_revision': sft.MODEL_REVISION}
        for step, loss in ((21, 0.8), (42, 1.0)):
            local = self.directory / f'checkpoint-{step}'
            local.mkdir()
            for name in ('adapter_model.safetensors', 'tokenizer_config.json', 'tokenizer.json'):
                (local / name).write_text(f'{step}', encoding='utf-8')
            (local / 'adapter_config.json').write_text(json.dumps({
                'base_model_name_or_path': sft.MODEL_ID, 'revision': sft.MODEL_REVISION, 'peft_type': 'LORA',
            }), encoding='utf-8')
            sft.publish_best_candidate(local, output, self.directory, identity, loss)
            sft.publish_best_candidate(local, output, self.directory, identity, loss)
        self.assertTrue(sft.epoch_boundary(SimpleNamespace(global_step=21, max_steps=42, epoch=1.0)))
        self.assertFalse(sft.epoch_boundary(SimpleNamespace(global_step=25, max_steps=42, epoch=1.19)))
        selected = sft.promote_best_candidate({'best_global_step': 21, 'best_metric': 0.8},
                                              output, self.directory, identity, 42)
        self.assertEqual(selected, {'step': 21, 'loss': 0.8})
        self.assertEqual((output / 'adapter' / 'adapter_model.safetensors').read_text(encoding='utf-8'), '21')
        with self.assertRaisesRegex(ValueError, 'đã có adapter cuối'):
            sft.promote_best_candidate({'best_global_step': 42, 'best_metric': 1.0},
                                       output, self.directory, identity, 42)

    def kaggle_finalization_fixture(self, *, max_steps=170, trainer_sha=None):
        project = Path(sft.__file__).parent
        run_id = 'kaggle-v2-finalization-fixture'
        arguments = [
            'RESUME', '--runtime', 'kaggle', '--run-id', run_id, '--input-root', '/kaggle/input/v2',
            '--checkpoint-dataset', 'owner/private', '--dataset-zip', sft.KAGGLE_V2_ZIP,
            '--full', '--data-mode', sft.AUTO_CURATED_PILOT, '--confirm-auto-curated-full',
            '--own-checkpoint', '--resume-step', '170', '--finalize-only',
        ]
        args = sft.cli(arguments)
        data = SimpleNamespace(manifest={'pilot_package': {'schema_version': 2, 'manifest_sha256': 'a' * 64}})
        plan = sft.v2_plan(sft.read_plan(project / 'model-config.json', args), data)
        identity = {
            'model_id': sft.MODEL_ID, 'model_revision': sft.MODEL_REVISION,
            'dataset_fingerprint': sft.digest_bytes(sft.json_bytes(data.manifest)), 'training': plan,
            'environment': {
                'provider': 'kaggle',
                'source_sha256': {
                    'train_sft.py': trainer_sha or sft.KAGGLE_PRE_FINALIZE_TRAINER_SHA256,
                    'dataset.py': sft.digest_file(project / 'dataset.py'),
                    'checkpoint.py': sft.digest_file(project / 'checkpoint.py'),
                },
            },
        }
        run = self.directory / run_id
        run.mkdir()
        source = self.directory / 'checkpoint-170'
        source.mkdir()
        for name in checkpoint.REQUIRED_FILES | {'tokenizer.json', 'tokenizer_config.json'}:
            (source / name).write_bytes(b'fixture bytes; no model or optimizer loaded')
        (source / 'adapter_config.json').write_text(json.dumps({
            'base_model_name_or_path': sft.MODEL_ID, 'revision': sft.MODEL_REVISION, 'peft_type': 'LORA',
        }), encoding='utf-8')
        (source / 'trainer_state.json').write_text(json.dumps({
            'global_step': 170, 'max_steps': max_steps, 'best_global_step': 170, 'best_metric': 0.944364,
            'log_history': [{'step': 170, 'epoch': 2.0, 'eval_loss': 0.944364}],
        }), encoding='utf-8')
        sft.publish_best_candidate(source, run, self.directory, identity, 0.944364)
        committed = checkpoint.publish_checkpoint(source, run / 'checkpoints', identity)
        return project, run, arguments, args, data, plan, identity, committed

    def test_kaggle_completed_resume_publishes_adapter_report_without_gpu_or_trainer(self):
        _, run, arguments, _, data, _, identity, committed = self.kaggle_finalization_fixture()
        prior = {file.name: file.read_bytes() for file in committed.iterdir()}
        store = Mock()
        with (
            patch.object(sft, 'runtime_paths', return_value=(self.directory, self.directory, self.destination)),
            patch.object(sft, 'load_training_data', return_value=data),
            patch.object(sft, 'prepare_kaggle_run', return_value=store),
            patch.object(sft, 'runtime', side_effect=AssertionError('GPU must not start')),
            patch.object(sft, 'load_tokenizer', side_effect=AssertionError('tokenizer must not load')),
            patch.object(sft, 'fit', side_effect=AssertionError('Trainer must not start')),
        ):
            self.assertEqual(sft.main(arguments), 0)
        store.publish.assert_called_once_with(run)
        self.assertEqual({file.name: file.read_bytes() for file in committed.iterdir()}, prior)
        manifest = json.loads((run / 'adapter' / 'training-manifest.json').read_bytes())
        self.assertEqual(manifest['identity'], identity)
        report = json.loads(next((run / 'reports').glob('resume-170-*.json')).read_bytes())
        self.assertEqual(report['status'], 'completed')
        self.assertEqual(report['validation_loss'], 0.944364)
        self.assertIsNone(report['training_loss'])
        self.assertEqual(report['resume_proof'], {
            'finalized_without_optimizer_update': True, 'updates': [], 'restored_global_step': 170,
        })

    def test_kaggle_finalize_only_refuses_unfinished_checkpoint(self):
        project, run, _, args, data, plan, _, _ = self.kaggle_finalization_fixture(max_steps=171)
        store = Mock()
        with self.assertRaisesRegex(ValueError, 'bước cuối'):
            sft.finalize_completed_kaggle(args, project, self.directory, run, data, plan, store)
        self.assertFalse((run / 'adapter').exists())
        store.publish.assert_not_called()

    def test_kaggle_finalize_only_refuses_unknown_source_hash(self):
        project, run, _, args, data, plan, _, _ = self.kaggle_finalization_fixture(trainer_sha='9' * 64)
        store = Mock()
        with self.assertRaisesRegex(ValueError, 'mã nguồn'):
            sft.finalize_completed_kaggle(args, project, self.directory, run, data, plan, store)
        self.assertFalse((run / 'adapter').exists())
        store.publish.assert_not_called()

    def test_evaluation_resumes_atomic_partial_rows(self):
        cases = {f'case-{i}': {'messages': [{'role': 'user', 'content': f'example {i}'}]} for i in range(3)}
        options = {'device': 'cuda:0', 'max_new_tokens': 384}
        def row(key):
            return {'case_id': key, 'variant': 'v2', 'generation_config': evaluation_config(384),
                    'benchmark_input_sha256': benchmark_input_sha256(cases)}

        def interrupted(*args, on_row, **kwargs):
            on_row(row('case-0'))
            raise RuntimeError('runtime disconnected')

        path = 'independent-v2.jsonl'
        with patch('evaluate.generate_runs', side_effect=interrupted), self.assertRaisesRegex(RuntimeError, 'runtime disconnected'):
            sft.evaluation_pass(self.directory, cases, 'v2', path, options, model=object())
        rows, remaining = sft.evaluation_pass(self.directory, cases, 'v2', path, options)
        self.assertEqual(rows, [row('case-0')])
        self.assertEqual(remaining, ['case-1', 'case-2'])
        def finish(*args, case_ids, on_row, **kwargs):
            self.assertEqual(case_ids, ['case-1', 'case-2'])
            for key in case_ids:
                on_row(row(key))

        with patch('evaluate.generate_runs', side_effect=finish):
            rows, remaining = sft.evaluation_pass(self.directory, cases, 'v2', path, options, model=object())
        self.assertEqual(rows, [row(key) for key in cases])
        self.assertEqual(remaining, [])
        with self.assertRaisesRegex(ValueError, 'cấu hình không khớp'):
            sft.evaluation_pass(self.directory, cases, 'v2', path, {**options, 'max_new_tokens': 512})


if __name__ == '__main__':
    unittest.main()
