import tempfile
import unittest
from pathlib import Path

from specialized_cases import generate_specialized_cases
from specialized_dataset import check_scope, make_record, source_inputs
from specialized_tutor_eval import score_case


class SpecializedDatasetTests(unittest.TestCase):
    def setUp(self):
        self.cases = generate_specialized_cases()

    def test_checked_references_pass_their_observable_oracles(self):
        self.assertEqual(self.cases, generate_specialized_cases())
        self.assertEqual(len({case['source_group'] for case in self.cases}), len(self.cases))
        for case in self.cases:
            with self.subTest(case=case['id']):
                metric = {'hint_only': 'hint_useful_and_safe',
                          'misconception': 'misconception_corrected'}.get(case['category'], 'retention_correct')
                self.assertTrue(score_case(case, case['reference'])[metric])

    def test_hint_arithmetic_spoiler_and_wrong_correction_fail(self):
        hint = next(case for case in self.cases if case['category'] == 'hint_only')
        response = hint['reference'] + ' Đáp số là 40.'
        self.assertIn('answer_leak', score_case(hint, response)['critical_errors'])
        correction = next(case for case in self.cases if case['category'] == 'misconception')
        wrong = correction['reference'].replace('[[FINAL: 40]]', '[[FINAL: 45]]')
        self.assertFalse(score_case(correction, wrong)['misconception_corrected'])

    def test_scope_checks_families_and_heldout_rows(self):
        training_case = next(case for case in self.cases if case['evaluation_split'] == 'train')
        validation_case = next(case for case in self.cases if case['evaluation_split'] == 'validation')
        holdout_case = next(case for case in self.cases if case['evaluation_split'] == 'holdout')
        training, train_origin = make_record(training_case, 'train')
        validation, val_origin = make_record(validation_case, 'validation')
        splits = {'train': [training], 'validation': [validation]}
        locators = {training['id']: train_origin, validation['id']: val_origin}
        suites = {'validation': {validation_case['id']: validation_case},
                  'holdout': {holdout_case['id']: holdout_case}}
        check_scope(splits, locators, suites)
        shared = {**holdout_case, 'source_group': train_origin['split_component']}
        with self.assertRaisesRegex(ValueError, 'trùng'):
            check_scope(splits, locators, {**suites, 'holdout': {shared['id']: shared}})
        reused = {**holdout_case, 'source': {**holdout_case['source'], 'record_id': training['id']}}
        with self.assertRaisesRegex(ValueError, 'holdout chứa'):
            check_scope(splits, locators, {**suites, 'holdout': {reused['id']: reused}})

    def test_source_digest_is_checked_before_reading_package(self):
        with tempfile.TemporaryDirectory() as directory:
            stale = Path(directory) / 'source.zip'
            stale.write_bytes(b'different dataset')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                source_inputs(stale)
