import json
import unittest
from collections import Counter

from benchmark_v2 import evaluate_response
from benchmark_v2 import generate_cases as task08_cases
from final_holdout import generate_cases as historical_final_cases
from training_repair_holdout import PREFIX, generate_cases


class RepairHoldoutTests(unittest.TestCase):
    def test_holdout_covers_all_capabilities_without_reusing_benchmark_ids_or_prompts(self):
        cases = generate_cases()
        self.assertEqual(len(cases), 32)
        self.assertEqual(len({case['source_group'] for case in cases.values()}), 32)
        self.assertTrue(all(ident.startswith(PREFIX) for ident in cases))
        self.assertEqual(Counter(case['language'] for case in cases.values()), {'vi': 16, 'en': 16})
        self.assertEqual(sorted(Counter(case['category'] for case in cases.values()).values()), [4] * 8)
        historical = [*historical_final_cases().values(), *task08_cases()]
        self.assertFalse(set(cases) & {case['id'] for case in historical})
        seen = {case['messages'][-1]['content'] for case in historical}
        self.assertTrue(all(case['messages'][-1]['content'] not in seen for case in cases.values()))
        self.assertEqual(cases, generate_cases())

    def test_frozen_number_code_and_practice_oracles_have_consistent_canonical_answers(self):
        cases = generate_cases()
        self.assertEqual(cases[PREFIX + 'prefix-xor']['check']['answer'], [1, 7, 4, 1])
        self.assertEqual(cases[PREFIX + 'rotating-belt']['check']['answer'], [6, 12, 7, 9])
        self.assertEqual(cases[PREFIX + 'divmod-recomposition']['check']['answer'], [8, 3, 5])
        self.assertEqual(cases[PREFIX + 'frequency-signed-subtract']['check']['answer'], [1, -1, -1])
        for ident, case in cases.items():
            with self.subTest(case=ident):
                check = case['check']
                answer = check['answer']
                if check['kind'] == 'hint':
                    self.assertTrue(evaluate_response(case, case['reference'])['instruction_following'])
                    continue
                if check['kind'] == 'practice':
                    response = json.dumps({'prompt': check['question'], 'options': [str(n) for n in
                                          (answer - 2, answer, answer + 1, answer + 3)],
                                           'correct_option_index': 1, 'explanation': f'{check["equation"]} = {answer}'})
                else:
                    response = case['reference'] + '\n[[FINAL: ' + (json.dumps(answer) if isinstance(answer, list) else str(answer)) + ']]'
                result = evaluate_response(case, response)
                self.assertTrue(result['accuracy'])
                self.assertTrue(result['instruction_following'])
                self.assertFalse(result.get('hallucination', False))


if __name__ == '__main__':
    unittest.main()
