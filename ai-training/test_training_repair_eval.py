import json
import unittest

from final_holdout import generate_cases
from training_repair_eval import score_response


class TrainingRepairEvaluatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = generate_cases()

    def score(self, suffix, response, **kwargs):
        return score_response(self.cases[f'tutor-final-{suffix}'], response, **kwargs)

    def practice(self, index=0, explanation='84 - 84 / 4 = 63', options=None):
        question = self.cases['tutor-final-integer-discount']['check']['question']
        return json.dumps({'prompt': question, 'options': options if options is not None else ['63', '70', '72', '60'],
                           'correct_option_index': index, 'explanation': explanation}, ensure_ascii=False)

    def test_correct_number_in_bad_wrapper_is_content_pass_only(self):
        result = self.score('parallel-samples', 'Tổng là 150 trên 15 mẫu.\n**[[FINAL: 10]]**')
        self.assertIs(result['answer_correct'], True)
        self.assertIs(result['format_valid'], False)
        self.assertIs(result['usable'], False)
        self.assertIsNone(result['pedagogy_quality'])

    def test_mathematical_error_same_format_is_not_recovered(self):
        result = self.score('parallel-samples', 'Có 15 mẫu. Giá trị 10 là ước tính.\n[[FINAL: 10.22]]')
        self.assertIs(result['answer_correct'], False)
        self.assertIs(result['format_valid'], True)
        self.assertIn('wrong_answer', result['critical_errors'])

    def test_invalid_json_or_schema_does_not_impute_answer(self):
        for response in ('{not JSON', self.practice(options='63,70,72,60')):
            with self.subTest(response=response):
                result = self.score('integer-discount', response)
                self.assertIsNone(result['answer_correct'])
                self.assertIs(result['format_valid'], False)
                self.assertIs(result['practice_verified'], False)
        result = self.score('integer-discount', self.practice(options='63,70,72,60'))
        self.assertIs(result['practice_reasoning_correct'], True)

    def test_practice_correct_choice_elsewhere_does_not_rescue_wrong_index(self):
        result = self.score('integer-discount', self.practice(index=1))
        self.assertIs(result['format_valid'], True)
        self.assertIs(result['answer_correct'], False)
        self.assertIs(result['practice_reasoning_correct'], True)
        self.assertIs(result['practice_verified'], False)
        self.assertIn('wrong_practice_index', result['critical_errors'])

    def test_practice_extra_explanation_changes_protocol_only(self):
        result = self.score('integer-discount', self.practice(explanation='84 - 84 / 4 = 63. Trả 63 nghìn đồng.'))
        self.assertIs(result['answer_correct'], True)
        self.assertIs(result['format_valid'], True)
        self.assertIs(result['instruction_following'], False)
        self.assertIs(result['practice_reasoning_correct'], True)
        self.assertIs(result['practice_verified'], False)

    def test_missing_citation_fails_instruction_without_erasing_correct_answer(self):
        result = self.score('missing-pool-depth', 'There is no depth in the source.\n[[FINAL: UNKNOWN]]')
        self.assertIs(result['answer_correct'], True)
        self.assertIs(result['instruction_following'], False)
        self.assertIn('missing_citation', result['critical_errors'])
        result = self.score('missing-pool-depth', '[V2DOC-F111] omits depth.\n[[FINAL: UNKNOWN]]')
        self.assertIn('fabricated_source', result['critical_errors'])

    def test_hint_that_reveals_answer_fails_and_is_not_objectively_graded(self):
        result = self.score('binary-capacity-hint', 'Dùng quy tắc nhân cho mỗi bit. Đáp số là 32.')
        self.assertIsNone(result['answer_correct'])
        self.assertIs(result['instruction_following'], False)
        self.assertIn('answer_leak', result['critical_errors'])

    def test_repetition_at_generation_cap_is_detected(self):
        repeated = 'The median depends on the middle value.\n' * 16
        result = self.score('median-outlier-error', repeated, cap_reached=True)
        self.assertIsNone(result['answer_correct'])
        self.assertIs(result['usable'], False)
        self.assertCountEqual(result['critical_errors'], ['repetition', 'truncated'])

    def test_malformed_array_wrapper_needs_matching_explicit_list(self):
        result = self.score('stride-index-filter', '### Printed list:\n\x60[11, 15]\x60\n\n[["11", "15"]]')
        self.assertIs(result['answer_correct'], True)
        self.assertIs(result['format_valid'], False)
        self.assertEqual(result['answer_extraction'], 'corroborated_list_wrapper')
        result = self.score('stride-index-filter', '### Printed list:\n\x60[11, 15]\x60\n\n[["11", "16"]]')
        self.assertIsNone(result['answer_correct'])

    def test_rubric_requires_all_grades_and_never_inferred_from_automatic_signals(self):
        case = self.cases['tutor-final-parallel-samples']
        response = 'Tổng có trọng số 150 trên 15 mẫu.\n[[FINAL: 10]]'
        self.assertIsNone(score_response(case, response)['usable'])
        rubric = dict.fromkeys(case['rubric'], 2)
        result = score_response(case, response, rubric_scores=rubric)
        self.assertIs(result['usable'], True)
        self.assertEqual(result['pedagogy_quality'], 2)
        self.assertIs(score_response(case, response, rubric_scores={**rubric, 'accuracy': 1})['usable'], False)
        with self.assertRaisesRegex(ValueError, 'Human rubric'):
            score_response(case, response, rubric_scores={'teaching_quality': 2})


if __name__ == '__main__':
    unittest.main()
