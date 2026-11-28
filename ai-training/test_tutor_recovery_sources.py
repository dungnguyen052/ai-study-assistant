import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from curate_pilot import plain
from curate_v2 import LOCAL
from dataset import SPLITS
from final_dataset import QASC
from train_sft import digest_bytes
from training_repair_data import KNOWN_WRONG, emit
from tutor_recovery_sources import (
    GROUNDED_RECORDS,
    classify_review,
    ground_source,
    linear_value,
    record_hash,
    recover_rows,
    validation_case_for_recovered,
)


def record(ident, prompt, answer, task_type):
    return {'id': ident, 'task_type': task_type, 'topic': 'science', 'source_group': 'fixture-family',
            'license': 'Project-original', 'source_permission': 'Project-authored test fixture',
            'messages': [{'role': 'system', 'content': 'Bạn là trợ giảng.'}, {'role': 'user', 'content': prompt},
                         {'role': 'assistant', 'content': answer}]}


class RecoverySourcesTests(unittest.TestCase):
    def test_provenance_must_match_before_recovery(self):
        row = record('fixture', 'Ask a question.', 'Respond.', 'step_by_step')
        locator = {'source': LOCAL, 'source_group': row['source_group'], 'language': 'en', 'split': 'train'}
        manifest = {'records': {'fixture': locator}, 'sources': {LOCAL: {'license': 'Project-original'}}}
        payload = {split + '.jsonl': emit([row] if split == 'train' else []) for split in SPLITS}
        queue = {'id': 'fixture', 'source': LOCAL, 'source_group': row['source_group'], 'old_split': 'train',
                 'original_record_sha256': 'f' * 64}
        with self.assertRaisesRegex(ValueError, 'provenance mismatch'):
            recover_rows(manifest, payload, [queue])

    def test_grounded_arithmetic_and_citation(self):
        ident = 'v2-rule-fictional-light-log-vi-02'
        document = 'Đèn đo 14 lux trước màng và 9 lux sau màng.'
        row = record(ident, document + '\n\nChỉ dùng đoạn gốc.\nSố đo giảm bao nhiêu lux?',
                     'Mức giảm là 14 − 9 = 5 lux.', 'grounded_qa')
        locator = {'source': LOCAL, 'language': 'vi', 'rule': 'fictional-light-log', 'subject': 'science'}
        with patch.dict(GROUNDED_RECORDS, {ident: record_hash(row)}):
            recovered, capabilities, evidence = ground_source(row, locator)
            case = validation_case_for_recovered(recovered, {**locator, 'recovery_oracle': evidence})
        citation = f'[V2DOC-{evidence["reference_id"]}]'
        self.assertIn(citation + ' ' + document, recovered['messages'][1]['content'])
        self.assertIn(citation, recovered['messages'][2]['content'])
        self.assertEqual(capabilities, {'grounded_answer'})
        self.assertEqual(case['check']['answer'], 5)
        self.assertEqual(case['check']['source_text'], document)
        self.assertNotIn(citation, row['messages'][2]['content'])
        wrong = deepcopy(row)
        wrong['messages'][2]['content'] = 'Mức giảm là 14 − 9 = 6 lux.'
        with patch.dict(GROUNDED_RECORDS, {ident: record_hash(wrong)}), self.assertRaisesRegex(ValueError, 'arithmetic conflict'):
            ground_source(wrong, locator)

    def test_exact_answer_key_does_not_certify_qasc_inference(self):
        facts = ['Marker triangles use spot markings.', 'The exhibit has markers.']
        prompt = f'Fact 1: {facts[0]}\nFact 2: {facts[1]}\n\n0. spot markings\n1. plaid markings'
        answer = json.dumps({'correct_option_index': 0, 'explanation':
                             ' '.join(facts) + ' Therefore the exhibit is spotted. The supported option is spot markings.'})
        locator = {'source': QASC, 'correct_option_index': 0, 'source_answer_key': 'A',
                   'source_facts': [digest_bytes(plain(fact).encode()) for fact in facts]}
        verdict = classify_review(record('qasc-fixture', prompt, answer, 'practice'), locator, {'reason': 'review'})
        self.assertEqual(verdict[:3], ('REVIEW_REQUIRED', 'format_error', 'spot markings'))
        self.assertIn('inference_from_facts_unverified', verdict[-1])
        self.assertIn('two_field_record_is_not_practice', verdict[-1])
        wrong = record('qasc-fixture', prompt, answer.replace('"correct_option_index": 0', '"correct_option_index": 1'), 'practice')
        self.assertEqual(classify_review(wrong, locator, {'reason': 'review'})[:3],
                         ('REVIEW_REQUIRED', 'answer_error', 'spot markings'))

    def test_known_wrong_cannot_be_reviewed_as_eligible(self):
        ident = next(iter(KNOWN_WRONG))
        result = classify_review({'id': ident}, {'source': 'eth-nlped/mathdial'}, {'reason': 'review'})
        self.assertEqual(result[:2], ('REJECTED', 'reasoning_error'))

    def test_linear_step_uses_rational_substitution_and_rejects_other_syntax(self):
        self.assertEqual(linear_value('2x+5 = 3x-1', 6), 0)
        self.assertNotEqual(linear_value('2x+5 = 3x-1', 5), 0)
        with self.assertRaisesRegex(ValueError, 'unsupported linear equation'):
            linear_value('2x**2 = 5', 6)


if __name__ == '__main__':
    unittest.main()
