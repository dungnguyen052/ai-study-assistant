"""Export a new UTF-8 dataset only after all draft rows have matching approvals."""

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qsl, urlsplit

import dataset

RAW_FIELDS = ('id', 'subject', 'topic', 'task_type', 'source_group', 'source_permission', 'license',
              'system', 'user_1', 'assistant_1', 'user_2', 'assistant_2')
STATUS_FIELDS = ('review_status', 'content_review', 'language_review', 'rights_review')
SOLO_REVIEWER = 'reviewer'
REVIEWER_FIELDS = ('content_reviewer', 'language_reviewer', 'rights_reviewer')
RIGHTS_FIELDS = ('rights_license', 'rights_evidence')
REQUIRED_FIELDS = {*RAW_FIELDS, *STATUS_FIELDS, *RIGHTS_FIELDS}
DRAFT_PREFIX = re.compile(r'^\s*draft\s*\|\s*', re.IGNORECASE)
PENDING_SUFFIX = re.compile(r'(?:^|\s+)Chờ nhóm duyệt nội dung và quyền sử dụng\.?\s*$', re.IGNORECASE)
PLACEHOLDERS = {'approved', 'ok', 'yes', 'no', 'license', 'evidence', 'reviewer', 'placeholder', 'todo', 'duyệt', 'đồng ý'}
REVIEWER_PLACEHOLDERS = {'your name', 'me', 'tên của bạn', 'tên người duyệt', 'người duyệt', 'tôi'}
HOST_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
RESERVED_HOSTS = ('example.com', 'example.net', 'example.org', 'example', 'localhost', 'invalid', 'test', 'local', 'internal', 'onion')
REFERENCE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z')
MAX_INTERNAL_BYTES = 1024 * 1024


def specified(value):
    return (dataset.valid_text(value) and dataset.normalize(value) not in PLACEHOLDERS
            and not dataset.pending_metadata(value))


def lf(value):
    return value.replace('\r\n', '\n').replace('\r', '\n')


def read_reviews(path):
    rows = {}
    seen_ids = set()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        columns = reader.fieldnames or []
        column_names = set(columns)
        legacy = column_names.intersection(REVIEWER_FIELDS)
        complete_legacy = len(legacy) == len(REVIEWER_FIELDS)
        if (not REQUIRED_FIELDS <= column_names or len(columns) != len(column_names)
                or (legacy and not complete_legacy) or (SOLO_REVIEWER not in column_names and not complete_legacy)):
            raise ValueError('CSV thiếu cột kiểm duyệt bắt buộc hoặc có tên cột trùng.')
        for row in reader:
            line = reader.line_num
            if None in row or any(value is None for value in row.values()) or not dataset.valid_text(row['id']):
                raise ValueError(f'CSV dòng {line} thiếu trường hoặc ID hợp lệ.')
            key = dataset.normalize(row['id'])
            if key in seen_ids:
                raise ValueError(f'CSV dòng {line} có ID trùng.')
            seen_ids.add(key)
            rows[row['id']] = (line, row)
    return rows


def matches_draft(record, row):
    for field in ('id', 'task_type', 'source_group', 'source_permission', 'license'):
        if lf(row[field]) != lf(record[field]):
            return False
    if lf(f"{row['subject']} · {row['topic']}") != lf(record['topic']):
        return False
    messages = [
        {'role': 'system', 'content': row['system']},
        {'role': 'user', 'content': row['user_1']},
        {'role': 'assistant', 'content': row['assistant_1']},
    ]
    if row['user_2'] or row['assistant_2']:
        messages.extend(({'role': 'user', 'content': row['user_2']}, {'role': 'assistant', 'content': row['assistant_2']}))
    return [(item['role'], lf(item['content'])) for item in record['messages']] == [
        (item['role'], lf(item['content'])) for item in messages
    ]


def https_evidence(value):
    if not value.casefold().startswith('https://') or any(char.isspace() or ord(char) < 32 or ord(char) == 127 or char == '\\' for char in value):
        return False
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ''
        labels = host.split('.')
        return (len(host) <= 253 and len(labels) >= 2 and labels[-1].isalpha()
                and all(HOST_LABEL.fullmatch(label) for label in labels)
                and not any(host == suffix or host.endswith('.' + suffix) for suffix in RESERVED_HOSTS)
                and parsed.username is None and parsed.password is None and parsed.port != 0
                and bool(parsed.path.strip('/'))
                and not any(key.casefold() in {'key', 'token', 'signature', 'password', 'secret', 'credential', 'auth',
                                               'access_token', 'refresh_token', 'jwt'}
                            for key, _ in parse_qsl(parsed.query)))
    except ValueError:
        return False


