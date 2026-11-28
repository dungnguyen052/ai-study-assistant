import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import evaluation_leakage as leakage
from dataset import Record


def case(text):
    return {'messages': [{'role': 'system', 'content': 'Shared system prompt.'}, {'role': 'user', 'content': text}]}


def record(record_id, text):
    return Record(1, 1, {'id': record_id, **case(text)})


class EvaluationLeakageTests(unittest.TestCase):
    def setUp(self):
        self.content = 'Where did Charles set his bicycle early this morning?'
        self.independent = {'independent': case(self.content)}
        self.regression = {'regression': case('Explain an independent process in astronomy.')}
        self.benchmark = leakage.BenchmarkPrompts({**self.independent, **self.regression})
        self.suite_sha = leakage.digest_bytes(leakage.json_bytes({
            'independent': self.independent, 'regression': self.regression,
        }))

    def test_detects_exact_embedded_and_near_user_prompts(self):
        fixtures = {
            'exact_prompt': self.content.upper(),
            'embedded_prompt': 'Additional evidence is supplied. ' + self.content + ' Give a reason.',
            'near_prompt': 'Where did Charles set his bicycle before this morning?',
        }
        for reason, prompt in fixtures.items():
            with self.subTest(reason=reason):
                self.assertEqual(self.benchmark.match(prompt), ('independent', reason))
        self.assertIsNone(self.benchmark.match('What colour is a red fox?'))

    def test_scans_validation_and_original_questions_but_excludes_test_and_system(self):
        splits = {
            'train': [record('unrelated', 'What colour is a red fox?'),
                      record('regression', 'What is a square?')],
            'validation': [record('contextualized', 'Refer to the extensive excerpt.')],
            'test': [record('test-only', self.content)],
        }
        report = leakage.inspect_training_splits(SimpleNamespace(splits=splits), {
            'records': {'contextualized': {'question': self.content}},
        }, self.benchmark)
        self.assertEqual(report['rows_examined'], {'train': 2, 'validation': 1})
        self.assertEqual(report['prompts_examined'], 4)
        self.assertEqual(report['matches'], [
            {'split': 'train', 'record_id': 'regression', 'case_id': 'regression', 'reason': 'same_id'},
            {'split': 'validation', 'record_id': 'contextualized', 'case_id': 'independent', 'reason': 'exact_prompt'},
        ])

    def test_audit_rejects_duplicate_suite_ids(self):
        with self.assertRaisesRegex(ValueError, 'ID chồng lặp'):
            leakage.audit_benchmark_leakage(Path('.'), self.independent, self.independent)

    def test_audit_refuses_frozen_evidence_for_different_suite(self):
        with tempfile.TemporaryDirectory() as scratch, self.assertRaisesRegex(ValueError, 'SHA-256 nội dung benchmark'):
            leakage.audit_benchmark_leakage(Path(scratch), self.independent, self.regression)

    def test_audit_fails_with_record_and_case_when_scanned_archive_overlaps(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / leakage.RELEASES['v1'][0]).touch()
            match = {'split': 'train', 'record_id': 'source-row', 'case_id': 'independent', 'reason': 'near_prompt'}
            with (
                patch.object(leakage, 'SUITE_SHA256', self.suite_sha),
                patch.object(leakage, 'scan_release', return_value={'matches': [match]}),
                self.assertRaisesRegex(ValueError, 'source-row → independent'),
            ):
                leakage.audit_benchmark_leakage(root, self.independent, self.regression)

    def test_audit_uses_verified_historical_archives_and_rechecks_v21(self):
        with (
            tempfile.TemporaryDirectory() as scratch,
            patch.object(leakage, 'SUITE_SHA256', self.suite_sha),
            patch.object(leakage, 'scan_release', return_value={'matches': []}) as scan,
        ):
            report = leakage.audit_benchmark_leakage(Path(scratch), self.independent, self.regression)
        scan.assert_called_once()
        self.assertEqual(scan.call_args.args[0], 'v21')
        self.assertEqual(report['releases']['v1']['evidence'], 'verified_cpu_scan_of_frozen_archive')
        self.assertEqual(report['releases']['v2']['evidence'], 'verified_cpu_scan_of_frozen_archive')
        self.assertEqual(report['releases']['v21']['evidence'], 'verified_and_scanned_in_session')


if __name__ == '__main__':
    unittest.main()
