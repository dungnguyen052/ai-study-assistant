import errno
import hashlib
import json
import stat
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import checkpoint


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory(prefix='study-checkpoint-test-')
        self.addCleanup(self.fixture.cleanup)
        self.root = Path(self.fixture.name)
        self.local = self.root / 'local'
        self.drive = self.root / 'drive'
        self.restore = self.root / 'restore'
        self.identity = {
            'model_id': 'example/study-lora-fixture',
            'model_revision': 'a' * 40,
            'dataset_fingerprint': 'b' * 64,
            'training': {'max_steps': 10, 'fp16': True, 'rank': 8, 'seed': 42},
            'environment': {'torch': 'test', 'trainer': 'test', 'device': ['gpu', 0]},
        }

    def create(self, step):
        directory = self.local / f'checkpoint-{step}'
        directory.mkdir(parents=True)
        for name in checkpoint.REQUIRED_FILES:
            (directory / name).write_bytes(f'fixture:{step}:{name}'.encode())
        (directory / 'adapter_config.json').write_text('{"peft_type":"LORA"}', encoding='utf-8')
        (directory / 'trainer_state.json').write_text(json.dumps({'global_step': step}), encoding='utf-8')
        (directory / 'training_args.bin').write_bytes(b'optional-trainer-state')
        return directory

    def publish(self, step, identity=None):
        return checkpoint.publish_checkpoint(self.create(step), self.drive, identity or self.identity)

    def write_manifest(self, directory, data):
        payload = json.dumps(data).encode()
        (directory / checkpoint.MANIFEST).write_bytes(payload)
        (directory / checkpoint.COMPLETE).write_bytes(hashlib.sha256(payload).hexdigest().encode() + b'\n')

    def test_verified_roundtrip_contains_all_hf_state_and_no_drive_sidecars(self):
        local = self.create(12)
        committed = checkpoint.publish_checkpoint(local, self.drive, self.identity)
        manifest = checkpoint.verify_checkpoint(committed, self.identity)
        self.assertEqual(committed.name, 'checkpoint-12')
        self.assertEqual(manifest['step'], 12)
        self.assertEqual(manifest['identity'], self.identity)
        self.assertTrue(checkpoint.REQUIRED_FILES <= set(manifest['files']))
        for name, item in manifest['files'].items():
            payload = (local / name).read_bytes()
            self.assertEqual(item, {'size': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()})
        restored = checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        self.assertEqual(restored.name, 'checkpoint-12')
        self.assertEqual({path.name for path in restored.iterdir()}, set(manifest['files']))
        self.assertEqual({path.name: path.read_bytes() for path in restored.iterdir()},
                         {path.name: path.read_bytes() for path in local.iterdir()})
        self.assertEqual(checkpoint.publish_checkpoint(local, self.drive, self.identity), committed)
        self.assertEqual(checkpoint.restore_checkpoint(self.drive, self.restore, self.identity), restored)

    def test_unfinished_local_snapshot_cannot_be_published(self):
        local = self.create(1)
        scaler = local / 'scaler.pt'
        scaler.unlink()
        self.assertRaisesRegex(checkpoint.CheckpointError, 'thiếu', checkpoint.publish_checkpoint, local, self.drive, self.identity)
        scaler.write_bytes(b'')
        self.assertRaisesRegex(checkpoint.CheckpointError, 'trống', checkpoint.publish_checkpoint, local, self.drive, self.identity)
        scaler.write_bytes(b'test-fp16-scaler')
        (local / 'trainer_state.json').write_bytes(b'{"global_step":0}')
        self.assertRaisesRegex(checkpoint.CheckpointError, 'global_step', checkpoint.publish_checkpoint, local, self.drive, self.identity)
        self.assertFalse(self.drive.exists())

    def test_incompatible_identity_rejects_explicit_and_automatic_restore(self):
        committed = self.publish(1)
        variants = [
            {**self.identity, 'model_revision': 'c' * 40},
            {**self.identity, 'dataset_fingerprint': 'c' * 64},
            {**self.identity, 'training': {**self.identity['training'], 'fp16': 1}},
            {**self.identity, 'environment': {**self.identity['environment'], 'trainer': 'changed'}},
        ]
        for changed in variants:
            with self.subTest(keys=list(changed)):
                with self.assertRaisesRegex(checkpoint.CheckpointError, 'không tương thích'):
                    checkpoint.verify_checkpoint(committed, changed)
                with self.assertRaises(checkpoint.CheckpointError):
                    checkpoint.restore_checkpoint(self.drive, self.restore, changed, step=1)
        self.assertFalse(self.restore.exists())

    def test_same_size_corruption_does_not_silently_fall_back(self):
        self.publish(1)
        newest = self.publish(2)
        optimizer = newest / 'optimizer.pt'
        old = optimizer.read_bytes()
        optimizer.write_bytes(b'x' * len(old))
        with self.assertRaisesRegex(checkpoint.CheckpointError, 'SHA256'):
            checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        self.assertFalse(self.restore.exists())
        recovered = checkpoint.restore_checkpoint(self.drive, self.restore, self.identity, step=1)
        self.assertEqual(recovered.name, 'checkpoint-1')
        with self.assertRaises(checkpoint.CheckpointError):
            checkpoint.restore_checkpoint(self.drive, self.restore, self.identity, step=0)

    def test_interrupted_stage_and_uncommitted_final_are_ignored(self):
        self.publish(1)
        stage = self.drive / '.staging-interrupted'
        stage.mkdir()
        (stage / checkpoint.COMPLETE).write_bytes(b'partial')
        (self.drive / 'checkpoint-99').mkdir()
        chosen = checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        self.assertEqual(chosen.name, 'checkpoint-1')
        with self.assertRaisesRegex(checkpoint.CheckpointError, 'hoàn tất'):
            checkpoint.restore_checkpoint(self.drive, self.restore, self.identity, step=99)
        self.assertTrue(stage.exists())

    def test_interruption_during_copy_never_replaces_last_valid_checkpoint(self):
        older = self.publish(1)
        newer = self.create(2)

        def fail_copy(_source, destination, _names):
            (destination / 'optimizer.pt').write_bytes(b'partial')
            raise OSError(errno.ENOSPC, 'raw-location-fixture')

        with patch.object(checkpoint, '_copy_files', side_effect=fail_copy), self.assertRaises(checkpoint.CheckpointError) as error:
            checkpoint.publish_checkpoint(newer, self.drive, self.identity)
        self.assertNotIn('raw-location-fixture', str(error.exception))
        self.assertEqual(list(self.drive.iterdir()), [older])
        self.assertEqual(checkpoint.verify_checkpoint(older, self.identity)['step'], 1)

    def test_interruption_after_rename_can_finalize_only_the_identical_snapshot(self):
        old = self.publish(1)
        local = self.create(2)
        original_write = checkpoint._write

        def fail_at_commit(path, payload):
            if path.name == checkpoint.COMPLETE:
                path.write_bytes(payload[:10])
                raise OSError(errno.EIO, 'publication-interrupted-fixture')
            original_write(path, payload)

        with patch.object(checkpoint, '_write', side_effect=fail_at_commit), self.assertRaises(checkpoint.CheckpointError):
            checkpoint.publish_checkpoint(local, self.drive, self.identity)
        partial = self.drive / 'checkpoint-2'
        self.assertTrue((partial / checkpoint.MANIFEST).exists())
        self.assertFalse((partial / checkpoint.COMPLETE).exists())
        self.assertEqual(checkpoint.verify_checkpoint(old, self.identity)['step'], 1)
        optimizer = local / 'optimizer.pt'
        original = optimizer.read_bytes()
        optimizer.write_bytes(b'changed snapshot')
        with self.assertRaisesRegex(checkpoint.CheckpointError, 'nội dung khác'):
            checkpoint.publish_checkpoint(local, self.drive, self.identity)
        optimizer.write_bytes(original)
        self.assertEqual(checkpoint.publish_checkpoint(local, self.drive, self.identity), partial)
        self.assertEqual(checkpoint.verify_checkpoint(partial, self.identity)['step'], 2)

    def test_retention_keeps_two_matching_copies_and_leaves_unrelated_or_corrupt(self):
        first = self.publish(1)
        unrelated = self.publish(2, {**self.identity, 'dataset_fingerprint': 'c' * 64})
        backup = self.publish(3)
        corrupt = self.drive / 'checkpoint-4'
        corrupt.mkdir()
        (corrupt / checkpoint.COMPLETE).write_bytes(b'bad marker')
        separate = self.drive / 'unrelated-folder'
        separate.mkdir()
        latest = self.publish(5)
        self.assertFalse(first.exists())
        for path in (unrelated, backup, corrupt, separate, latest):
            self.assertTrue(path.is_dir())
        self.assertEqual(checkpoint.verify_checkpoint(backup, self.identity)['step'], 3)
        self.assertEqual(checkpoint.verify_checkpoint(latest, self.identity)['step'], 5)
        with self.assertRaises(checkpoint.CheckpointError):
            checkpoint.publish_checkpoint(self.create(6), self.drive, self.identity, keep=1)

    def test_retention_waits_for_committed_readback(self):
        first = self.publish(1)
        backup = self.publish(2)
        local = self.create(3)
        original_write = checkpoint._write

        def corrupt_marker(path, payload):
            original_write(path, b'invalid-commit-fixture' if path.name == checkpoint.COMPLETE else payload)

        with (
            patch.object(checkpoint, '_write', side_effect=corrupt_marker),
            self.assertRaisesRegex(checkpoint.CheckpointError, 'Dấu hoàn tất'),
        ):
            checkpoint.publish_checkpoint(local, self.drive, self.identity)
        self.assertEqual(checkpoint.verify_checkpoint(first, self.identity)['step'], 1)
        self.assertEqual(checkpoint.verify_checkpoint(backup, self.identity)['step'], 2)

    def test_free_space_checks_before_publication_or_restore(self):
        old = self.publish(1)
        local = self.create(2)
        with patch.object(checkpoint.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)):
            with self.assertRaisesRegex(checkpoint.CheckpointError, 'Không đủ dung lượng'):
                checkpoint.publish_checkpoint(local, self.drive, self.identity, min_free_bytes=4096)
            with self.assertRaisesRegex(checkpoint.CheckpointError, 'Không đủ dung lượng'):
                checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        self.assertEqual(list(self.drive.iterdir()), [old])
        self.assertEqual(list(self.restore.iterdir()), [])

    def test_unsafe_manifest_names_and_platform_reparse_points_are_rejected(self):
        committed = self.publish(1)
        manifest = checkpoint.verify_checkpoint(committed, self.identity)
        variant = deepcopy(manifest)
        variant['files']['../escape.pt'] = manifest['files']['optimizer.pt']
        self.write_manifest(committed, variant)
        with self.assertRaisesRegex(checkpoint.CheckpointError, 'manifest'):
            checkpoint.restore_checkpoint(self.drive, self.restore, self.identity, step=1)
        self.write_manifest(committed, manifest)

        original_lstat = Path.lstat
        target = committed / 'optimizer.pt'

        def symlink_metadata(path):
            if path == target:
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            return original_lstat(path)

        with patch.object(Path, 'lstat', symlink_metadata), self.assertRaisesRegex(checkpoint.CheckpointError, 'liên kết'):
            checkpoint.verify_checkpoint(committed, self.identity)
        self.assertFalse(self.restore.exists())

    def test_partial_local_restore_does_not_overwrite_existing_checkpoint(self):
        self.publish(1)
        with (
            patch.object(checkpoint, '_copy_files', side_effect=OSError(errno.EIO, 'copy-fixture')),
            self.assertRaises(checkpoint.CheckpointError),
        ):
            checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        self.assertEqual(list(self.restore.iterdir()), [])
        restored = checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        (restored / 'optimizer.pt').write_bytes(b'corrupt local fixture')
        with self.assertRaises(checkpoint.CheckpointError):
            checkpoint.restore_checkpoint(self.drive, self.restore, self.identity)
        self.assertEqual((restored / 'optimizer.pt').read_bytes(), b'corrupt local fixture')


if __name__ == '__main__':
    unittest.main()
