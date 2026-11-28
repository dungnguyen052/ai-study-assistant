import ast
import csv
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import dataset
import export_reviewed
import vi_tutor_synth as synth

ENGINE = Path(__file__).resolve().parent.parent / 'services' / 'api' / 'app' / 'services' / 'tutor_engine.py'


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


class RuntimeContractTest(unittest.TestCase):
    @unittest.skipUnless(ENGINE.is_file(), 'Không có mã nguồn tutor_engine.py')
    def test_control_prompts_match_tutor_engine(self):
        constants = {node.value for node in ast.walk(ast.parse(ENGINE.read_text(encoding='utf-8')))
                     if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        for text in (*synth.CONTROL.values(), synth.GROUNDED_CONTROL):
            self.assertIn(text, constants)
        stop_words = next(node for node in ast.walk(ast.parse(ENGINE.read_text(encoding='utf-8')))
                          if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'STOP_WORDS')
        self.assertEqual(synth.STOP_WORDS, frozenset(ast.literal_eval(stop_words.value.args[0])))


class NumberTest(unittest.TestCase):
    def test_format_and_read_vietnamese_numbers(self):
        self.assertEqual(synth.fmt(1250000), '1.250.000')
        self.assertEqual(synth.fmt(Fraction(5, 2)), '2,5')
        self.assertEqual(synth.fmt(Fraction(1, 3)), '1/3')
        self.assertEqual(synth.number_readings('1.250.000'), {1250000})
        self.assertEqual(synth.number_readings('2,5'), {Fraction(5, 2)})
        self.assertEqual(synth.number_readings('1,250'), {Fraction(5, 4), 1250})
        self.assertEqual(synth.last_number_readings('Đáp số: 72 chiếc.'), {72})


class GenerateTest(unittest.TestCase):
    def generate(self, root, name='out', problems=40, notices=20, seed=7):
        folder = Path(root) / name
        summary = synth.generate(folder, problems, notices, seed)
        return folder, summary

    def test_generated_drafts_pass_runtime_and_dataset_checks(self):
        with tempfile.TemporaryDirectory() as root:
            folder, summary = self.generate(root)
            self.assertEqual(summary['records'], 40 * 3 + 20 * 3)
            count, issues = synth.check_file(folder / 'drafts.jsonl')
            self.assertEqual((count, issues), (180, []))
            rows = read_jsonl(folder / 'drafts.jsonl')
            self.assertEqual({r['task_type'] for r in rows},
                             {'explanation', 'error_correction', 'practice_mcq', 'grounded_qa', 'grounded_refusal'})
            for row in rows:
                system, user, reply = (m['content'] for m in row['messages'])
                payload = json.loads(user)
                if row['task_type'] == 'error_correction':
                    attempt_answer = payload['student_attempt'].rsplit('Đáp số:', 1)[1]
                    right_answer = reply.rsplit('Đáp số đúng:', 1)[1]
                    self.assertNotEqual(synth.normalized(attempt_answer), synth.normalized(right_answer))
                if row['task_type'] == 'explanation':
                    self.assertIn('Đáp số:', reply)
                    self.assertTrue(synth.has_vietnamese(reply))
                if row['task_type'] == 'grounded_refusal':
                    self.assertEqual(json.loads(reply), {'quotes': []})
            self.assertTrue((folder / 'PROVENANCE.txt').read_text(encoding='utf-8').startswith(synth.PROVENANCE_ID))

    def test_same_seed_gives_same_output(self):
        with tempfile.TemporaryDirectory() as root:
            first, _ = self.generate(root, 'a', 12, 5)
            second, _ = self.generate(root, 'b', 12, 5)
            self.assertEqual((first / 'drafts.jsonl').read_bytes(), (second / 'drafts.jsonl').read_bytes())

    def test_refuses_repository_or_non_empty_output(self):
        with self.assertRaises(ValueError):
            synth.generate(Path(__file__).resolve().parent / 'should-not-exist', 1, 0, 1)
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / 'keep.txt').write_text('x', encoding='utf-8')
            with self.assertRaises(ValueError):
                synth.generate(Path(root), 1, 0, 1)

    def test_review_csv_round_trips_through_export_and_split(self):
        with tempfile.TemporaryDirectory() as root:
            folder, _ = self.generate(root, problems=12, notices=6)
            review = folder / 'review.csv'
            with review.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                columns, rows = reader.fieldnames, list(reader)
            for row in rows:
                row.update({'review_status': 'APPROVED', 'content_review': 'APPROVED', 'language_review': 'APPROVED',
                            'rights_review': 'APPROVED', 'reviewer': 'Trần Kiểm Định', 'rights_license': 'CC0-1.0',
                            'rights_evidence': f'internal:PROVENANCE.txt#{synth.PROVENANCE_ID}'})
            with review.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
            output = Path(root) / 'approved.jsonl'
            self.assertEqual(export_reviewed.export_reviewed(folder / 'drafts.jsonl', review, output), 54)
            approved = read_jsonl(output)
            self.assertTrue(all(r['source_permission'].startswith('APPROVED | ') and r['license'] == 'CC0-1.0' for r in approved))
            records, issues = dataset.read_records([output])
            self.assertEqual(issues + dataset.dataset_issues(records), [])
            splits = dataset.split_records(records, (0.8, 0.1, 0.1), 42)
            self.assertTrue(all(splits))
            self.assertEqual(sum(map(len, splits)), 54)


