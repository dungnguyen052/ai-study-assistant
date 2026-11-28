"""Verify the Repair v2 AI review against both published source artifacts."""

import csv
import io
import json
import re
import zipfile
from fractions import Fraction

from dataset import SPLITS, invalid_constant, unique_object
from train_sft import digest_bytes, json_bytes
from training_repair_data import read_package, rows_from

REVIEW_SHA256 = '1007daa8947b3ea909d77d490c751cc8d89eaa051610b21c705b3ecea159a800'
SOURCE_SHA256 = '8193b0a91dc6242e4aad4e45a472c377216ddbe2995fe814d242de1425fe66f3'
FOCUSED_CSV = 'AIStudy_RepairV2_KiemDuyetAI_41.csv'
FULL_CSV = 'AIStudy_RepairV2_KiemDuyetAI_Full521.csv'
PATCH_JSON = 'AIStudy_RepairV2_4_BanSua_DaKiemTra.json'
CONCLUSION_MD = 'AIStudy_RepairV2_KetLuan_KiemDuyetAI.md'
EXPECTED_MEMBERS = {FOCUSED_CSV, FULL_CSV, PATCH_JSON, CONCLUSION_MD}
CONTENT_FIELDS = ('user_turns', 'assistant_turns', 'source_answer')
INDOOR_ID = 'repair-v2-derived-indoor-scales-alignment'
PATCH_FIELDS = {
    INDOOR_ID: CONTENT_FIELDS,
    'repair-v2-derived-language-club-certification': ('assistant_turns',),
    'repair-v2-derived-observatory-travel-cost': ('assistant_turns',),
    'repair-v2-derived-ratio-parts-versus-total': ('assistant_turns',),
}
HUMAN_FIELDS = ('reviewer_decision', 'reviewer', 'reviewed_at', 'reviewer_notes')
AI_COLUMNS = (
    'ai_review_type', 'ai_reviewer', 'ai_review_date', 'ai_original_decision', 'ai_final_content_decision',
    'ai_review_notes', 'ai_checked_user_turns', 'ai_checked_assistant_turns', 'ai_checked_source_answer',
    'ai_changed_fields', 'ai_needs_fixture_rebuild', 'ai_human_approval_status',
)
ORIGINAL_COLUMNS = (
    'priority', 'id', 'status', 'selected_split', 'language', 'task_type', 'source', 'source_group', 'license',
    'source_permission', 'source_locator', *CONTENT_FIELDS, 'issue_category', 'evidence', 'proposed_fix',
    *HUMAN_FIELDS,
)
AI_REVIEW_TYPE = 'AI_CONTENT_REVIEW'
AI_ONLY_APPROVAL = 'AI_CONTENT_REVIEW_ONLY_NOT_HUMAN'
NOT_ATTESTED = 'NOT_ATTESTED_BY_HUMAN'
CONTENT_PASS = 'CONTENT_PASS_AS_IS'
CONTENT_REVISED = 'CONTENT_PASS_AFTER_STATED_REVISION'


def read_csv(blob, expected_fields, expected_count, label):
    reader = csv.DictReader(io.StringIO(blob.decode('utf-8-sig'), newline=''), strict=True)
    if reader.fieldnames != list(expected_fields):
        raise ValueError(f'{label}: cấu trúc cột không khớp bản kiểm duyệt.')
    rows = {}
    for row in reader:
        if None in row or None in row.values() or not row['id'] or row['id'] in rows:
            raise ValueError(f'{label}: dòng thiếu trường hoặc ID trùng.')
        rows[row['id']] = row
    if len(rows) != expected_count:
        raise ValueError(f'{label}: dự kiến {expected_count} dòng, nhận {len(rows)}.')
    return rows


def read_review_zip(blob):
    if digest_bytes(blob) != REVIEW_SHA256:
        raise ValueError('Checksum gói kiểm duyệt AI không khớp bản được cung cấp.')
    with zipfile.ZipFile(io.BytesIO(blob)) as package:
        entries = package.infolist()
        if ({entry.filename for entry in entries} != EXPECTED_MEMBERS or len(entries) != len(EXPECTED_MEMBERS)
                or sum(entry.file_size for entry in entries) > 2_000_000):
            raise ValueError('Thành phần gói kiểm duyệt AI không đúng dự kiến.')
        return {entry.filename: package.read(entry) for entry in entries}


def turn_projection(row):
    return {
        f'{role}_turns': '\n\n'.join(
            f'{index}. {content}' for index, content in enumerate(
                (turn['content'] for turn in row['messages'] if turn['role'] == role), 1
            )
        )
        for role in ('user', 'assistant')
    }


