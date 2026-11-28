import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import kaggle_storage as storage


class FakeDataset:
    def __init__(self):
        self.versions = {1: {storage.MARKER: storage.MARKER_TEXT + b'\n'}}
        self.reads = []
        self.pending = 0

    def head(self):
        if self.pending:
            self.pending -= 1
            return max(self.versions) - 1
        return max(self.versions)

    def files(self, version):
        return {key: len(data) for key, data in self.versions[version].items()}

    def download(self, version, name, folder, limit):
        self.reads.append((version, name))
        data = self.versions[version][name]
        if len(data) > limit:
            raise ValueError('fake download exceeds limit')
        path = folder / name
        path.write_bytes(data)
        return path

    def upload(self, folder, _run_id):
        self.versions[max(self.versions) + 1] = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.pending = 1


class KaggleStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.scratch = Path(temporary.name)
        self.run = self.scratch / 'kaggle-v2-test'
        self.remote = FakeDataset()
        self.store = storage.KaggleRunStore(self.remote, self.scratch)
        sleeping = patch.object(storage.time, 'sleep')
        sleeping.start()
        self.addCleanup(sleeping.stop)
        messages = redirect_stdout(io.StringIO())
        messages.__enter__()
        self.addCleanup(messages.__exit__, None, None, None)

    def checkpoint(self, run):
        step = run / 'checkpoints' / 'checkpoint-25'
        step.mkdir(parents=True)
        (step / 'optimizer.pt').write_bytes(b'fixture optimizer state')
        best = run / 'validation-adapters' / 'checkpoint-25'
        best.mkdir(parents=True)
        (best / 'adapter.safetensors').write_bytes(b'fixture best adapter')

    def publish(self):
        self.store.prepare(self.run, mode='NEW_RUN')
        self.checkpoint(self.run)
        self.store.publish(self.run)

    def test_publish_and_resume_survive_new_working_directory(self):
        self.publish()
        self.assertEqual(set(self.remote.versions), {1, 2, 3})
        self.assertEqual(self.store.version, 3)
        new_parent = self.scratch / 'cold-start'
        new_parent.mkdir()
        restored = new_parent / self.run.name
        storage.KaggleRunStore(self.remote, self.scratch).prepare(restored, mode='RESUME')
        self.assertEqual(storage.inventory(restored), storage.inventory(self.run))
        self.assertIn((3, storage.BUNDLE), self.remote.reads)

    def test_reuses_matching_local_data_without_downloading_bundle(self):
        self.publish()
        self.remote.reads.clear()
        storage.KaggleRunStore(self.remote, self.scratch).prepare(self.run, mode='EVALUATE_ONLY')
        self.assertEqual(self.remote.reads, [(3, storage.INDEX)])

    def test_different_run_cannot_reuse_owned_checkpoint_dataset(self):
        self.publish()
        other_run = self.scratch / 'kaggle-v2-other'
        with self.assertRaisesRegex(ValueError, 'thuộc lượt khác'):
            storage.KaggleRunStore(self.remote, self.scratch).prepare(other_run, mode='NEW_RUN')
        self.assertEqual(max(self.remote.versions), 3)

    def test_corruption_cannot_publish_a_partial_restore(self):
        self.publish()
        original = self.remote.versions[3][storage.BUNDLE]
        self.remote.versions[3][storage.BUNDLE] = bytes([original[0] ^ 1]) + original[1:]
        parent = self.scratch / 'cold-start'
        parent.mkdir()
        with self.assertRaisesRegex(ValueError, 'Checksum bundle'):
            storage.KaggleRunStore(self.remote, self.scratch).prepare(parent / self.run.name, mode='RESUME')
        self.assertEqual(list(parent.iterdir()), [])

    def test_reserved_empty_run_can_restart_and_cannot_resume(self):
        self.store.prepare(self.run, mode='NEW_RUN')
        with self.assertRaisesRegex(ValueError, 'Chưa có bước'):
            storage.KaggleRunStore(self.remote, self.scratch).prepare(self.run, mode='RESUME')
        storage.KaggleRunStore(self.remote, self.scratch).prepare(self.run, mode='NEW_RUN')
        self.assertEqual(max(self.remote.versions), 2)

    def test_manual_continuation_reserves_fresh_store_and_restores_provenance(self):
        run = self.scratch / 'kaggle-v21-continued-test'
        self.store.prepare(run, mode='NEW_RUN', require_fresh=True)
        self.assertEqual(self.store.version, 2)
        self.assertEqual(json.loads(self.remote.versions[2][storage.INDEX])['run_id'], run.name)
        with self.assertRaisesRegex(ValueError, 'version 1'):
            self.store.prepare(run, mode='NEW_RUN', require_fresh=True)
        self.assertEqual(max(self.remote.versions), 2)

        self.checkpoint(run)
        provenance = run / 'reports' / 'continuation-source.json'
        provenance.parent.mkdir()
        provenance.write_bytes(b'{"step":400}\n')
        self.store.publish(run)
        restored = self.scratch / 'restored' / run.name
        restored.parent.mkdir()
        storage.KaggleRunStore(self.remote, self.scratch).prepare(restored, mode='RESUME')
        self.assertEqual((restored / 'reports' / provenance.name).read_bytes(), provenance.read_bytes())

    def test_manual_reservation_failure_exposes_http_and_does_not_allow_training(self):
        remote = storage.KaggleDataset('owner/private', 'owner', 'private', SimpleNamespace())
        run = self.scratch / 'kaggle-v21-continued-denied'
        failure = OSError('https://example.invalid?signature=private-value')
        failure.response = SimpleNamespace(status_code=403)
        create_version = Mock(side_effect=failure)
        remote.api.dataset_create_version = create_version
        with (
            patch.object(remote, 'head', return_value=1),
            patch.object(remote, 'files', side_effect=self.remote.files),
            patch.object(remote, 'download', side_effect=self.remote.download),
            self.assertRaisesRegex(RuntimeError, 'tạo version kho checkpoint.*HTTP 403') as raised,
        ):
            storage.KaggleRunStore(remote, self.scratch).prepare(run, mode='NEW_RUN', require_fresh=True)
        self.assertNotIn('private-value', str(raised.exception))
        self.assertFalse(run.exists())
        create_version.assert_called_once()

    def test_never_replaces_divergent_local_files(self):
        self.publish()
        optimizer = self.run / 'checkpoints' / 'checkpoint-25' / 'optimizer.pt'
        optimizer.write_bytes(b'new local bytes')
        with self.assertRaisesRegex(ValueError, 'cục bộ khác'):
            storage.KaggleRunStore(self.remote, self.scratch).prepare(self.run, mode='RESUME')
        self.assertEqual(optimizer.read_bytes(), b'new local bytes')

    def test_rejects_path_traversal_in_inventory(self):
        self.publish()
        data = json.loads(self.remote.versions[3][storage.INDEX])
        data['files']['checkpoints/../outside.pt'] = next(iter(data['files'].values()))
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            storage.read_index(storage.json_bytes(data), self.run.name)

    def test_stops_writing_after_external_version_change(self):
        self.publish()
        self.remote.versions[4] = self.remote.versions[3].copy()
        with self.assertRaisesRegex(ValueError, 'vừa đổi version'):
            self.store.publish(self.run)
        self.assertEqual(max(self.remote.versions), 4)

    def test_sanitizes_network_exceptions(self):
        def fail():
            raise OSError('https://example.invalid?signature=do-not-print')

        with self.assertRaises(RuntimeError) as error:
            storage.remote_call(fail)
        self.assertNotIn('signature', str(error.exception))

    def test_sdk_payload_error_preserves_reason_without_inventing_http_code(self):
        api = SimpleNamespace(dataset_create_version=Mock(return_value=SimpleNamespace(
            status='error', error='quota exceeded, signed URL signature=private-value',
        )))
        remote = storage.KaggleDataset('owner/private', 'owner', 'private', api)
        with self.assertRaisesRegex(RuntimeError, 'giới hạn API.*không cung cấp mã HTTP') as raised:
            remote.upload(self.scratch, self.run.name)
        self.assertNotIn('private-value', str(raised.exception))

    def test_manual_store_requires_secret_owner_and_canonicalizes_owner_case(self):
        auth = Mock(return_value=SimpleNamespace(active=True, username='owner'))
        kaggle_client = Mock(return_value=nullcontext(SimpleNamespace(
            security=SimpleNamespace(oauth_client=SimpleNamespace(introspect_token=auth)),
        )))
        api = Mock(CONFIG_NAME_USER='username', CONFIG_NAME_TOKEN='token')
        kaggle_api = Mock(return_value=api)
        with patch.dict(sys.modules, {
            'kaggle.api.kaggle_api_extended': SimpleNamespace(KaggleApi=kaggle_api),
            'kaggle_secrets': SimpleNamespace(UserSecretsClient=lambda: SimpleNamespace(get_secret=lambda _: 'fixture')),
            'kagglesdk': SimpleNamespace(KaggleClient=kaggle_client),
            'kagglesdk.security.types.oauth_service': SimpleNamespace(IntrospectTokenRequest=SimpleNamespace),
        }):
            with self.assertRaisesRegex(ValueError, 'chủ sở hữu'):
                storage.KaggleRunStore.from_secret('someone/private', self.scratch)
            kaggle_api.assert_not_called()
            store = storage.KaggleRunStore.from_secret('Owner/private', self.scratch)
            self.assertEqual(store.remote.reference, 'owner/private')
            self.assertFalse(store.auto_create)
            failure = OSError('signed URL token=hidden')
            failure.response = SimpleNamespace(status_code=401)
            auth.side_effect = failure
            with self.assertRaisesRegex(RuntimeError, 'xác thực Secret.*HTTP 401') as raised:
                storage.KaggleRunStore.from_secret('owner/private', self.scratch)
            self.assertNotIn('token=hidden', str(raised.exception))

    def test_transport_uses_immutable_file_version_and_unwraps_download(self):
        def download(reference, name, *, path, force, quiet, unzip):
            self.assertEqual((reference, name, force, quiet, unzip), ('owner/private/7', storage.BUNDLE, True, True, False))
            with zipfile.ZipFile(Path(path) / (name + '.zip'), 'x') as archive:
                archive.writestr(name, b'verified binary state')

        api = SimpleNamespace(dataset_download_file=download)
        remote = storage.KaggleDataset('owner/private', 'owner', 'private', api)
        target = remote.download(7, storage.BUNDLE, self.scratch, 256)
        self.assertEqual(target.read_bytes(), b'verified binary state')
        self.assertFalse((self.scratch / (storage.BUNDLE + '.zip')).exists())

    def test_version_upload_keeps_prior_versions_and_binary_files(self):
        create_version = Mock(return_value=SimpleNamespace(error=''))
        remote = storage.KaggleDataset('owner/private', 'owner', 'private',
                                       SimpleNamespace(dataset_create_version=create_version))
        remote.upload(self.scratch, self.run.name)
        self.assertEqual(json.loads((self.scratch / 'dataset-metadata.json').read_bytes()), {'id': 'owner/private'})
        self.assertFalse(create_version.call_args.kwargs['delete_old_versions'])
        self.assertFalse(create_version.call_args.kwargs['convert_to_csv'])

    def test_autocreate_is_private_and_uses_reserved_marker(self):
        create_new = Mock(return_value=SimpleNamespace(error=''))
        remote = storage.KaggleDataset('owner/qwen-v21-fixture', 'owner', 'qwen-v21-fixture',
                                       SimpleNamespace(dataset_create_new=create_new))
        remote.create_private(self.scratch)
        self.assertFalse(create_new.call_args.kwargs['public'])
        self.assertEqual((self.scratch / storage.MARKER).read_bytes().rstrip(), storage.MARKER_TEXT)
        self.assertEqual(json.loads((self.scratch / 'dataset-metadata.json').read_bytes())['licenses'],
                         [{'name': 'other'}])

    def test_new_v21_run_provisions_and_resume_never_creates(self):
        remote = Mock(reference='owner/qwen-v21-fixture')
        remote.head.side_effect = [storage.KaggleMissing('missing'), 1]
        remote.files.return_value = {storage.MARKER: 46}
        store = storage.KaggleRunStore(remote, self.scratch, auto_create=True)
        self.assertEqual(store.prepare_version('NEW_RUN'), 1)
        remote.create_private.assert_called_once()
        remote.head.side_effect = storage.KaggleMissing('missing')
        with self.assertRaises(storage.KaggleMissing):
            store.prepare_version('RESUME')
        remote.create_private.assert_called_once()


if __name__ == '__main__':
    unittest.main()
