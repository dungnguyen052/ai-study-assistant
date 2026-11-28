import json
import tempfile
import unittest
from pathlib import Path

from final_dataset import SemanticIndex, arithmetic, check_practice, code_oracle
from final_holdout import generate_cases, load_cases


class FinalDatasetTests(unittest.TestCase):
    def test_arithmetic_rejects_visible_conflict(self):
        self.assertEqual(arithmetic('Use (5 + 7) / 4 = 3.'), [3])
        self.assertEqual(arithmetic('The result is 10 * 0.5 = 5.'), [5])
        with self.assertRaisesRegex(ValueError, 'arithmetic conflict'):
            arithmetic('10 / 3 = 7.')

    def test_practice_index_is_checked_against_explanation(self):
        prompt = 'An oscillator completes 16 cycles in 240 seconds. How long is one period in seconds?'
        response = {'prompt': prompt, 'options': ['4', '15'], 'correct_option_index': 1,
                    'explanation': 'Divide total elapsed time by cycles. 240 / 16 = 15.'}
        row = {'messages': [{'content': prompt}, {'content': json.dumps(response)}]}
        locator = {'source': 'project', 'rule': 'elapsed-period'}
        self.assertEqual(check_practice(row, locator), 'practice_arithmetic_oracle')
        response['correct_option_index'] = 0
        row['messages'][-1]['content'] = json.dumps(response)
        with self.assertRaisesRegex(ValueError, 'selected option'):
            check_practice(row, locator)
        response['explanation'] = 'Suppose 4 cycles happen in 16 seconds. 16 / 4 = 4.'
        row['messages'][-1]['content'] = json.dumps(response)
        with self.assertRaisesRegex(ValueError, 'selected option'):
            check_practice(row, locator)

    def test_semantic_signature_catches_numeric_paraphrase_across_splits(self):
        index = SemanticIndex()
        index.add('train', 'Compare original discount price 80 before discount 12 and 7 remaining.', 'source-1')
        self.assertTrue(index.match('validation', 'Compare price remaining, original 80 before discounts 12 and 7.', 'source-2'))
        self.assertFalse(index.match('train', 'Compare price remaining, original 80 before discounts 12 and 7.', 'source-2'))
        self.assertFalse(index.match('test', 'Draw a different experiment about pencil color.', 'source-3'))

    def test_final_holdout_pins_code_reference(self):
        cases = generate_cases()
        self.assertEqual(len(cases), 32)
        stride = cases['tutor-final-stride-index-filter']
        self.assertEqual(stride['check']['answer'], [11, 15])
        self.assertIn('[11, 15]', stride['reference'])
        self.assertTrue(code_oracle('edge-zero'))
        self.assertFalse(code_oracle('untrusted'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'holdout.jsonl'
            raw = ''.join(json.dumps(case, ensure_ascii=False) + '\n' for case in cases.values())
            path.write_text(raw, encoding='utf-8')
            self.assertEqual(load_cases(path), cases)
            path.write_text(raw.replace('[11, 15]', '[11, 14]', 1), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'oracle'):
                load_cases(path)


if __name__ == '__main__':
    unittest.main()