def read_patches(metadata):
    result = {}
    for patch in metadata['patches']:
        ident = patch['id']
        if ident not in PATCH_FIELDS or ident in result:
            raise ValueError(f'{ident}: ID patch không hợp lệ hoặc trùng.')
        before, after = patch['original'], patch['reviewed_content']
        if (set(before) != set(CONTENT_FIELDS) or set(after) != set(CONTENT_FIELDS)
                or any(not isinstance(value, str) for value in (*before.values(), *after.values()))
                or tuple(patch['changed_fields']) != PATCH_FIELDS[ident]
                or tuple(key for key in CONTENT_FIELDS if before[key] != after[key]) != PATCH_FIELDS[ident]
                or patch['requires_rebuild_of_source_fixture_and_manifest'] is not True
                or patch['approval_kind'] != AI_ONLY_APPROVAL or not patch['reason'].strip()):
            raise ValueError(f'{ident}: nội dung patch hoặc phạm vi sửa không hợp lệ.')
        result[ident] = patch
    if result.keys() != PATCH_FIELDS.keys():
        raise ValueError('Gói kiểm duyệt phải có đúng bốn patch đã nêu.')
    return result


def check_reviewed_row(row, original, source_row, locator, patch, review_date):
    ident = row['id']
    checked = {field: row['ai_checked_' + field] for field in CONTENT_FIELDS}
    content = {field: original[field] for field in CONTENT_FIELDS}
    csv_locator = json.loads(original['source_locator'], object_pairs_hook=unique_object)
    if (turn_projection(source_row) != {key: content[key] for key in ('user_turns', 'assistant_turns')}
            or locator['record_sha256'] != digest_bytes(json_bytes(source_row))
            or any(csv_locator.get(key) != locator[key]
                   for key in ('record_sha256', 'rule', 'revision', 'source_locator'))
            or any(original[key] != source_row[key] for key in ('source_group', 'source_permission', 'license', 'task_type'))
            or original['selected_split'] != locator['split'] or original['source'] != locator['source']
            or original['language'] != locator['language']):
        raise ValueError(f'{ident}: nội dung gốc hoặc provenance khác dataset đã công bố.')
    if (row['ai_review_type'] != AI_REVIEW_TYPE or not row['ai_reviewer'].strip()
            or row['ai_review_date'] != review_date or not row['ai_review_notes'].strip()
            or row['ai_human_approval_status'] != NOT_ATTESTED or any(row[key] for key in HUMAN_FIELDS)):
        raise ValueError(f'{ident}: metadata AI review hoặc thông tin phê duyệt không hợp lệ.')
    if patch:
        if (patch['split'] != original['selected_split'] or patch['original'] != content
                or patch['reviewed_content'] != checked or row['ai_original_decision'] != 'REVISE'
                or row['ai_final_content_decision'] != CONTENT_REVISED or row['ai_needs_fixture_rebuild'] != 'YES'
                or row['ai_changed_fields'] != ','.join(patch['changed_fields'])):
            raise ValueError(f'{ident}: patch xung đột với bản gốc hoặc kết luận kiểm duyệt.')
    elif (checked != content or row['ai_original_decision'] != 'APPROVE'
          or row['ai_final_content_decision'] != CONTENT_PASS
          or row['ai_needs_fixture_rebuild'] != 'NO' or row['ai_changed_fields']):
        raise ValueError(f'{ident}: mẫu CONTENT_PASS_AS_IS đã bị thay đổi.')


