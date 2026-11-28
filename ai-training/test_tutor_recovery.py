import csv
import io
import tempfile
import unittest
from pathlib import Path

from train_sft import digest_bytes, json_bytes
from tutor_recovery import (
    CAPABILITIES,
    GSM,
    MIN_GROUPS,
    assign_splits,
    build,
    distribution,
    excel_cell,
    make_review_csv,
    retain_reviewed_splits,
)


class TutorRecoveryTests(unittest.TestCase):
    def test_distinct_vietnamese_families_go_to_all_three_splits(self):
        groups, records, cases = {}, {}, {}
        for category in CAPABILITIES:
            for n in range(sum(MIN_GROUPS.values())):
                family = f'{category}-{n}'
                row = {'id': family, 'task_type': category}
                groups[family] = [row]
                cases[family] = {'category': category}
                records[family] = {'source': 'project', 'language': 'vi'}
        for n in range(50):
            family = f'gsm-{n}'
            groups[family] = [{'id': family, 'task_type': 'worked_solution'}]
            cases[family] = {'category': 'worked_steps'}
            records[family] = {'source': GSM, 'language': 'en'}
        splits = assign_splits(groups, records, cases)
        stats, blockers = distribution(splits, records, cases)
        self.assertEqual(blockers, [])
        self.assertEqual(sum(len([row for row in split if row['id'].startswith('code_trace-')])
                             for split in splits.values()), sum(MIN_GROUPS.values()))
        for split in stats.values():
            self.assertGreaterEqual(split['vietnamese_share'], 0.60)
            self.assertLessEqual(split['gsm8k_share'], 0.30)

    def test_counting_distinct_families_does_not_reward_repeated_rows(self):
        rows = [{'id': str(n), 'task_type': 'explanation'} for n in range(4)]
        records = {row['id']: {'source': 'project', 'language': 'vi', 'split_component': 'same'} for row in rows}
        cases = {row['id']: {'category': 'concept'} for row in rows}
        stats, blockers = distribution({'train': rows}, records, cases)
        self.assertEqual(stats['train']['oracle_cases']['concept'], 4)
        self.assertEqual(stats['train']['vietnamese_oracle_groups']['concept'], 1)
        self.assertTrue(any('concept có 1/3' in warning for warning in blockers))

    def test_review_csv_is_excel_safe_and_never_preapproves_a_row(self):
        row = {'id': 'r1', 'topic': 'toán', 'task_type': 'explanation', 'source_group': 'family-1',
               'license': 'MIT', 'source_permission': 'pinned test fixture',
               'messages': [{'role': 'system', 'content': 'tutor'},
                            {'role': 'user', 'content': 'Số chẵn là gì?'},
                            {'role': 'assistant', 'content': 'Số có phần dư 0 khi chia cho 2.'}]}
        case = {'id': 'r1', 'decision': 'REVIEW_REQUIRED', 'priority': 'P1_VI_TUTOR', 'source': 'project',
                'issue_category': 'pedagogy_review', 'answer': '=2+2'}
        records = {'r1': {'source': 'project', 'language': 'vi', 'split': 'train',
                          'record_sha256': digest_bytes(json_bytes(row))}}
        blob = make_review_csv([case], {'r1': row}, records, {})
        self.assertTrue(blob.startswith(b'\xef\xbb\xbf'))
        output = next(csv.DictReader(io.StringIO(blob.decode('utf-8-sig'))))
        self.assertIn('Số chẵn', output['user_turns'])
        self.assertEqual(output['status'], 'REVIEW_REQUIRED')
        self.assertEqual(output['source_answer'], "'=2+2")
        self.assertTrue(all(output[key] == '' for key in ('reviewer', 'reviewer_decision', 'reviewed_at', 'reviewer_notes')))
        self.assertEqual(excel_cell(' @HYPERLINK'), "' @HYPERLINK")

    def test_never_overwrites_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / 'repair.zip'
            existing.write_bytes(b'prior build')
            with self.assertRaises(FileExistsError):
                build(root / 'v1.zip', root / 'final.zip', existing, root / 'review.csv')
            self.assertEqual(existing.read_bytes(), b'prior build')

    def test_review_locks_split_order_and_allows_only_declared_changes(self):
        old = {'train': [{'id': 'b'}, {'id': 'a', 'answer': 1}], 'validation': [{'id': 'c'}], 'test': []}
        revised = {'id': 'a', 'answer': 2}
        families = {'a': [revised], 'b': [old['train'][0]], 'c': old['validation']}
        locators = {ident: {} for ident in families}
        locked = retain_reviewed_splits(families, locators, old, {'a'})
        self.assertEqual(locked, {**old, 'train': [old['train'][0], revised]})
        self.assertEqual(locators['a'], {'split': 'train', 'split_component': 'a'})
        with self.assertRaisesRegex(ValueError, 'Phạm vi nội dung sửa'):
            retain_reviewed_splits(families, locators, old, set())

    def test_review_fails_closed_if_source_family_crosses_splits_or_record_disappears(self):
        a, b = {'id': 'a'}, {'id': 'b'}
        old = {'train': [a], 'validation': [b], 'test': []}
        locators = {'a': {}, 'b': {}}
        with self.assertRaisesRegex(ValueError, 'giao nhau'):
            retain_reviewed_splits({'merged': [a, b]}, locators, old, set())
        with self.assertRaisesRegex(ValueError, 'trùng lặp: b'):
            retain_reviewed_splits({'a': [a]}, locators, old, set())
