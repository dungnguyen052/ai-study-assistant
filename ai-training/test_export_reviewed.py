import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dataset
import export_reviewed
from test_dataset import example, write_jsonl

PROVENANCE = 'Bài tập gốc do AI hỗ trợ. Kịch bản hư cấu.'
DRAFT_PERMISSION = f'DRAFT | {PROVENANCE} Chờ nhóm duyệt nội dung và quyền sử dụng.'
DRAFT_LICENSE = 'Chưa gán giấy phép riêng · chờ nhóm duyệt'
EVIDENCE = 'https://docs.python.org/3.12/license.html'


def draft_record(index):
    return example(index, topic=f'Toán · Chủ đề {index}', source_permission=DRAFT_PERMISSION, license=DRAFT_LICENSE)


def review_record(record):
    subject, _, topic = record['topic'].partition(' · ')
    messages = [message['content'] for message in record['messages']]
    system, user_1, assistant_1, user_2, assistant_2 = (messages + ['', ''])[:5]
    return {
        'id': record['id'], 'subject': subject, 'topic': topic, 'task_type': record['task_type'],
        'source_group': record['source_group'], 'source_permission': record['source_permission'], 'license': record['license'],
        'system': system, 'user_1': user_1, 'assistant_1': assistant_1, 'user_2': user_2, 'assistant_2': assistant_2,
        'review_status': 'APPROVED', 'content_review': 'APPROVED', 'language_review': 'APPROVED', 'rights_review': 'APPROVED',
        'content_reviewer': 'Content Reviewer', 'language_reviewer': 'Language Reviewer', 'rights_reviewer': 'Rights Reviewer',
        'rights_license': 'Python Software Foundation License Version 2', 'rights_evidence': EVIDENCE,
    }


class ReviewedExportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='study-reviewed-fixture-')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.draft = self.folder / 'draft.jsonl'
        self.review = self.folder / 'reviews.csv'
        self.output = self.folder / 'approved.jsonl'
        self.records = [draft_record(index) for index in range(3)]
        self.rows = [review_record(record) for record in self.records]
        write_jsonl(self.draft, self.records)

    def write_reviews(self, rows, columns=None):
        with self.review.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=columns or sorted({field for row in rows for field in row}))
            writer.writeheader()
            writer.writerows(rows)

    def run_export(self, rows=None):
        self.write_reviews(self.rows if rows is None else rows)
        return export_reviewed.export_reviewed(self.draft, self.review, self.output)

    def solo_rows(self, reviewer='Solo Fixture Reviewer'):
        return [{**{field: value for field, value in row.items() if field not in export_reviewed.REVIEWER_FIELDS}, 'reviewer': reviewer}
                for row in self.rows]

    def test_approved_export_preserves_origin_and_messages_without_reviewers(self):
        self.records[1]['messages'].extend([
            {'role': 'user', 'content': 'Em kiểm tra lại chiều tác dụng bằng cách nào?'},
            {'role': 'assistant', 'content': 'Vẽ một mũi tên riêng cho mỗi lực và đặt chúng cạnh vật.'},
        ])
        write_jsonl(self.draft, self.records)
        self.rows[1] = review_record(self.records[1])
        document = self.folder / 'rights.txt'
        document.write_text('R-AUTHOR-2026 sử dụng theo giấy phép nội bộ.', encoding='utf-8')
        self.rows[1].update(rights_license='LicenseRef-Internal-Course-Materials', rights_evidence='internal:rights.txt#R-AUTHOR-2026')

        self.assertEqual(self.run_export(list(reversed(self.rows))), 3)
        verified, issues = dataset.read_records([self.output])
        self.assertEqual(issues, [])
        self.assertEqual(dataset.dataset_issues(verified), [])
        self.assertEqual(sum(map(len, dataset.split_records(verified, (0.8, 0.1, 0.1), 42))), 3)
        for index, record in enumerate(verified):
            expected = self.records[index]
            self.assertEqual(set(record.data), set(expected))
            self.assertEqual(record.data['messages'], expected['messages'])
            self.assertEqual(record.data['source_group'], expected['source_group'])
            self.assertIn(PROVENANCE, record.data['source_permission'])
            self.assertIn(self.rows[index]['rights_evidence'], record.data['source_permission'])
            self.assertEqual(record.data['license'], self.rows[index]['rights_license'])
        payload = self.output.read_text(encoding='utf-8')
        self.assertNotIn('Content Reviewer', payload)
        self.assertNotIn('Chờ nhóm duyệt', payload)
        self.assertIn('APPROVED | ', payload)
        self.assertEqual([json.loads(line) for line in self.draft.read_text(encoding='utf-8').splitlines()], self.records)

    def test_csv_newlines_may_differ_but_other_approval_text_is_exact(self):
        self.records[0]['messages'][1]['content'] += '\nGhi thêm bằng một câu.'
        write_jsonl(self.draft, self.records)
        self.rows[0] = review_record(self.records[0])
        self.rows[0]['user_1'] = self.rows[0]['user_1'].replace('\n', '\r\n')
        self.assertEqual(self.run_export(), 3)
        records, _ = dataset.read_records([self.output])
        self.assertEqual(records[0].data['messages'], self.records[0]['messages'])

    def test_mismatched_approved_source_or_text_requires_another_review(self):
        for field in ('source_group', 'source_permission', 'license', 'subject', 'topic', 'system', 'user_1', 'assistant_1'):
            rows = [self.rows[0], self.rows[1], {**self.rows[2], field: self.rows[2][field] + ' '}]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'không khớp'):
                self.run_export(rows)
            self.assertFalse(self.output.exists())

    def test_rejects_missing_extra_and_duplicate_ids(self):
        variants = (self.rows[:-1], [*self.rows, {**self.rows[-1], 'id': 'different-record'}], [*self.rows, self.rows[-1]])
        for rows in variants:
            with self.subTest(rows=len(rows)), self.assertRaisesRegex(ValueError, 'ID'):
                self.run_export(rows)
            self.assertFalse(self.output.exists())

    def test_all_four_statuses_are_required_before_any_output(self):
        solo = self.solo_rows()
        for field in export_reviewed.STATUS_FIELDS:
            for value in ('', 'PENDING'):
                rows = [solo[0], solo[1], {**solo[2], field: value}]
                with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, 'APPROVED'):
                    self.run_export(rows)
                self.assertFalse(self.output.exists())

    def test_legacy_reviewer_fields_cannot_be_blank_or_placeholder(self):
        for invalid in ('  ', 'PENDING', 'Tên người duyệt'):
            self.rows[0]['rights_reviewer'] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'người duyệt theo tiêu chí'):
                self.run_export()
            self.assertFalse(self.output.exists())

    def test_solo_identity_is_sufficient_and_not_exported(self):
        self.assertEqual(self.run_export(self.solo_rows()), 3)
        records, issues = dataset.read_records([self.output])
        self.assertEqual(issues, [])
        self.assertEqual(len(records), 3)
        self.assertNotIn('Solo Fixture Reviewer', self.output.read_text(encoding='utf-8'))

    def test_solo_column_cannot_be_blank_or_placeholder(self):
        for invalid in ('', ' APPROVED ', 'N/A', 'Your name', 'Tên người duyệt'):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'reviewer'):
                self.run_export(self.solo_rows(invalid))
            self.assertFalse(self.output.exists())

    def test_legacy_fields_can_repeat_the_same_identity(self):
        rows = [{**row, **dict.fromkeys(export_reviewed.REVIEWER_FIELDS, 'Solo Fixture Reviewer')} for row in self.rows]
        self.assertEqual(self.run_export(rows), 3)

    def test_mixed_columns_accept_same_identity_or_blank_solo_with_full_legacy(self):
        rows = [
            {**self.rows[0], **dict.fromkeys(export_reviewed.REVIEWER_FIELDS, ' SOLO   FIXTURE REVIEWER '), 'reviewer': 'Solo Fixture Reviewer'},
            {**self.rows[1], 'reviewer': ''},
            {**self.rows[2], **dict.fromkeys(export_reviewed.REVIEWER_FIELDS, ''), 'reviewer': 'Solo Fixture Reviewer'},
        ]
        self.assertEqual(self.run_export(rows), 3)

    def test_mixed_columns_reject_conflicts_and_partial_legacy_header(self):
        conflicting = [{**row, 'reviewer': 'Solo Fixture Reviewer'} for row in self.rows]
        with self.assertRaisesRegex(ValueError, 'danh tính mâu thuẫn'):
            self.run_export(conflicting)
        self.assertFalse(self.output.exists())

        partial = [{**row, 'content_reviewer': row['reviewer']} for row in self.solo_rows()]
        with self.assertRaisesRegex(ValueError, 'cột kiểm duyệt'):
            self.run_export(partial)
        self.assertFalse(self.output.exists())

    def test_solo_still_requires_concrete_rights_evidence(self):
        rows = self.solo_rows()
        rows[-1]['rights_evidence'] = ''
        with self.assertRaisesRegex(ValueError, 'bằng chứng'):
            self.run_export(rows)
        self.assertFalse(self.output.exists())

    def test_rights_license_cannot_be_a_placeholder_or_absent(self):
        for value in ('', 'APPROVED', 'unknown', DRAFT_LICENSE, 'no license', 'Unlicensed', 'Không có giấy phép'):
            self.rows[0]['rights_license'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'thiếu giấy phép'):
                self.run_export()
            self.assertFalse(self.output.exists())

    def test_evidence_requires_real_locator_or_local_documented_marker(self):
        (self.folder / 'valid.txt').write_text('REC-EXISTS', encoding='utf-8')
        for value in (
            'APPROVED', 'https://example.com/a-rights-policy', 'https://docs.python.org', 'http://docs.python.org/license.html',
            'https://docs.python.org/license.html?access_token=placeholder', 'internal:valid.txt#REC-MISSING',
            'internal:../valid.txt#REC-EXISTS', 'internal:nonexistent.txt#REC-EXISTS',
        ):
            self.rows[0]['rights_evidence'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'bằng chứng|URL HTTPS'):
                self.run_export()
            self.assertFalse(self.output.exists())

    def test_cli_fails_missing_approval_headers_without_writing(self):
        columns = set(self.rows[0]) - {'rights_review'}
        self.write_reviews([{key: row[key] for key in columns} for row in self.rows], sorted(columns))
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            status = export_reviewed.main(['--draft', str(self.draft), '--review', str(self.review), '--output', str(self.output)])
        self.assertEqual(status, 1)
        self.assertIn('cột kiểm duyệt', errors.getvalue())
        self.assertFalse(self.output.exists())

    def test_export_refuses_existing_files_and_repository_paths(self):
        self.assertEqual(self.run_export(), 3)
        original = self.output.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Không ghi đè'):
            self.run_export()
        self.assertEqual(self.output.read_bytes(), original)
        inside = Path(export_reviewed.__file__).parent / 'would-be-approved-output.jsonl'
        with self.assertRaisesRegex(ValueError, 'ngoài repository'):
            export_reviewed.export_reviewed(self.draft, self.review, inside)
        self.assertFalse(inside.exists())

    def test_failed_write_keeps_approved_destination_absent_and_cleans_stage(self):
        with patch.object(export_reviewed.os, 'fsync', side_effect=OSError), self.assertRaises(OSError):
            self.run_export()
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.folder.glob('.review-export-*')), [])

    def test_split_refuses_draft_pending_or_unassigned_and_validation_still_accepts_structure(self):
        variants = (
            self.records[0],
            {**self.records[0], 'source_permission': 'PENDING', 'license': 'CC0-1.0'},
            {**self.records[0], 'source_permission': 'Bài tập nguyên gốc', 'license': 'Unassigned'},
        )
        output = self.folder / 'splits'
        for row in variants:
            write_jsonl(self.draft, [row, *self.records[1:]])
            valid_stream = io.StringIO()
            with contextlib.redirect_stdout(valid_stream):
                self.assertEqual(dataset.main(['validate', str(self.draft)]), 0)
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                self.assertEqual(dataset.main(['split', str(self.draft), '--output-dir', str(output)]), 1)
            self.assertIn('Không thể chia tập', errors.getvalue())
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
