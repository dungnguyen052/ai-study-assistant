import json
import tempfile
import unittest
import zipfile
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

from train_sft import digest_bytes
from training_repair_data import (
    GSM,
    KNOWN_WRONG,
    group_rows,
    mathdial_review,
    normalize_grounded,
    read_package,
    training_summary,
    validation_summary,
    verified_practice,
)


def dialogue(*turns):
    return {'messages': [{'role': 'system', 'content': 'Tutor.'}, *[
        {'role': 'user' if index % 2 == 0 else 'assistant', 'content': text}
        for index, text in enumerate(turns)
    ]]}


class RepairDataTests(unittest.TestCase):
    def test_wrong_student_work_is_flagged_in_later_turn(self):
        row = dialogue('What is the change?', 'First compare the two values.',
                       'I subtracted 10 from 15, which is negative.', 'Very good. You applied the right rule.')
        self.assertEqual(mathdial_review(row, {'verified_final': '33'}),
                         [{'turn': 2, 'signal': 'possible_endorsement_of_invalid_work'}])
        row['messages'][-1]['content'] = 'Good effort. However, check that the result is positive.'
        self.assertEqual(mathdial_review(row, {'verified_final': '33'}), [])
        row['messages'][-1]['content'] = 'The answer is 33.'
        self.assertEqual(mathdial_review(row, {'verified_final': '33'}),
                         [{'turn': 2, 'signal': 'possible_early_answer'}])

    def test_practice_requires_four_distinct_choices_and_correct_index(self):
        prompt = 'An oscillator completes 16 cycles in 240 seconds. How long is one period in seconds?'
        value = {'prompt': prompt, 'options': ['4', '15', '18', '60'], 'correct_option_index': 1,
                 'explanation': 'Divide total elapsed time by cycles. 240 / 16 = 15.'}
        locator = {'source': 'project', 'rule': 'elapsed-period'}

        def check(candidate):
            return verified_practice({**dialogue(prompt, json.dumps(candidate)), 'task_type': 'practice'}, locator)

        self.assertEqual(check(value)[1], Fraction(15))
        for options in ('4', ['4', '15'], ['4', '15', '18', '4']):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'practice_schema_invalid'):
                check(dict(value, options=options))
        with self.assertRaisesRegex(ValueError, 'practice_gold_index_mismatch'):
            check(dict(value, correct_option_index=0))
        with self.assertRaisesRegex(ValueError, 'verified arithmetic'):
            check(dict(value, explanation='Calculate 36 / 2 = 18.'))

    def test_grounding_keeps_source_text_and_cites_the_exact_excerpt(self):
        source = 'Thư viện giữ chỗ trong 15 phút sau giờ hẹn.'
        row = {**dialogue('Dùng đoạn trích.\n\n' + source + '\n\nThư viện giữ chỗ bao lâu?',
                          'Thư viện giữ chỗ trong 15 phút.', 'Thư viện có bao nhiêu ghế?', 'Không đủ thông tin.'),
               'task_type': 'source_grounding'}
        original = deepcopy(row)
        labeled, evidence, abilities = normalize_grounded(row, {'rule': 'library-seat', 'language': 'vi'})
        self.assertEqual(row, original)
        self.assertEqual(evidence['document_sha256'], digest_bytes(source.encode()))
        citation = '[V2DOC-' + evidence['reference_id'] + ']'
        self.assertIn(citation + ' ' + source, labeled['messages'][1]['content'])
        self.assertTrue(all(citation in message['content'] for message in labeled['messages'][2::2]))
        self.assertTrue(labeled['messages'][-1]['content'].endswith('[[FINAL: UNKNOWN]]'))
        self.assertEqual(abilities, {'grounded_answer', 'grounded_abstention'})
        row['messages'][2]['content'] = 'Thư viện giữ chỗ trong 30 phút.'
        with self.assertRaisesRegex(ValueError, 'grounded_answer_not_verbatim_or_mapped'):
            normalize_grounded(row, {'rule': 'library-seat', 'language': 'vi'})

    def test_problem_family_is_grouped_across_different_source_ids(self):
        rows = [dict(dialogue(prompt, 'Use the disclosed prices.'), id=ident, source_group=ident)
                for ident, prompt in (
                    ('shared-a', 'Compare original discount price 80 before discount 12 and 7 remaining.'),
                    ('shared-b', 'Compare price remaining, original 80 before discounts 12 and 7.'),
                    ('separate', 'Draw a different experiment about pencil color.'),
                )]
        locators = {row['id']: {'source': 'project'} for row in rows}
        groups = [{row['id'] for row in group} for group in group_rows(rows, locators).values()]
        self.assertIn({'shared-a', 'shared-b'}, groups)
        self.assertIn({'separate'}, groups)

    def test_validation_counts_distinct_verified_families_and_reports_shortfall(self):
        rows = [{'id': 'a'}, {'id': 'b'}]
        locators = {row['id']: {'split_component': 'same', 'capabilities': ['code'], 'language': 'vi', 'source': 'project'}
                    for row in rows}
        cases = [{'source': {'record_id': row['id']}, 'category': 'code_trace', 'language': 'vi'} for row in rows]
        stats = validation_summary(rows, locators, cases, 1)
        self.assertEqual(stats['group_counts']['code'], 1)
        self.assertEqual(stats['counts']['code'], 2)
        self.assertIn('code: 1/3 nhóm validation có oracle', stats['warnings'])
        self.assertIn('quarantined_review', stats)
        self.assertIn('v2-dial-645', KNOWN_WRONG)

    def test_package_reader_rejects_checksum_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'dataset.zip'
            metadata = {'sha256': {'train.jsonl': digest_bytes(b'expected')}}
            with zipfile.ZipFile(path, 'x') as archive:
                archive.writestr('manifest.json', json.dumps(metadata))
                archive.writestr('train.jsonl', 'changed')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                read_package(path)

    def test_training_summary_flags_limited_domains_and_no_vietnamese(self):
        row = {'id': 'gsm'}
        locator = {'gsm': {'source': GSM, 'language': 'en', 'capabilities': ['math'], 'split_component': 'arithmetic'}}
        stats = training_summary([row], locator)
        self.assertEqual(stats['source_counts'], {GSM: 1})
        self.assertEqual(stats['group_counts']['code'], 0)
        self.assertIn('Train: GSM8K chiếm 1/1 (100.0%).', stats['warnings'])
        self.assertIn('Train: tiếng Việt chỉ có 0/1 (0.0%).', stats['warnings'])
