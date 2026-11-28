import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import build_vi_kaggle_notebook as builder
import kaggle_storage as storage
import train_sft as sft
import vi_runtime_eval as runtime_eval
import vi_tutor_audit as audit
import vi_tutor_synth as synth

ROOT = Path(__file__).resolve().parent


def vi_flags(mode='NEW_RUN', run_id='kaggle-vi-full-1', *extra):
    return [mode, '--runtime', 'kaggle', '--run-id', run_id, '--input-root', '/kaggle/input/vi-data',
            '--checkpoint-dataset', 'auto', '--data-mode', 'HUMAN_APPROVED', '--dataset-folder', 'split-vi-v1',
            '--reviewed', '--max-length', '1024', '--epochs', '2', *extra]


def validate(flags):
    args = sft.cli(flags)
    sft.validate_data_options(args)
    sft.validate_runtime_options(args)
    return args


class KaggleHumanApprovedTest(unittest.TestCase):
    def test_notebook_modes_pass_train_sft_validation(self):
        validate(vi_flags('NEW_RUN', 'kaggle-vi-check-1', '--full', '--preflight', '--tokenizer-preflight'))
        validate(vi_flags('NEW_RUN', 'kaggle-vi-smoke-1'))
        validate(vi_flags('NEW_RUN', 'kaggle-vi-full-1', '--full'))
        validate(vi_flags('RESUME', 'kaggle-vi-full-1', '--full', '--own-checkpoint', '--resume-step', '25'))

    def test_rejects_wrong_prefix_zip_and_comparison_adapters(self):
        for flags in (vi_flags('NEW_RUN', 'kaggle-v21-x', '--full'),
                      vi_flags('NEW_RUN', 'kaggle-vi-', '--full'),
                      vi_flags('NEW_RUN', 'kaggle-vi-x', '--full', '--dataset-zip', sft.KAGGLE_V21_ZIP),
                      vi_flags('NEW_RUN', 'kaggle-vi-x', '--full', '--v1-adapter-root', '/kaggle/input/a')):
            with self.assertRaises(ValueError):
                validate(flags)

    def test_existing_v21_flow_is_unchanged(self):
        flags = ['NEW_RUN', '--runtime', 'kaggle', '--run-id', 'kaggle-v21-test', '--input-root', '/kaggle/input/v21',
                 '--checkpoint-dataset', 'owner/slug', '--dataset-zip', sft.KAGGLE_V21_ZIP, '--full',
                 '--data-mode', sft.AUTO_CURATED_PILOT, '--confirm-auto-curated-full', '--epochs', '5']
        validate(flags)
        with self.assertRaises(ValueError):
            validate(['NEW_RUN', '--runtime', 'kaggle', '--run-id', 'kaggle-vi-test', '--input-root', '/kaggle/input/v21',
                      '--checkpoint-dataset', 'owner/slug', '--dataset-zip', sft.KAGGLE_V21_ZIP, '--full',
                      '--data-mode', sft.AUTO_CURATED_PILOT, '--confirm-auto-curated-full', '--epochs', '5'])

    def test_checkpoint_storage_accepts_vi_runs_and_keeps_v21_slugs(self):
        self.assertTrue(storage.RUN_PATTERN.fullmatch('kaggle-vi-full-20261128T000000Z-abc123'))
        self.assertTrue(storage.RUN_PATTERN.fullmatch('kaggle-v21-x'))
        self.assertFalse(storage.RUN_PATTERN.fullmatch('kaggle-vx-x'))
        run = 'kaggle-v21-20261126T142511Z-c83066cd'
        self.assertEqual(storage.run_dataset_slug(run), 'qwen-v21-' + hashlib.sha256(run.encode()).hexdigest()[:20])
        self.assertTrue(storage.run_dataset_slug('kaggle-vi-a').startswith('qwen-vi-'))


class NotebookTest(unittest.TestCase):
    def test_notebook_is_built_from_current_sources(self):
        self.assertEqual((ROOT / 'qwen-sft-vi-kaggle.ipynb').read_text(encoding='utf-8'), builder.build(),
                         'Chạy lại build_vi_kaggle_notebook.py sau khi sửa mã nguồn được nhúng.')

    def test_code_cells_compile_and_embed_every_runtime_dependency(self):
        notebook = json.loads((ROOT / 'qwen-sft-vi-kaggle.ipynb').read_text(encoding='utf-8'))
        namespace = {}
        for cell in notebook['cells']:
            if cell['cell_type'] == 'code':
                source = ''.join(cell['source'])
                compile(source, cell['id'], 'exec')
                if cell['id'] == 'embedded-runtime':
                    exec(source, namespace)
        self.assertEqual(set(namespace['EMBEDDED_RUNTIME_FILE_SHA256']), set(builder.RUNTIME_FILES))
        for name, digest in namespace['EMBEDDED_RUNTIME_FILE_SHA256'].items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest)


