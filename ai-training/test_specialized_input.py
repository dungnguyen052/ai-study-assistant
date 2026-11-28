import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from specialized_input import DATA_FILES, MANIFEST, discover_input, read_input
from train_sft import digest_bytes, json_bytes
from training_repair_data import emit


class SpecializedInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.records = [{'id': 'first', 'text': 'Tiếng Việt'}, {'id': 'second'}]
        self.payload = {name: emit(self.records) for name in DATA_FILES}
        self.payload['ATTRIBUTION.txt'] = b'Provenance\n'
        self.manifest = json_bytes({'sha256': {name: digest_bytes(blob) for name, blob in self.payload.items()}}) + b'\n'
        self.archive = self.root / 'zip' / 'qwen_tutor_specialized.zip'
        self.archive.parent.mkdir()
        with zipfile.ZipFile(self.archive, 'x') as packed:
            for name, blob in {MANIFEST: self.manifest, **self.payload}.items():
                packed.writestr(name, blob)
        self.pins = {'expected_manifest_sha256': digest_bytes(self.manifest),
                     'expected_zip_sha256': digest_bytes(self.archive.read_bytes())}

    def unpack(self, *, aliases=False):
        directory = self.root / 'mounted'
        directory.mkdir()
        (directory / MANIFEST).write_bytes(self.manifest)
        for name, blob in self.payload.items():
            if aliases and name in {'train.jsonl', 'validation.jsonl'}:
                name = name.removesuffix('l')
                blob = json.dumps(self.records, ensure_ascii=False, indent=2).encode() if name == 'train.json' else blob
            (directory / name).write_bytes(blob)
        return directory

    def test_both_formats_verify_same_payload_and_have_distinct_proof(self):
        directory = self.unpack(aliases=True)
        archived_manifest, archived, zip_proof = read_input(self.archive, **self.pins)
        manifest, extracted, directory_proof = read_input(directory, **self.pins)
        self.assertEqual((manifest, extracted), (archived_manifest, archived))
        self.assertEqual(archived, self.payload)
        self.assertEqual(zip_proof['zip_sha256'], self.pins['expected_zip_sha256'])
        self.assertIsNone(directory_proof['zip_sha256'])
        self.assertEqual(directory_proof['dataset_fingerprint'], zip_proof['dataset_fingerprint'])
        self.assertEqual(directory_proof['verified_components'], len(self.payload))

    def test_changed_component_or_manifest_cannot_attest(self):
        directory = self.unpack(aliases=True)
        (directory / 'train.json').write_text(json.dumps(self.records[::-1]), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'SHA-256 thành phần'):
            read_input(directory, **self.pins)
        (directory / MANIFEST).write_bytes(self.manifest + b' ')
        with self.assertRaisesRegex(ValueError, 'manifest dataset khác'):
            read_input(directory, **self.pins)
        with self.assertRaisesRegex(ValueError, 'SHA-256 ZIP'):
            read_input(self.archive, **{**self.pins, 'expected_zip_sha256': 'c' * 64})

    def test_missing_or_ambiguous_component_rejected(self):
        directory = self.unpack(aliases=True)
        (directory / 'train.jsonl').write_bytes(self.payload['train.jsonl'])
        with self.assertRaisesRegex(ValueError, 'đồng thời hai tên'):
            read_input(directory, **self.pins)
        (directory / 'train.json').unlink()
        (directory / 'holdout.jsonl').unlink()
        with self.assertRaisesRegex(ValueError, 'holdout.jsonl'):
            read_input(directory, **self.pins)

    def test_discovery_honors_pinned_manifest_and_explicit_path(self):
        directory = self.unpack()
        options = {'archive_name': self.archive.name,
                   'expected_manifest_sha256': self.pins['expected_manifest_sha256']}
        with self.assertRaisesRegex(ValueError, 'Gắn đúng một'):
            discover_input(self.root, '', **options)
        self.assertEqual(discover_input(self.root, str(directory), **options), directory)
        (directory / MANIFEST).write_bytes(self.manifest + b' ')
        self.assertEqual(discover_input(self.root, '', **options), self.archive)
