import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from subprocess import CalledProcessError

from build_specialized_notebook import (
    DATASET,
    INPUT_MODULE,
    ROOT_MODULE,
    STATIC_FILES,
    collect_runtime,
    dataset_pins,
    notebook_bytes,
)

MANIFEST_SHA = 'b' * 64


def load_bootstrap(sha, files, manifest_sha=MANIFEST_SHA):
    document = json.loads(notebook_bytes(sha, manifest_sha, files))
    env = {}
    for cell in document['cells']:
        if cell['cell_type'] != 'code':
            continue
        code = compile(''.join(cell['source']), cell['id'], 'exec')
        if cell['id'] != 'launch':
            # These are trusted source strings from the notebook builder under test.
            exec(code, env)  # noqa: S102
    return env


class SpecializedNotebookTests(unittest.TestCase):
    def test_embed_only_transitive_local_imports_and_identical_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            files = {
                ROOT_MODULE + '.py': b'from local import hello\n',
                INPUT_MODULE + '.py': b'pass\n',
                'local.py': b'import json\nfrom helper import result\ndef hello():\n    return result\n',
                'helper.py': b'import local\nresult = 1\n',
                'unused.py': b'entry = False\n',
                STATIC_FILES[0]: b'{"input": "ignored in this test"}\n',
                STATIC_FILES[1]: b'{}\n',
            }
            for name, blob in files.items():
                (project / name).write_bytes(blob)
            embedded = collect_runtime(project)
            self.assertEqual(embedded, {name: blob for name, blob in files.items() if name != 'unused.py'})
            first = notebook_bytes('a' * 64, MANIFEST_SHA, embedded)
            self.assertEqual(first, notebook_bytes('a' * 64, MANIFEST_SHA, dict(reversed(list(embedded.items())))))
            environment = load_bootstrap('a' * 64, embedded)
            output = project / 'staged'
            output.mkdir()
            environment['stage_runtime'](output)
            for name, blob in embedded.items():
                self.assertEqual((output / name).read_bytes(), blob)
            with self.assertRaisesRegex(ValueError, 'SHA-256 mã nhúng'):
                environment['EMBEDDED_RUNTIME_SHA256'] = 'f' * 64
                environment['stage_runtime'](output)

    def test_gpu_launch_requires_status_confirmation_and_matching_store(self):
        environment = load_bootstrap('a' * 64, {'file.py': b'pass\n'})
        prepare = environment['prepare_flags']
        archive = Path(DATASET)
        preflight = prepare(archive, 'DATA_NOT_READY')
        self.assertEqual(preflight[-1], '--preflight-only')
        self.assertEqual(preflight[preflight.index('--experiment-input') + 1], DATASET)
        self.assertEqual(preflight[preflight.index('--expected-manifest-sha256') + 1], MANIFEST_SHA)
        environment['MODE'] = 'NEW_RUN'
        with self.assertRaisesRegex(ValueError, 'CONFIRM_EXPERIMENT'):
            prepare(archive, 'READY_FOR_EXPERIMENT')
        environment['CONFIRM_EXPERIMENT'] = True
        with self.assertRaisesRegex(ValueError, 'READY_FOR_EXPERIMENT'):
            prepare(archive, 'DATA_NOT_READY')
        environment['CHECKPOINT_DATASET'] = 'learner/ai-study-assistant-checkpoint'
        with self.assertRaisesRegex(ValueError, 'Private Dataset'):
            prepare(archive, 'READY_FOR_EXPERIMENT')
        environment['CHECKPOINT_DATASET'] = 'learner/ai-study-tutor-specialized-pilot-01'
        flags = prepare(archive, 'READY_FOR_EXPERIMENT')
        self.assertIn('--confirm-experiment', flags)
        self.assertEqual(flags[flags.index('--mode') + 1], 'NEW_RUN')
        environment['MODE'] = 'RESUME'
        resumed = prepare(archive, 'READY_FOR_EXPERIMENT')
        self.assertEqual(resumed[resumed.index('--mode') + 1], 'RESUME')
        self.assertEqual(resumed[resumed.index('--run-id') + 1], flags[flags.index('--run-id') + 1])

    def test_staged_probe_uses_zip_or_pinned_extracted_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / 'runtime'
            project.mkdir()
            root = Path(temporary) / 'input'
            attachment = root / 'attached'
            attachment.mkdir(parents=True)
            bundle = attachment / DATASET
            payload = {f'{name}.jsonl': b'{"id":"row"}\n'
                       for name in ('train', 'validation', 'validation_cases', 'holdout')}
            manifest = json.dumps({
                'dataset': 'qwen-tutor-specialized-v1', 'status': 'READY_FOR_EXPERIMENT',
                'sha256': {name: hashlib.sha256(blob).hexdigest() for name, blob in payload.items()},
            }).encode()
            with zipfile.ZipFile(bundle, 'x') as archive:
                archive.writestr('manifest.json', manifest)
                for name, blob in payload.items():
                    archive.writestr(name, blob)
            zip_sha, manifest_sha = dataset_pins(bundle)
            self.assertEqual(zip_sha, hashlib.sha256(bundle.read_bytes()).hexdigest())
            self.assertEqual(manifest_sha, hashlib.sha256(manifest).hexdigest())

            files = collect_runtime(Path(__file__).resolve().parent)
            environment = load_bootstrap(zip_sha, files, manifest_sha)
            environment['stage_runtime'](project)
            inspect = environment['inspect_input']
            path, status, proof = inspect(project, root, '')
            self.assertEqual((path, status, proof['input_kind']), (bundle, 'READY_FOR_EXPERIMENT', 'zip'))
            self.assertEqual(proof['zip_sha256'], zip_sha)
            self.assertEqual(proof['manifest_sha256'], manifest_sha)

            extracted = root / 'extracted'
            extracted.mkdir()
            (extracted / 'manifest.json').write_bytes(manifest)
            for name, blob in payload.items():
                actual_name = name.removesuffix('l') if name in {'train.jsonl', 'validation.jsonl'} else name
                (extracted / actual_name).write_bytes(blob)
            with self.assertRaises(CalledProcessError):
                inspect(project, root, '')
            path, status, directory_proof = inspect(project, root, str(extracted))
            self.assertEqual((path, status, directory_proof['input_kind']),
                             (extracted, 'READY_FOR_EXPERIMENT', 'directory'))
            self.assertIsNone(directory_proof['zip_sha256'])
            self.assertEqual(directory_proof['manifest_sha256'], manifest_sha)
            self.assertEqual(directory_proof['dataset_fingerprint'], proof['dataset_fingerprint'])