class NotebookLaunchTest(unittest.TestCase):
    """Chạy các ô cấu hình và bootstrap với /kaggle giả để kiểm tra lệnh mà notebook sẽ gọi."""

    def namespace(self, root, **settings):
        import sys
        import types

        notebook = json.loads((ROOT / 'qwen-sft-vi-kaggle.ipynb').read_text(encoding='utf-8'))
        cells = {cell['id']: ''.join(cell['source']) for cell in notebook['cells']}
        space = {}
        exec(cells['settings'], space)
        exec(cells['kaggle-bootstrap'], space)
        space.update(settings)
        space['INPUT'], space['WORKSPACE'] = root / 'input', root / 'working'
        space['sys'] = types.SimpleNamespace(platform='linux', version_info=(3, 12), executable=sys.executable)
        return space

    def make_input(self, root):
        folder = root / 'input' / 'huy' / 'vi-data' / 'split-vi-v1'
        folder.mkdir(parents=True)
        for name in ('train', 'validation', 'test'):
            (folder / f'{name}.jsonl').write_text('{}\n', encoding='utf-8')
        (root / 'working').mkdir()
        return folder.parent.resolve()

    def test_every_training_mode_builds_flags_train_sft_accepts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            expected_root = self.make_input(root)
            for mode in ('PREFLIGHT', 'SMOKE', 'FULL'):
                space = self.namespace(root, MODE=mode)
                run_id, input_root, flags, adapter = space['prepare_launch']()
                self.assertEqual(input_root, expected_root)
                self.assertTrue(run_id.startswith('kaggle-vi-'))
                args = validate(flags)
                self.assertEqual((args.full, args.preflight), (mode != 'SMOKE', mode == 'PREFLIGHT'))
                self.assertEqual(adapter is not None, mode == 'FULL')
            space = self.namespace(root, MODE='RESUME', RUN_ID='kaggle-vi-full-x', CONFIRM_OWN_CHECKPOINT=True, RESUME_STEP=25)
            _, _, flags, _ = space['prepare_launch']()
            self.assertEqual(validate(flags).resume_step, 25)
            with self.assertRaises(ValueError):
                self.namespace(root, MODE='RESUME', RUN_ID='kaggle-vi-full-x')['prepare_launch']()
            command, output = self.namespace(root, MODE='FULL')['evaluation_command'](
                root / 'code', 'kaggle-vi-full-x', expected_root, root / 'adapter')
            self.assertIn('--cache-dir', command)
            self.assertEqual(output.name, 'kaggle-vi-full-x')

    def test_locate_input_requires_a_single_matching_dataset(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'input').mkdir()
            (root / 'working').mkdir()
            with self.assertRaises(ValueError):
                self.namespace(root, MODE='FULL')['prepare_launch']()


class RuntimeEvalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        synth.generate(Path(cls.temp.name) / 'data', 16, 8, 5)
        rows = [json.loads(line) for line in (Path(cls.temp.name) / 'data' / 'drafts.jsonl').read_text(encoding='utf-8').splitlines()]
        cls.by_type = {}
        for row in rows:
            cls.by_type.setdefault(row['task_type'], row)
        cls.rows = rows

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_reference_answers_score_correct(self):
        for row in self.rows:
            self.assertEqual(runtime_eval.score(row, row['messages'][2]['content']), {'format_ok': True, 'correct': True}, row['id'])

    def test_wrong_answers_score_incorrect(self):
        explain = self.by_type['explanation']
        self.assertFalse(runtime_eval.score(explain, 'Mình tính được.\nĐáp số: 999.999.')['correct'])
        correct = self.by_type['error_correction']
        reference = correct['messages'][2]['content']
        wrong_step = reference.replace('bước ', 'bước 9', 1)
        self.assertFalse(runtime_eval.score(correct, wrong_step)['correct'])
        practice = self.by_type['practice_mcq']
        value = json.loads(practice['messages'][2]['content'])
        value['correct_option_index'] = (value['correct_option_index'] + 1) % len(value['options'])
        self.assertFalse(runtime_eval.score(practice, json.dumps(value, ensure_ascii=False))['correct'])
        self.assertEqual(runtime_eval.score(practice, 'không phải JSON'), {'format_ok': False, 'correct': False})
        grounded = self.by_type['grounded_qa']
        self.assertFalse(runtime_eval.score(grounded, '{"quotes": []}')['correct'])
        refusal = self.by_type['grounded_refusal']
        payload = json.loads(refusal['messages'][1]['content'])
        sentence = payload['sources'][0]['excerpt'].split('. ')[0]
        invented = json.dumps({'quotes': [{'source': 1, 'quote': 'Nội dung không có trong nguồn đã cho.'}]}, ensure_ascii=False)
        self.assertTrue(runtime_eval.score(refusal, invented)['correct'])
        self.assertTrue(runtime_eval.score(refusal, 'xin lỗi')['correct'])
        self.assertIsInstance(sentence, str)

    def test_summary_and_adoption_decision(self):
        references = [row['messages'][2]['content'] for row in self.rows]
        broken = ['' for _ in self.rows]
        report = runtime_eval.summarize(self.rows, {'base': broken, 'fine_tuned': references})
        self.assertTrue(report['decision']['adopt_adapter'])
        self.assertEqual(report['paired']['only_fine_tuned'] + report['paired']['both_correct'], len(self.rows))
        worse = runtime_eval.summarize(self.rows, {'base': references, 'fine_tuned': broken})
        self.assertFalse(worse['decision']['adopt_adapter'])
        self.assertIn('KHÔNG dùng adapter', runtime_eval.markdown(worse))


