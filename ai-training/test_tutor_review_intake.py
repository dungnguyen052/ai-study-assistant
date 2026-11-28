import copy
import json
import unittest

from train_sft import digest_bytes, json_bytes
from tutor_review_intake import (
    AI_ONLY_APPROVAL,
    CONTENT_FIELDS,
    INDOOR_ID,
    NOT_ATTESTED,
    PATCH_FIELDS,
    check_reviewed_row,
    read_csv,
    read_patches,
    read_review_zip,
    turn_projection,
    verify_fixture_review,
)


def fixture(ident, prompt, reply):
    return {
        'id': ident, 'messages': [
            {'role': 'system', 'content': 'Chỉ dùng nguồn.'},
            {'role': 'user', 'content': prompt}, {'role': 'assistant', 'content': reply},
        ],
        'source_group': ident, 'source_permission': 'Fixture', 'license': 'Project-original',
        'task_type': 'grounded_qa',
    }


class ReviewIntakeTests(unittest.TestCase):
    def test_review_archive_digest_and_malformed_csv_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            read_review_zip(b'tampered review')
        with self.assertRaisesRegex(ValueError, 'ID trùng'):
            read_csv(b'id,text\na,old\na,new\n', ('id', 'text'), 2, 'Fixture')
        with self.assertRaisesRegex(ValueError, 'thiếu trường'):
            read_csv(b'id,text\na\n', ('id', 'text'), 1, 'Fixture')

    def test_patch_allowlist_must_match_actual_changes(self):
        patches = []
        for ident, changed_fields in PATCH_FIELDS.items():
            original = dict.fromkeys(CONTENT_FIELDS, 'original')
            reviewed = {field: 'revised' if field in changed_fields else value for field, value in original.items()}
            patches.append({
                'id': ident, 'original': original, 'reviewed_content': reviewed,
                'changed_fields': list(changed_fields), 'requires_rebuild_of_source_fixture_and_manifest': True,
                'approval_kind': AI_ONLY_APPROVAL, 'reason': 'Correct the wording.',
            })
        self.assertEqual(read_patches({'patches': patches}).keys(), PATCH_FIELDS.keys())
        unauthorised = copy.deepcopy(patches)
        unauthorised[-1]['reviewed_content']['source_answer'] = 'different answer'
        with self.assertRaisesRegex(ValueError, 'phạm vi sửa'):
            read_patches({'patches': unauthorised})

    def test_as_is_must_match_source_text_and_cannot_claim_human_review(self):
        source = fixture('case', 'Câu hỏi cũ?', 'Nội dung gốc.')
        locator = {'source': 'project', 'language': 'vi', 'split': 'train', 'rule': 'case',
                   'revision': 'v1', 'source_locator': 'fixture#case', 'record_sha256': digest_bytes(json_bytes(source))}
        original = {**turn_projection(source), 'id': source['id'], 'source_answer': 'gold',
                    'task_type': source['task_type'], 'source_group': source['source_group'],
                    'source_permission': source['source_permission'], 'license': source['license'],
                    'source': locator['source'], 'selected_split': locator['split'], 'language': locator['language'],
                    'source_locator': json.dumps(locator)}
        reviewed = {**original, 'ai_review_type': 'AI_CONTENT_REVIEW', 'ai_reviewer': 'ChatGPT AI',
                    'ai_review_date': '2026-11-27', 'ai_review_notes': 'As is',
                    'ai_human_approval_status': NOT_ATTESTED, 'ai_original_decision': 'APPROVE',
                    'ai_final_content_decision': 'CONTENT_PASS_AS_IS', 'ai_needs_fixture_rebuild': 'NO',
                    'ai_changed_fields': '', 'reviewer_decision': '', 'reviewer': '', 'reviewed_at': '',
                    'reviewer_notes': '', **{f'ai_checked_{field}': original[field] for field in CONTENT_FIELDS}}
        check_reviewed_row(reviewed, original, source, locator, None, '2026-11-27')
        changed_review = {**reviewed, 'ai_checked_assistant_turns': '1. Đổi nội dung.'}
        with self.assertRaisesRegex(ValueError, 'CONTENT_PASS_AS_IS'):
            check_reviewed_row(changed_review, original, source, locator, None, '2026-11-27')
        with self.assertRaisesRegex(ValueError, 'phê duyệt'):
            check_reviewed_row({**reviewed, 'reviewer': 'Tên mới'}, original, source, locator, None, '2026-11-27')
        drifted_source = fixture('case', 'Câu hỏi khác?', 'Nội dung gốc.')
        with self.assertRaisesRegex(ValueError, 'provenance'):
            check_reviewed_row(reviewed, original, drifted_source, locator, None, '2026-11-27')

    def test_indoor_allows_only_deterministic_reference_rebase(self):
        doc = 'Dữ kiện đã sửa: vạch 0.'
        doc_hash = digest_bytes(doc.encode())
        reference = doc_hash[:12].upper()
        old_reference = '123456ABCDEF'
        citation, old_citation = f'[V2DOC-{reference}]', f'[V2DOC-{old_reference}]'
        source = fixture(INDOOR_ID, f'{old_citation} Dữ kiện gốc.\n\nHỏi giá trị?', old_citation + ' cũ.')
        row = fixture(INDOOR_ID, f'{citation} {doc}\n\nHỏi giá trị?', citation + ' vạch 0.')
        case = {'check': {'answer': 'vạch 0', 'source_id': citation, 'source_text': doc},
                'messages': row['messages'][:-1], 'reference': row['messages'][-1]['content'],
                'source': {'record_id': INDOOR_ID}}
        generated = turn_projection(row)
        review = {
            'rows': {INDOOR_ID: {
                **{f'ai_checked_{key}': value.replace(citation, old_citation) for key, value in generated.items()},
                'ai_checked_source_answer': 'vạch 0',
            }},
            'patches': {INDOOR_ID: {}},
            'source_manifest': {'records': {INDOOR_ID: {'reference_id': old_reference}}},
        }
        locator = {'record_sha256': digest_bytes(json_bytes(row)), 'document_sha256': doc_hash,
                   'reference_id': reference}
        for _ in range(2):
            verify_fixture_review(review, source, row, locator, case)
        stale = {**case, 'check': {**case['check'], 'source_text': 'Dữ kiện gốc.'}}
        with self.assertRaisesRegex(ValueError, 'oracle không khớp'):
            verify_fixture_review(review, source, row, locator, stale)
        wrong = {**case, 'check': {**case['check'], 'answer': 'giá trị khác'}}
        with self.assertRaisesRegex(ValueError, 'lệch nội dung'):
            verify_fixture_review(review, source, row, locator, wrong)
