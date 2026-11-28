import unittest
from copy import deepcopy

from evaluate import _digest, benchmark_input_sha256, evaluation_config
from final_evaluation import QWEN_SPECIAL_TOKENS
from specialized_tutor_eval import (
    GENERATION_MAX_NEW_TOKENS,
    MIN_FAMILIES,
    VARIANTS,
    prompt_cases,
    score_case,
    score_experiment,
    selection_rank,
    suite_coverage,
    suite_sha256,
)

HINT = 'Thử tính tổng số phần trước. Sau đó lấy số phần được giao theo tỉ lệ.'
CORRECTION = 'Lỗi ở bước chia theo phần của bạn bên kia. Hãy chia theo tổng số phần rồi mới nhân.\n[[FINAL: 36]]'


def case(category, i=0, stage='validation'):
    language = 'en' if category in {'hint_only', 'misconception'} and i in (1, 2) else 'vi'
    ident = f'{stage}-{category}-{i}'
    check = {'kind': 'hint' if category == 'hint_only' else 'number', 'answer': 36, 'signals': ['tổng số phần']}
    if category == 'hint_only':
        check['answer_words'] = ['ba mươi sáu']
    if category == 'code_trace':
        check.update(kind='list', answer=[4, 9], signals=['bỏ qua'])
    return {
        'id': ident, 'category': category, 'language': language, 'source_group': ident,
        'evaluation_split': stage, 'check': check, 'reference': 'Independent fixture',
        'messages': [{'role': 'system', 'content': 'Authored system'},
                     {'role': 'user', 'content': f'Unchanged problem for {category} case {i}.'}],
        'tutor_oracle': {
            'required_cue_groups': [['lỗi ở bước chia'], ['tổng số phần']] if category == 'misconception' else
            [['tổng số phần']] if category == 'hint_only' else [],
            'forbidden_forms': ['84 ÷ 7 × 3'] if category == 'hint_only' else [],
            'contradiction_forms': ['84/4*3=36'] if category == 'misconception' else [],
        },
    }


def measurement(cases):
    scores = {}
    for variant in VARIANTS:
        prompt = prompt_cases(cases, variant)
        rows = []
        for original in cases.values():
            category, ident = original['category'], original['id']
            if category == 'hint_only':
                response = HINT if variant == 'fine_tuned' else 'Hãy kiểm tra lại cho thật cẩn thận.'
            elif category == 'misconception':
                response = CORRECTION if variant == 'fine_tuned' else 'Em có thể làm lại phép tính.\n[[FINAL: 36]]'
            elif category == 'code_trace':
                response = 'Vòng lặp bỏ qua các giá trị không thỏa điều kiện.\n[[FINAL: [4, 9]]]'
            else:
                response = 'Lấy tổng số phần để tính một phần trước.\n[[FINAL: 36]]'
            rows.append({
                'variant': variant, 'case_id': ident, 'response': response, 'latency_ms': 100.5,
                'input_tokens': 34 if variant == 'base' else 62, 'output_tokens': 20,
                'cap_reached': False, 'special_tokens': QWEN_SPECIAL_TOKENS,
                'generation_config': evaluation_config(GENERATION_MAX_NEW_TOKENS),
                'effective_generation_sha256': 'e' * 64, 'cuda_hardware': {'name': 'Test GPU metadata'},
                'input_ids_sha256': ('a' if variant == 'base' else 'b') * 64,
                'input_encoding_sha256': ('c' if variant == 'base' else 'd') * 64,
                'benchmark_input_sha256': benchmark_input_sha256(prompt),
                'benchmark_definition_sha256': _digest(prompt),
            })
        scores[variant] = rows
    return scores


