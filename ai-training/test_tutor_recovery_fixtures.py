import ast
import io
import json
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

from dataset import record_error
from train_sft import digest_bytes, json_bytes
from training_repair_data import (
    detect_overlap,
    group_rows,
    heldout_index,
    package_cases,
)
from training_repair_eval import score_response
from tutor_recovery_fixtures import generate_fixtures, grounded_specs


class TutorRecoveryFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = generate_fixtures()

    def test_schema_provenance_and_evidence_are_reproducible(self):
        self.assertEqual(self.fixtures, generate_fixtures())
        self.assertEqual(Counter(case['category'] for _, _, case in self.fixtures), {
            'code_trace': 6, 'grounded': 4, 'missing_information': 4, 'concept': 8,
            'misconception': 4, 'worked_steps': 6, 'hint_only': 5, 'practice': 4,
        })
        for row, locator, case in self.fixtures:
            with self.subTest(row=row['id']):
                self.assertIsNone(record_error(row))
                self.assertEqual(locator['record_sha256'], digest_bytes(json_bytes(row)))
                self.assertEqual(locator['curation_review'], 'DERIVED_VERIFIED')
                self.assertEqual(locator['pedagogy_review'], 'REVIEW_REQUIRED')
                self.assertEqual(locator['language'], 'vi')
                self.assertEqual(locator['source_group'], row['source_group'])
                self.assertEqual(case['messages'], row['messages'][:2])
                self.assertIsNone(score_response(case, case['reference'])['pedagogy_quality'])

    def test_ai_review_replaces_exactly_four_rows_and_is_reproducible(self):
        expected = {
            'indoor-scales-alignment': '6475714f395c79f1071fcff4f74e6dd509462e187980cf4d809ce3a3a79ebfa8',
            'language-club-certification': 'b7be2567a7273a71a6a98f85cbef55ece4302c23fd363f87975bb394330cb33c',
            'observatory-travel-cost': 'd1f52b3968fb2c70d43b23e86314268b457f87a50216d40fefd1515c7c06cda0',
            'ratio-parts-versus-total': '655938b1a7a7eba8f8747705f795d54eb8b0cd52594e5fa2dbc6e13ea6c8fa8d',
        }
        reviewed = generate_fixtures(ai_reviewed=True)
        self.assertEqual(reviewed, generate_fixtures(ai_reviewed=True))
        self.assertEqual(self.fixtures, generate_fixtures())
        changed = {}
        for legacy, actual in zip(self.fixtures, reviewed, strict=True):
            row, locator, case = actual
            family = locator['rule']
            self.assertEqual(legacy[0]['id'], row['id'])
            if family not in expected:
                self.assertEqual(legacy, actual)
                continue
            self.assertTrue(locator['modified'])
            self.assertEqual(locator['pedagogy_review'], 'REVIEW_REQUIRED')
            self.assertEqual(locator['record_sha256'], digest_bytes(json_bytes(row)))
            self.assertTrue(score_response(case, case['reference'])['answer_correct'])
            changed[family] = locator['record_sha256']
        self.assertEqual(changed, expected)

    def test_ai_reviewed_grounding_refreshes_reference_only_when_source_changes(self):
        originals = {locator['rule']: locator for _, locator, _ in self.fixtures}
        reviewed_docs = {family: (fields, key, missing)
                         for family, _, fields, key, _, missing in grounded_specs(ai_reviewed=True)}
        for row, locator, case in generate_fixtures(ai_reviewed=True):
            family = locator['rule']
            if not locator['modified'] or family not in reviewed_docs:
                continue
            with self.subTest(family=family):
                fields, key, missing = reviewed_docs[family]
                check = case['check']
                document_sha = digest_bytes(check['source_text'].encode())
                self.assertEqual(locator['document_sha256'], document_sha)
                self.assertEqual(check['source_id'], '[V2DOC-' + document_sha[:12].upper() + ']')
                self.assertEqual(check['insufficient'], missing)
                self.assertEqual(check['answer'], fields.get(key, 'UNKNOWN'))
                self.assertIn(check['source_id'], row['messages'][1]['content'])
                self.assertIn(check['source_id'], row['messages'][2]['content'])
                if missing:
                    self.assertEqual(locator['reference_id'], originals[family]['reference_id'])
                    self.assertEqual(check['answer'], 'UNKNOWN')
                else:
                    self.assertEqual(locator['reference_id'], '961377C716DD')
                    self.assertNotEqual(locator['reference_id'], originals[family]['reference_id'])

    def test_rendered_trusted_snippets_produce_the_declared_result(self):
        for row, locator, case in self.fixtures:
            if case['category'] != 'code_trace':
                continue
            with self.subTest(row=row['id']):
                visible = row['messages'][1]['content'].split('```python\n', 1)[1].split('\n```', 1)[0]
                definition = visible.rsplit('\nprint(', 1)[0]
                self.assertEqual(locator['code_sha256'], digest_bytes(definition.encode()))
                out = io.StringIO()
                # Run the fixed fixture from this module only, without user or model text.
                with redirect_stdout(out):
                    exec(compile(visible, '<trusted repair fixture>', 'exec'), {})  # noqa: S102
                self.assertEqual(ast.literal_eval(out.getvalue().strip()), case['check']['answer'])

    def test_grounded_answers_and_abstentions_trace_to_the_exact_local_source(self):
        docs = {family: (fields, key, missing) for family, _, fields, key, _, missing in grounded_specs()}
        for row, locator, case in self.fixtures:
            if locator['rule'] not in docs:
                continue
            with self.subTest(row=row['id']):
                fields, key, missing = docs[locator['rule']]
                check = case['check']
                self.assertEqual(check['source_id'], f'[V2DOC-{locator["reference_id"]}]')
                self.assertEqual(locator['document_sha256'], digest_bytes(check['source_text'].encode()))
                self.assertEqual(check['answer'], fields.get(key, 'UNKNOWN'))
                self.assertEqual(check['insufficient'], missing)
                self.assertIn(check['source_id'], case['reference'])
                self.assertIn('fabricated_source', score_response(case, case['reference'] + '\n[V2DOC-FAKE123]')['critical_errors'])

    def test_practice_and_hints_fail_when_the_oracle_is_violated(self):
        for row, _, case in self.fixtures:
            check = case['check']
            with self.subTest(row=row['id']):
                if check['kind'] == 'practice':
                    original = score_response(case, case['reference'])
                    self.assertTrue(original['practice_verified'])
                    wrong = json.loads(case['reference'])
                    wrong['correct_option_index'] = (wrong['correct_option_index'] + 1) % 4
                    score = score_response(case, json.dumps(wrong, ensure_ascii=False))
                    self.assertFalse(score['practice_verified'])
                    self.assertIn('wrong_practice_index', score['critical_errors'])
                elif check['kind'] == 'hint':
                    original = score_response(case, case['reference'])
                    self.assertTrue(original['instruction_following'])
                    leak = case['reference'] + '\nĐáp số là ' + check['answer_words'][0] + '.'
                    self.assertIn('answer_leak', score_response(case, leak)['critical_errors'])

    def test_no_family_padding_or_holdout_overlap(self):
        _, cases = package_cases()
        lexical, semantic = heldout_index(Path(__file__).resolve().parent, cases)
        rows = [row for row, _, _ in self.fixtures]
        locators = {row['id']: locator for row, locator, _ in self.fixtures}
        self.assertTrue(all(not detect_overlap(row, locators[row['id']], lexical, semantic) for row in rows))
        self.assertTrue(all(len(group) == 1 for group in group_rows(rows, locators).values()))


if __name__ == '__main__':
    unittest.main()