def load_ai_review(bundle_path, source_zip, source_csv):
    """Return validated review receipts and the exact immutable split members."""
    review_blob = bundle_path.read_bytes()
    review = read_review_zip(review_blob)
    source_blob = source_zip.read_bytes()
    if digest_bytes(source_blob) != SOURCE_SHA256:
        raise ValueError('Checksum Repair v2 nguồn không khớp bản lịch sử.')
    source_manifest, payload = read_package(io.BytesIO(source_blob))
    metadata = json.loads(review[PATCH_JSON].decode('utf-8-sig'), object_pairs_hook=unique_object,
                          parse_constant=invalid_constant)
    conclusion = review[CONCLUSION_MD].decode('utf-8-sig')
    if metadata['reviewer'] != 'ChatGPT (AI-only)' or metadata['date'] != '2026-11-27' or not conclusion.strip():
        raise ValueError('Thiếu thông tin tác giả AI hoặc kết luận kiểm duyệt.')
    original_blob = source_csv.read_bytes()
    original_hash = digest_bytes(original_blob)
    if metadata['original_csv_sha256'] != original_hash or source_manifest['review_csv'] != {
        'sha256': original_hash, 'count': 521,
    }:
        raise ValueError('Checksum CSV gốc không khớp metadata gói kiểm duyệt và dataset.')

    originals = read_csv(original_blob, ORIGINAL_COLUMNS, 521, 'CSV gốc')
    focused = read_csv(review[FOCUSED_CSV], (*ORIGINAL_COLUMNS, *AI_COLUMNS), 41, 'CSV 41')
    full = read_csv(review[FULL_CSV], (*ORIGINAL_COLUMNS, *AI_COLUMNS), 521, 'CSV 521')
    selected = {key for key, row in originals.items() if row['status'] == 'REVIEW_REQUIRED' and row['selected_split']}
    if (selected != focused.keys() or originals.keys() != full.keys()
            or selected != set(source_manifest['pedagogy_review_required_ids'])
            or any(focused[key] != full[key] for key in selected)):
        raise ValueError('Phạm vi ID giữa CSV gốc, CSV 41, CSV 521 và dataset không khớp.')
    for key, row in full.items():
        if any(row[field] != originals[key][field] for field in ORIGINAL_COLUMNS):
            raise ValueError(f'{key}: CSV 521 đã đổi trường gốc.')
        if key not in selected and any(row[field] for field in AI_COLUMNS):
            raise ValueError(f'{key}: có metadata AI ngoài 41 mẫu được kiểm duyệt.')

    splits = {split: rows_from(payload[split + '.jsonl']) for split in SPLITS}
    records = {}
    for split, rows in splits.items():
        for row in rows:
            ident = row['id']
            if ident in records or source_manifest['records'][ident]['split'] != split:
                raise ValueError(f'{ident}: ID hoặc split của dataset nguồn không hợp lệ.')
            records[ident] = row
    patches = read_patches(metadata)
    for ident, row in focused.items():
        check_reviewed_row(row, originals[ident], records[ident], source_manifest['records'][ident],
                           patches.get(ident), metadata['date'])

    return {'rows': focused, 'patches': patches, 'source_manifest': source_manifest, 'source_splits': splits,
            'receipt': {'kind': AI_REVIEW_TYPE, 'reviewer': metadata['reviewer'], 'review_date': metadata['date'],
                        'bundle_sha256': digest_bytes(review_blob), 'source_archive_sha256': SOURCE_SHA256,
                        'source_csv_sha256': original_hash, 'members_sha256': {
                            member: digest_bytes(data) for member, data in review.items()},
                        'reviewed_count': len(focused), 'as_is_count': len(focused) - len(patches),
                        'patch_count': len(patches), 'human_approval': NOT_ATTESTED}}


def verify_fixture_review(review, source_record, row, locator, case):
    """Compare re-generated fixture content with the verified original and proposal."""
    ident = row['id']
    prior = review['rows'][ident]
    if source_record['id'] != ident or locator['record_sha256'] != digest_bytes(json_bytes(row)):
        raise ValueError(f'{ident}: bản dựng không khớp ID hoặc fingerprint.')
    if (case['messages'] != row['messages'][:-1] or case['reference'] != row['messages'][-1]['content']
            or case['source']['record_id'] != ident):
        raise ValueError(f'{ident}: nội dung tình huống và oracle không khớp bản dựng.')
    if row['messages'][0] != source_record['messages'][0] or any(
        row[key] != source_record[key] for key in source_record if key != 'messages'
    ):
        raise ValueError(f'{ident}: có thay đổi ngoài nội dung kiểm duyệt.')
    expected = {field: prior['ai_checked_' + field] for field in CONTENT_FIELDS}
    answer = case['check']['answer']
    if isinstance(answer, Fraction):
        answer = str(answer)
    actual = {**turn_projection(row), 'source_answer': answer if isinstance(answer, str) else json.dumps(answer)}
    if ident == INDOOR_ID:
        prompt = row['messages'][1]['content']
        citation = re.fullmatch(r'\[V2DOC-([A-F0-9]{12})\] (.+)', prompt.split('\n\n', 1)[0])
        if not citation:
            raise ValueError(f'{ident}: thiếu trích dẫn gắn với dữ kiện đã sửa.')
        digest = digest_bytes(citation[2].encode())
        if (locator['document_sha256'] != digest or locator['reference_id'] != digest[:12].upper()
                or citation[1] != locator['reference_id'] or case['check']['source_id'] != f'[V2DOC-{citation[1]}]'
                or case['check']['source_text'] != citation[2]):
            raise ValueError(f'{ident}: checksum, mã nguồn hoặc oracle không khớp dữ kiện đã sửa.')
        old = review['source_manifest']['records'][ident]['reference_id']
        if old == citation[1]:
            raise ValueError(f'{ident}: mã trích dẫn chưa được cập nhật.')
        for field in ('user_turns', 'assistant_turns'):
            expected[field] = expected[field].replace(f'[V2DOC-{old}]', f'[V2DOC-{citation[1]}]')
    if expected != actual or (ident not in review['patches'] and row != source_record):
        raise ValueError(f'{ident}: bản dựng lệch nội dung do AI kiểm tra.')