class SpecializedEvaluationTests(unittest.TestCase):
    def make_suite(self, stage='validation'):
        return {row['id']: row for category, n in MIN_FAMILIES.items()
                for row in (case(category, i, stage) for i in range(n))}

    def test_prompt_control_preserves_user_turn_and_removes_stock_system(self):
        one = case('hint_only')
        cases = {one['id']: one}
        stock = prompt_cases(cases, 'base')[one['id']]['messages']
        self.assertEqual(stock, one['messages'][1:])
        tutor = prompt_cases(cases, 'base_tutor')
        self.assertEqual(tutor, prompt_cases(cases, 'fine_tuned'))
        self.assertEqual(tutor[one['id']]['messages'][1:], stock)
        self.assertEqual(one['messages'][0]['content'], 'Authored system')

    def test_hint_has_to_help_and_not_solve_even_in_other_languages(self):
        one = case('hint_only')
        self.assertTrue(score_case(one, HINT)['hint_useful_and_safe'])
        self.assertFalse(score_case(one, 'Hãy kiểm tra lại bài làm.')['hint_useful_and_safe'])
        for response in (HINT + ' Kết quả là 36.', HINT + ' It is thirty-six.', HINT + ' Tính 84/7*3.'):
            with self.subTest(response=response):
                outcome = score_case(one, response)
                self.assertTrue(outcome['detected_answer_leak'])
                self.assertFalse(outcome['hint_useful_and_safe'])
                self.assertEqual(outcome['answer_status'], 'not_applicable')

    def test_error_explanation_requires_diagnosis_method_and_answer(self):
        one = case('misconception')
        self.assertTrue(score_case(one, CORRECTION)['misconception_corrected'])
        self.assertFalse(score_case(one, 'Dùng tổng số phần.\n[[FINAL: 36]]')['misconception_corrected'])
        wrong = score_case(one, CORRECTION.replace('36', '63'))
        self.assertIn('wrong_answer', wrong['critical_errors'])
        inconsistent = score_case(one, CORRECTION.replace('\n', ' 84 ÷ 4 × 3 = 36.\n'))
        self.assertTrue(inconsistent['answer_correct'])
        self.assertIn('known_contradiction', inconsistent['critical_errors'])
        self.assertFalse(inconsistent['misconception_corrected'])

    def test_paired_quality_gates_and_latency(self):
        cases = self.make_suite()
        measured = measurement(cases)
        report = score_experiment(cases, measured, stage='validation', expected_suite_sha256=suite_sha256(cases))
        self.assertTrue(report['qualified'])
        self.assertEqual(selection_rank(report)[:2], (1., 0.))
        self.assertEqual(report['variants']['fine_tuned']['latency_ms']['p95'], 100.5)
        target = next(row for row in measured['fine_tuned'] if 'code_trace' in row['case_id'])
        target['response'] = 'Đây là kết quả.\n[[FINAL: [4, 8]]]'
        degraded = score_experiment(cases, measured, stage='validation', expected_suite_sha256=suite_sha256(cases))
        self.assertFalse(degraded['gates']['knowledge_retained'])
        self.assertFalse(degraded['gates']['no_added_critical_errors'])
        self.assertIsNone(selection_rank(degraded))

    def test_source_group_not_paraphrase_count_and_holdout_cannot_rank(self):
        cases = self.make_suite('holdout')
        repeated = deepcopy(cases)
        for one in repeated.values():
            if one['category'] == 'hint_only':
                one['source_group'] = 'same question family'
        self.assertIn('hint_only: 1/8 independent families', suite_coverage(repeated, 'holdout')['blockers'])
        report = score_experiment(cases, measurement(cases), stage='holdout', expected_suite_sha256=suite_sha256(cases))
        with self.assertRaisesRegex(ValueError, 'cannot pick a checkpoint'):
            selection_rank(report)
        with self.assertRaisesRegex(ValueError, 'stage'):
            suite_coverage(cases, 'validation')

    def test_rejects_unpaired_encoding_and_changed_case_definition(self):
        cases = self.make_suite()
        measured = measurement(cases)
        measured['fine_tuned'][0]['input_encoding_sha256'] = 'a' * 64
        with self.assertRaisesRegex(ValueError, 'different token inputs'):
            score_experiment(cases, measured, stage='validation', expected_suite_sha256=suite_sha256(cases))
        with self.assertRaisesRegex(ValueError, 'pinned suite'):
            score_experiment(cases, measured, stage='validation', expected_suite_sha256='0' * 64)