class ServerEvalTest(unittest.TestCase):
    """Đánh giá qua server llama.cpp và tệp chọn adapter cho backend."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        synth.generate(self.root / 'data', 10, 4, 21)
        rows = (self.root / 'data' / 'drafts.jsonl').read_text(encoding='utf-8').splitlines()
        (self.root / 'split').mkdir()
        (self.root / 'split' / 'test.jsonl').write_text('\n'.join(rows) + '\n', encoding='utf-8')
        self.references = {json.dumps(json.loads(r)['messages'][:2], ensure_ascii=False): json.loads(r)['messages'][2]['content']
                           for r in rows}
        self.manifest = self.root / 'training-manifest.json'
        self.manifest.write_text('{"global_step": 216}', encoding='utf-8')

    def tearDown(self):
        self.temp.cleanup()

    def fake(self, tuned_good=True):
        def complete(url, messages, *, scale, **_):
            good = scale == 1.0 and tuned_good
            return self.references[json.dumps(messages, ensure_ascii=False)] if good else 'Không biết.'
        return complete

    def test_server_eval_reports_and_writes_selection_only_when_adopted(self):
        report = runtime_eval.run_server(self.root / 'split', 'http://127.0.0.1:1', self.root / 'eval', complete=self.fake())
        self.assertEqual(report['variants']['fine_tuned']['accuracy'], 1.0)
        self.assertEqual(report['runtime'], 'llama.cpp server')
        lora = self.root / 'lora.gguf'
        lora.write_bytes(b'gguf')
        selection = self.root / 'models' / 'tutor-selection.json'
        self.assertTrue(runtime_eval.write_selection(report, selection, self.manifest, [lora]))
        data = json.loads(selection.read_text(encoding='utf-8'))
        self.assertEqual(data['accepted_adapter']['training_manifest_sha256'], hashlib.sha256(self.manifest.read_bytes()).hexdigest())
        self.assertEqual(data['acceptance_status'], 'AUTO_CHECKS_PASSED')
        self.assertEqual(data['runtime_artifacts'], {'lora.gguf': hashlib.sha256(b'gguf').hexdigest()})
        with self.assertRaises(ValueError):
            runtime_eval.write_selection(report, selection, self.manifest)
        weak = runtime_eval.run_server(self.root / 'split', 'http://127.0.0.1:1', self.root / 'eval-weak',
                                       complete=self.fake(tuned_good=False))
        self.assertFalse(runtime_eval.write_selection(weak, self.root / 'other.json', self.manifest))
        self.assertFalse((self.root / 'other.json').exists())

    def test_server_request_matches_backend_contract(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, self.headers.get('Authorization'),
                             json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                payload = json.dumps({'choices': [{'message': {'content': 'ok'}}]}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f'http://127.0.0.1:{server.server_address[1]}'
            messages = [{'role': 'system', 'content': 's'}, {'role': 'user', 'content': 'u'}]
            self.assertEqual(runtime_eval.server_complete(url, messages, scale=1.0, lora_id=0, api_key='k',
                                                          max_new_tokens=64, timeout=5), 'ok')
        finally:
            server.shutdown()
            server.server_close()
        path, header, body = seen[0]
        self.assertEqual((path, header), ('/v1/chat/completions', 'Bearer k'))
        self.assertEqual((body['messages'], body['temperature'], body['lora']), (messages, 0, [{'id': 0, 'scale': 1.0}]))


class AuditTest(unittest.TestCase):
    def test_clean_data_passes_and_injected_faults_are_caught(self):
        with tempfile.TemporaryDirectory() as root:
            synth.generate(Path(root) / 'data', 24, 12, 11)
            rows = [json.loads(line) for line in (Path(root) / 'data' / 'drafts.jsonl').read_text(encoding='utf-8').splitlines()]
        summary, problems, warnings = audit.audit(rows)
        self.assertEqual((problems, warnings), ([], []))
        self.assertGreater(summary['arithmetic_checked'], 100)
        broken = json.loads(json.dumps(rows))
        explain = next(r for r in broken if r['task_type'] == 'explanation')
        message = explain['messages'][2]
        line = next(l for l in message['content'].splitlines() if '= ' in l and l[0].isdigit())
        number = line.rstrip('.').split('= ')[-1].split()[0]
        wrong_number = synth.fmt(audit.read_number(number) + 1)
        message['content'] = message['content'].replace(line, line.replace('= ' + number, '= ' + wrong_number, 1))
        practice = next(r for r in broken if r['task_type'] == 'practice_mcq')
        value = json.loads(practice['messages'][2]['content'])
        value['correct_option_index'] = (value['correct_option_index'] + 1) % len(value['options'])
        practice['messages'][2]['content'] = json.dumps(value, ensure_ascii=False)
        refusal = next(r for r in broken if r['task_type'] == 'grounded_refusal')
        refusal['messages'][2]['content'] = '{"quotes": [{"source": 1, "quote": "x"}]}'
        question = next(r for r in broken if r['task_type'] == 'explanation' and r is not explain)
        payload = json.loads(question['messages'][1]['content'])
        payload['question'] = payload['question'].replace(' ', '  ', 1)
        question['messages'][1]['content'] = json.dumps(payload, ensure_ascii=False)
        _, problems, _ = audit.audit(broken)
        joined = '\n'.join(problems)
        for expected in ('sai số học', 'phương án đúng khác', 'mẫu từ chối', 'hai khoảng trắng'):
            self.assertIn(expected, joined)

    def test_safe_evaluator(self):
        self.assertEqual(audit.evaluate('(12 + 3) × 2'), 30)
        self.assertEqual(audit.evaluate('380.000 × 35%'), 133000)
        self.assertEqual(audit.evaluate('-32 − 16'), -48)
        with self.assertRaises(ValueError):
            audit.evaluate('__import__("os")')


class PipelineTest(unittest.TestCase):
    def test_review_sample_then_finalize_with_rejected_template(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root) / 'work'
            started = synth.pipeline_start(work, 24, 12, 4)
            self.assertEqual(started['stage'], 'awaiting_review')
            sample = work / 'REVIEW_SAMPLE.csv'
            with self.assertRaises(ValueError):
                synth.pipeline_finalize(work, 'Huy', 'CC0-1.0', False)
            with self.assertRaises(ValueError):
                synth.pipeline_finalize(work, 'tôi', 'CC0-1.0', True)
            with sample.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                columns, rows = reader.fieldnames, list(reader)
            self.assertEqual(len(rows), started['templates'])
            rejected = rows[0]['template']
            for row in rows:
                row['decision'] = 'REJECT' if row['template'] == rejected else 'ok'
            with sample.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
            result = synth.pipeline_finalize(work, 'Huy', 'CC0-1.0', False)
            self.assertEqual(result['rejected_templates'], [rejected])
            upload = work / 'kaggle-upload' / synth.KAGGLE_FOLDER
            kept = [json.loads(line) for name in ('train', 'validation', 'test')
                    for line in (upload / f'{name}.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(kept), result['approved'])
            self.assertFalse(any(synth.template_of(row) == rejected for row in kept))
            self.assertTrue(all(row['source_permission'].startswith('APPROVED | ') for row in kept))
            self.assertEqual(json.loads((work / 'STATUS.json').read_text(encoding='utf-8'))['stage'], 'ready_for_kaggle')
            with self.assertRaises(ValueError):
                synth.pipeline_finalize(work, 'Huy', 'CC0-1.0', True)

    def test_all_ok_flag_accepts_blank_sample(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root) / 'work'
            synth.pipeline_start(work, 12, 6, 9)
            result = synth.pipeline_finalize(work, 'Huy', 'CC0-1.0', True)
            self.assertEqual(result['rejected_templates'], [])
            self.assertEqual(result['approved'], 12 * 3 + 6 * 3)


if __name__ == '__main__':
    unittest.main()
