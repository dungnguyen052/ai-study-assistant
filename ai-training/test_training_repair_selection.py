import json
import unittest
from copy import deepcopy

from benchmark_v2 import RUBRIC
from final_holdout import generate_cases as historical_cases
from test_final_evaluation import acceptance_fixture
from train_sft import digest_bytes, json_bytes
from training_repair_selection import (
    REQUIRED_CATEGORIES,
    REVIEW_KIND,
    select_checkpoint,
)


def jsonl(cases):
    return b''.join(json_bytes(case) + b'\n' for case in cases.values())


class RepairSelectionTests(unittest.TestCase):
    def setUp(self):
        self.cases, self.answers, self.records = {}, {}, {}
        for category_index, category in enumerate(REQUIRED_CATEGORIES):
            for i in range(3):
                key = f'repair-val-fixture-{category}-{i}'
                record = 'example-' + key
                group = 'group-' + key
                number = 14 + category_index + i
                question = f'Selection-fixture {category} fluorometer row {number} and coordinate {i}.'
                kind = 'hint' if category == 'hint_only' else 'practice' if category == 'practice' else 'number'
                check = {'kind': kind, 'answer': number, 'signals': []}
                if kind == 'hint':
                    answer = 'Bắt đầu bằng cách xác định đại lượng cần tính.'
                elif kind == 'practice':
                    check.update(question=question, equation=f'10+{number - 10}')
                    answer = json.dumps({'prompt': question, 'options': [str(number + n) for n in range(4)],
                                         'correct_option_index': 0, 'explanation': f'10+{number - 10} = {number}'})
                else:
                    answer = f'Dùng phép cộng sau khi quy đổi về cùng đơn vị.\n[[FINAL: {number}]]'
                self.cases[key] = {'id': key, 'category': category, 'language': 'vi' if i < 2 else 'en',
                                   'source_group': group, 'check': check, 'reference': str(number), 'rubric': RUBRIC,
                                   'source': {'origin': 'repair_validation', 'record_id': record},
                                   'messages': [{'role': 'system', 'content': 'Act as a tutor.'},
                                                {'role': 'user', 'content': question}]}
                self.records[record] = {'source_group': group, 'split': 'validation'}
                self.answers[key] = answer
        group = 'fixture-train-only'
        self.records['train-fixture'] = {'source_group': group, 'split': 'train'}
        holdout = {'repair-holdout-fixture': {'id': 'repair-holdout-fixture', 'source_group': 'fixture-held-out',
                                             'messages': [{'role': 'system', 'content': 'Tutor.'},
                                                          {'role': 'user', 'content': 'Separate heldout simulation about tectonic plates.'}]}}
        self.holdout = jsonl(holdout)
        self.evidence = self.make_evidence()
        measured = acceptance_fixture(self.cases)
        self.base_rows = measured['base']
        candidate_rows = measured['fine_tuned']
        for base, candidate in zip(self.base_rows, candidate_rows, strict=True):
            key = base['case_id']
            case = self.cases[key]
            base['response'] = candidate['response'] = self.answers[key]
            if case['check']['kind'] == 'number' and key.endswith(('-0', '-2')):
                base['response'] = 'Sau phép quy đổi, em lấy tổng.\n[[FINAL: 96]]'
        self.candidates = {
            'early': {'step': 20, 'validation_loss': 0.8, 'adapter_sha256': '1' * 64, 'rows': candidate_rows},
            'late': {'step': 40, 'validation_loss': 0.2, 'adapter_sha256': '2' * 64, 'rows': deepcopy(candidate_rows)},
        }

    def make_evidence(self, **overrides):
        validation = jsonl(self.cases)
        manifest = json_bytes({'status': 'READY_FOR_TRAINING', 'records': self.records,
                               'validation_cases': {'count': len(self.cases), 'sha256': digest_bytes(validation)},
                               'holdout': {'count': 1, 'sha256': digest_bytes(self.holdout)}, **overrides})
        return {'manifest': manifest, 'manifest_sha256': digest_bytes(manifest), 'validation_cases': validation,
                'holdout': self.holdout}

    def review(self):
        # Fixture proof for selector mechanics. Nothing is reviewed or approved for a real dataset.
        reviews = {'kind': REVIEW_KIND, 'reviewer': 'fixture-test-only', 'reviewed_at': '2026-01-01T00:00:00Z',
                   'validation_sha256': digest_bytes(self.evidence['validation_cases']), 'records': {}}
        for variant, rows in [('base', self.base_rows), *((name, entry['rows']) for name, entry in self.candidates.items())]:
            reviews['records'][variant] = {row['case_id']: {'scores': dict.fromkeys(RUBRIC, 2),
                                                           'reason': 'fixture only',
                                                           'response_sha256': digest_bytes(row['response'].encode())}
                                           for row in rows}
        return reviews

    def select_with_review(self, review=None):
        raw = json_bytes(self.review() if review is None else review)
        return select_checkpoint(evidence=self.evidence, base_rows=self.base_rows, candidates=self.candidates,
                                 human_reviews=raw, expected_review_sha256=digest_bytes(raw))

    def test_loss_never_selects_a_checkpoint(self):
        result = self.select_with_review()
        self.assertEqual(result['status'], 'CHECKPOINT_SELECTED')
        self.assertEqual(result['selected_checkpoint'], 'early')
        self.assertEqual(result['candidates']['late']['validation_loss'], 0.2)
        graded = sum(case['check']['kind'] != 'hint' for case in self.cases.values())
        self.assertEqual(result['candidates']['early']['metrics']['answer_correct']['n'], graded)
        self.assertEqual(result['candidates']['early']['metrics']['format_valid']['n'], graded)

    def test_blocks_snapshot_if_training_data_or_review_is_unconfirmed(self):
        result = select_checkpoint(evidence=self.make_evidence(status='DATA_NOT_READY', readiness_blockers=['low_coverage']))
        self.assertEqual(result['reasons'], ['dataset_not_ready', 'low_coverage'])
        result = select_checkpoint(evidence=self.evidence, base_rows=self.base_rows, candidates=self.candidates)
        self.assertIn('rubric_evidence_required', result['reasons'])
        review = self.review()
        review['records']['early'][next(iter(self.cases))]['response_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'hash phản hồi'):
            self.select_with_review(review)

    def test_blocks_reused_holdout_or_overlapping_group(self):
        first = self.cases.pop(next(iter(self.cases)))
        first['id'] = 'repair-holdout-fixture'
        self.cases[first['id']] = first
        with self.assertRaisesRegex(ValueError, 'ID holdout'):
            select_checkpoint(evidence=self.make_evidence())
        self.cases.pop(first['id'])
        self.records['train-fixture']['source_group'] = next(iter(self.records.values()))['source_group']
        with self.assertRaisesRegex(ValueError, 'Nhóm bài trùng'):
            select_checkpoint(evidence=self.make_evidence())

    def test_relabelled_historical_holdout_prompt_cannot_select_checkpoint(self):
        historical = next(iter(historical_cases().values()))
        first = self.cases[next(iter(self.cases))]
        first['messages'] = historical['messages']
        with self.assertRaisesRegex(ValueError, 'trùng hoặc gần trùng nội dung holdout'):
            select_checkpoint(evidence=self.make_evidence())

    def test_denies_mismatched_decoding_or_new_critical_error(self):
        rows = self.candidates['early']['rows']
        rows[0]['effective_generation_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'generation parameters differ'):
            self.select_with_review()
        rows[0]['effective_generation_sha256'] = self.base_rows[0]['effective_generation_sha256']
        rows[1]['response'] = 'Lập phép tính.\n[[FINAL: 97]]'
        result = self.select_with_review()
        self.assertFalse(result['candidates']['early']['gates']['no_new_critical_errors'])
        self.assertEqual(result['selected_checkpoint'], 'late')


if __name__ == '__main__':
    unittest.main()