class KeepApprovedTest(unittest.TestCase):
    def test_partial_review_exports_only_approved_rows(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'out'
            synth.generate(folder, 10, 5, 3)
            review = folder / 'review.csv'
            with review.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                columns, rows = reader.fieldnames, list(reader)
            for index, row in enumerate(rows):
                if index % 3 == 0:
                    row['review_status'] = 'REJECTED'
                    row['review_notes'] = 'Đề chưa tự nhiên.'
                elif index % 3 == 1:
                    row.update({'review_status': 'APPROVED', 'content_review': 'APPROVED', 'language_review': 'APPROVED',
                                'rights_review': 'APPROVED', 'reviewer': 'Trần Kiểm Định', 'rights_license': 'CC0-1.0',
                                'rights_evidence': f'internal:PROVENANCE.txt#{synth.PROVENANCE_ID}'})
            with review.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaises(ValueError):
                export_reviewed.export_reviewed(folder / 'drafts.jsonl', review, Path(root) / 'all.jsonl')
            approved = sum(1 for index in range(len(rows)) if index % 3 == 1)
            summary = synth.keep_approved(folder / 'drafts.jsonl', review, Path(root) / 'approved')
            self.assertEqual(summary['kept'], approved)
            self.assertEqual(summary['by_status'], {'REJECTED': len(range(0, len(rows), 3)), 'APPROVED': approved,
                                                    'DRAFT': len(rows) - approved - len(range(0, len(rows), 3))})
            kept = Path(root) / 'approved'
            output = Path(root) / 'approved.jsonl'
            self.assertEqual(export_reviewed.export_reviewed(kept / 'drafts.jsonl', kept / 'review.csv', output), approved)
            with self.assertRaises(ValueError):
                synth.keep_approved(folder / 'drafts.jsonl', review, Path(root) / 'approved')


class RuntimeIssueTest(unittest.TestCase):
    def practice(self, options, index):
        oracle = {'prompt': 'Tính 2 + 3.', 'answer': '5', 'explanation': '1. 2 + 3 = 5.\nĐáp số: 5.'}
        payload = {'question': 'Tạo câu trắc nghiệm.', 'student_attempt': None, 'verified_practice': oracle}
        reply = synth.dumps({'prompt': oracle['prompt'], 'options': options, 'correct_option_index': index,
                             'explanation': oracle['explanation']})
        return {'messages': [{'role': 'system', 'content': synth.CONTROL['practice']},
                             {'role': 'user', 'content': synth.dumps(payload)}, {'role': 'assistant', 'content': reply}]}

    def test_practice_rules(self):
        self.assertEqual(synth.runtime_issues(self.practice(['4', '5', '6'], 1)), [])
        self.assertTrue(synth.runtime_issues(self.practice(['4', '5', '6'], 0)))
        self.assertTrue(synth.runtime_issues(self.practice(['5', '5', '6'], 0)))

    def test_grounded_quote_must_be_verbatim_and_relevant(self):
        excerpt = 'Điểm giữa kỳ chiếm 30% tổng điểm. Hạn nộp bài là ngày 5/6.'
        payload = {'question': 'Điểm giữa kỳ chiếm bao nhiêu?', 'student_attempt': None,
                   'sources': [{'source': 1, 'excerpt': excerpt}]}

        def record(quotes):
            return {'messages': [{'role': 'system', 'content': synth.GROUNDED_CONTROL},
                                 {'role': 'user', 'content': synth.dumps(payload)},
                                 {'role': 'assistant', 'content': synth.dumps({'quotes': quotes})}]}
        self.assertEqual(synth.runtime_issues(record([{'source': 1, 'quote': 'Điểm giữa kỳ chiếm 30% tổng điểm.'}])), [])
        self.assertEqual(synth.runtime_issues(record([])), [])
        self.assertTrue(synth.runtime_issues(record([{'source': 1, 'quote': 'Điểm giữa kỳ chiếm 40% tổng điểm.'}])))
        self.assertTrue(synth.runtime_issues(record([{'source': 1, 'quote': 'Hạn nộp bài là ngày 5/6.'}])))

    def test_unknown_system_prompt_is_rejected(self):
        data = {'messages': [{'role': 'system', 'content': 'You are a study tutor.'},
                             {'role': 'user', 'content': synth.dumps({'question': 'Hỏi', 'student_attempt': None})},
                             {'role': 'assistant', 'content': 'Trả lời có dấu tiếng Việt.'}]}
        self.assertTrue(synth.runtime_issues(data))


class FromGsmTest(unittest.TestCase):
    GOOD = {
        'question_vi': 'Tháng Tư, Ngọc bán được 48 chiếc kẹp tóc. Tháng Năm, Ngọc bán được một nửa số đó. Hỏi cả hai tháng Ngọc bán được bao nhiêu chiếc?',
        'steps_vi': ['Số kẹp bán trong tháng Năm: 48 : 2 = 24 chiếc.', 'Tổng số kẹp hai tháng: 48 + 24 = 72 chiếc.'],
        'answer_vi': '72 chiếc kẹp tóc',
        'wrong_steps_vi': ['Số kẹp bán trong tháng Năm: 48 × 2 = 96 chiếc.', 'Tổng số kẹp hai tháng: 48 + 96 = 144 chiếc.'],
        'wrong_step': 1,
        'wrong_reason_vi': '“Một nửa” nghĩa là chia 2, không phải nhân 2.',
    }

    def write_items(self, path, items):
        path.write_text(''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in items), encoding='utf-8')

    def test_only_verified_translations_are_kept(self):
        english = dict(self.GOOD, question_vi='Natalia sold 48 clips. How many clips altogether?',
                       wrong_reason_vi='Half means divide by two.', steps_vi=['48 / 2 = 24', '48 + 24 = 72'])
        same_wrong = dict(self.GOOD, wrong_steps_vi=['Số kẹp bán trong tháng Năm: 48 : 3 = 16 chiếc.', 'Tổng: 48 + 24 = 72 chiếc.'])
        items = [{'id': 'gsm8k-train-1', 'gold': '72', 'parsed': self.GOOD},
                 {'id': 'gsm8k-train-2', 'gold': '73', 'parsed': self.GOOD},
                 {'id': 'gsm8k-train-3', 'gold': '72', 'parsed': english},
                 {'id': 'gsm8k-train-4', 'gold': '72', 'parsed': same_wrong},
                 {'id': 'gsm8k-train-5', 'gold': '72', 'parsed': None}]
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'drafts.jsonl'
            self.write_items(source, items)
            summary = synth.from_gsm([source], Path(root) / 'out', 3, 'Qwen/Qwen3-14B')
            self.assertEqual(summary['records'], 3)
            self.assertEqual(sum(summary['rejected'].values()), 4)
            rows = read_jsonl(Path(root) / 'out' / 'drafts.jsonl')
            self.assertEqual({r['source_group'] for r in rows}, {'gsm-vi-gsm8k-train-1'})
            self.assertTrue(all(r['license'] == 'MIT' for r in rows))
            self.assertEqual(synth.check_file(Path(root) / 'out' / 'drafts.jsonl'), (3, []))


if __name__ == '__main__':
    unittest.main()