def internal_evidence(value, folder, cache):
    relative, separator, marker = value.removeprefix('internal:').partition('#')
    path = PurePosixPath(relative)
    if (not separator or not relative or path.is_absolute() or '..' in path.parts
            or any(char in relative for char in ('\\', ':', '\n', '\r'))
            or not REFERENCE_ID.fullmatch(marker) or not specified(marker)):
        return False
    try:
        target = folder.joinpath(*path.parts).resolve(strict=True)
        if not target.is_relative_to(folder) or not target.is_file():
            return False
        if target not in cache:
            with target.open('rb') as stream:
                contents = stream.read(MAX_INTERNAL_BYTES + 1)
            cache[target] = contents.decode('utf-8-sig') if len(contents) <= MAX_INTERNAL_BYTES else ''
        return bool(re.search(r'(?<![\w.-])' + re.escape(marker) + r'(?![\w.-])', cache[target]))
    except (OSError, RuntimeError, UnicodeError, ValueError):
        return False


def specified_reviewer(value):
    return specified(value) and dataset.normalize(value) not in REVIEWER_PLACEHOLDERS


def validate_reviewers(row, location):
    solo = row.get(SOLO_REVIEWER, '').strip()
    legacy = [row[field].strip() for field in REVIEWER_FIELDS if field in row]
    if solo:
        if not specified_reviewer(solo):
            raise ValueError(f'{location} cần danh tính người duyệt cụ thể trong cột reviewer.')
        identity = dataset.normalize(solo)
        if any(name and (not specified_reviewer(name) or dataset.normalize(name) != identity) for name in legacy):
            raise ValueError(f'{location} có danh tính mâu thuẫn giữa reviewer và các cột người duyệt theo tiêu chí.')
    elif not legacy or not all(map(specified_reviewer, legacy)):
        raise ValueError(f'{location} cần điền reviewer hoặc danh tính cụ thể trong đủ ba cột người duyệt theo tiêu chí.')


def approved_record(record, row, line, review_folder, evidence_cache):
    data = record.data
    location = f'CSV dòng {line}'
    if not matches_draft(data, row):
        raise ValueError(f'{location} không khớp nguồn hoặc nội dung bản nháp cùng ID. Cần duyệt lại.')
    if any(dataset.normalize(row[field]) != 'approved' for field in STATUS_FIELDS):
        raise ValueError(f'{location} chưa đủ bốn trạng thái APPROVED.')
    validate_reviewers(row, location)

    license_name = row['rights_license'].strip()
    evidence = row['rights_evidence'].strip()
    if not specified(license_name) or dataset.pending_license(license_name) or not specified(evidence):
        raise ValueError(f'{location} thiếu giấy phép đã duyệt hoặc bằng chứng quyền sử dụng cụ thể.')
    evidence_valid = internal_evidence(evidence, review_folder, evidence_cache) if evidence.startswith('internal:') else https_evidence(evidence)
    if not evidence_valid:
        raise ValueError(f'{location} cần URL HTTPS cụ thể hoặc internal:tệp#MÃ có tài liệu đối chiếu.')

    provenance = PENDING_SUFFIX.sub('', DRAFT_PREFIX.sub('', data['source_permission'])).strip()
    if not specified(provenance):
        raise ValueError(f'{location} thiếu nguồn gốc cụ thể sau khi loại dòng trạng thái bản nháp.')
    exported = {**data, 'source_permission': f'APPROVED | {provenance} | Bằng chứng quyền: {evidence}', 'license': license_name}
    if dataset.record_error(exported) or dataset.pending_metadata(exported['source_permission']):
        raise ValueError(f'{location} tạo metadata đầu ra không hợp lệ.')
    return exported


def write_new_output(path, rows):
    if path.exists() or path.is_symlink():
        raise ValueError('Tệp JSONL đầu ra đã tồn tại. Không ghi đè.')
    path = dataset.output_outside_repository(path)
    staged = None
    try:
        with tempfile.NamedTemporaryFile(prefix='.review-export-', dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            for row in rows:
                stream.write((json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode())
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == 'nt':
            os.rename(staged, path)  # Windows rename refuses an existing destination.
        else:
            os.link(staged, path)  # Publish atomically without replacing another writer's output.
    except FileExistsError:
        raise ValueError('Tệp JSONL đầu ra đã tồn tại. Không ghi đè.') from None
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def export_reviewed(draft, review, output):
    records, issues = dataset.read_records([draft])
    issues.extend(dataset.dataset_issues(records))
    if issues:
        raise ValueError(f'Bản nháp không hợp lệ: {issues[0]}')
    rows = read_reviews(review)
    if set(rows) != {record.data['id'] for record in records}:
        raise ValueError('CSV phải có đúng một dòng cho từng ID bản nháp, không được thiếu hoặc dư ID.')
    review_folder = review.parent.resolve(strict=True)
    evidence_cache = {}
    approved = []
    for record in records:
        line, row = rows[record.data['id']]
        approved.append(approved_record(record, row, line, review_folder, evidence_cache))
    write_new_output(output, approved)
    return len(approved)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--draft', type=Path, required=True)
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        count = export_reviewed(args.draft, args.review, args.output)
    except (OSError, csv.Error, UnicodeError):
        print('Không đọc hoặc ghi được dữ liệu kiểm duyệt UTF-8.', file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    print(f'Đã xuất {count} bản ghi đã duyệt.')
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
