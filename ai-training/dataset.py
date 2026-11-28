"""Validate UTF-8 study JSONL and split it by source group using only Python's standard library."""

import argparse
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import pairwise
from pathlib import Path

FIELDS = ('id', 'topic', 'task_type', 'source_group', 'source_permission', 'license')
SPLITS = ('train', 'validation', 'test')
TOKEN = re.compile(r'\w+|[^\w\s]')
PENDING_METADATA = re.compile(
    r'\b(?:draft|pending|unassigned|unreviewed|unapproved|unknown|unspecified|tbd|to be determined|not assigned|not reviewed)\b|'
    r'\b(?:cho(?:\s+\w+){0,2}\s+duyet|chua\s+(?:gan|duyet|xac minh|ro|xac nhan|co giay phep|phe duyet)|khong ro|khong xac dinh)\b'
)
PRIVACY_CHECKS = (
    ('email', re.compile(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+', re.IGNORECASE)),
    ('số điện thoại', re.compile(r'(?<![\w+])(?:\+?84[ .-]?|0)[35789](?:[ .-]?\d){8}(?!\w)')),
    ('định danh cá nhân', re.compile(r'\b(?:CCCD|CMND|căn cước|mã sinh viên|student id)\s*[:=#-]\s*\w*\d\w*', re.IGNORECASE)),
    ('thông tin cá nhân', re.compile(r'\b(?:họ (?:và )?tên|full name|địa chỉ nhà|home address)\s*[:=]\s*\S', re.IGNORECASE)),
    ('thông tin xác thực', re.compile(
        r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}|'
        r'\b(?:sk-|ghp_|github_pat_)[\w-]{20,}|\bBearer\s+[\w.-]{16,}|'
        r'\b(?:password|mật khẩu|api[_ -]?key|refresh[_ -]?token)\s*[:=]\s*\S|'
        r'\b[a-z][a-z\d+.-]*://[^\s/:@]+:[^\s/@]+@', re.IGNORECASE,
    )),
)


def normalize(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().split())


def pending_metadata(value):
    text = normalize(value)
    plain = ''.join(char for char in unicodedata.normalize('NFD', text) if not unicodedata.combining(char)).replace('đ', 'd')
    return plain in {'-', '?', 'n/a', 'na', 'none', 'null', 'not applicable', 'cho', 'chua'} or bool(PENDING_METADATA.search(plain))


def pending_license(value):
    return pending_metadata(value) or bool(re.match(r'^(?:no license|unlicensed|không có giấy phép|khong co giay phep)(?:$|[ .;:·])',
                                                    normalize(value)))


@dataclass(frozen=True)
class Record:
    file_number: int
    line: int
    data: dict

    @property
    def location(self):
        return f'Tệp {self.file_number}, dòng {self.line}'

    @property
    def group(self):
        return normalize(self.data['source_group'])


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def invalid_constant(_value):
    raise ValueError


def valid_text(value):
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


def record_error(data):
    if not isinstance(data, dict) or set(data) != {*FIELDS, 'messages'}:
        return 'Cần đúng các trường id, topic, task_type, source_group, source_permission, license và messages.'
    for field in FIELDS:
        if not valid_text(data[field]):
            return f'Trường {field} phải là văn bản UTF-8 có nội dung.'

    messages = data['messages']
    if not isinstance(messages, list) or len(messages) < 3 or len(messages) % 2 == 0:
        return 'Cần một lượt system, sau đó một hoặc nhiều cặp user và assistant.'
    for index, message in enumerate(messages):
        role = 'system' if index == 0 else 'user' if index % 2 else 'assistant'
        if not isinstance(message, dict) or set(message) != {'role', 'content'} or message['role'] != role:
            return f'Lượt {index + 1} phải có role={role} và đúng hai trường role, content.'
        if not valid_text(message['content']):
            return f'Nội dung lượt {index + 1} phải là văn bản UTF-8 có nội dung.'

    texts = [data[field] for field in FIELDS] + [message['content'] for message in messages]
    for text in texts:
        for label, pattern in PRIVACY_CHECKS:
            if pattern.search(text):
                return f'Phát hiện mẫu {label}. Xem lại dữ liệu tại nguồn.'
    return None


def read_records(paths):
    records = []
    issues = []
    for number, path in enumerate(paths, 1):
        line = 0
        try:
            with path.open('rb') as stream:
                for line, raw in enumerate(stream, 1):
                    location = f'Tệp {number}, dòng {line}'
                    try:
                        data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=invalid_constant)
                    except UnicodeDecodeError:
                        issues.append(f'{location} không dùng UTF-8 hợp lệ.')
                        continue
                    except (ValueError, RecursionError):
                        issues.append(f'{location} không phải một JSON hợp lệ hoặc có khóa lặp.')
                        continue
                    error = record_error(data)
                    if error:
                        issues.append(f'{location}. {error}')
                    else:
                        records.append(Record(number, line, data))
        except OSError:
            issues.append(f'Không đọc được tệp {number}.')
            continue
        if not line:
            issues.append(f'Tệp {number} không có bản ghi.')
    return records, issues


def near_match(words, previous_words, common, size, previous_size):
    if common * 5 >= (size + previous_size - common) * 4:
        return True
    longest = max(len(words), len(previous_words))
    return (longest <= 160 and common * 2 >= max(size, previous_size)
            and min(len(words), len(previous_words)) >= longest * 0.87
            and SequenceMatcher(None, previous_words, words).ratio() >= 0.87)


def dataset_issues(records, cross_splits=False):
    ids = {}
    contents = {}
    prompts = {}
    groups = {}
    previous = []
    postings = defaultdict(list)
    issues = []

    for record in records:
        key = normalize(record.data['id'])
        earlier = ids.setdefault(key, record)
        if earlier is not record:
            issues.append(f'{record.location} trùng ID với {earlier.location}.')

        earlier = groups.setdefault(record.group, record)
        if cross_splits and earlier.file_number != record.file_number:
            issues.append(f'{record.location} dùng chung nhóm nguồn với {earlier.location} ở tập khác.')

        # The system instruction is typically shared by all records.
        content = tuple(normalize(message['content']) for message in record.data['messages'][1:])
        earlier = contents.setdefault(content, record)
        if earlier is not record:
            issues.append(f'{record.location} trùng nội dung với {earlier.location}.')
            continue
        earlier = prompts.setdefault(content[::2], record)
        if earlier is not record:
            issues.append(f'{record.location} trùng chuỗi câu hỏi với {earlier.location}.')
            continue
        words = tuple(TOKEN.findall(' '.join(content)))
        if len(words) < 8:
            continue
        bigrams = set(pairwise(words))
        overlap = Counter(index for bigram in bigrams for index in postings[bigram])
        # Sort candidates so diagnostics are deterministic regardless of Python's hash seed.
        for index in sorted(overlap):
            earlier, earlier_words, earlier_size = previous[index]
            if near_match(words, earlier_words, overlap[index], len(bigrams), earlier_size):
                issues.append(f'{record.location} gần trùng nội dung với {earlier.location}.')
                break
        index = len(previous)
        previous.append((record, words, len(bigrams)))
        for bigram in bigrams:
            postings[bigram].append(index)
    return issues


def split_records(records, ratios, seed):
    groups = defaultdict(list)
    for record in records:
        if pending_metadata(record.data['source_permission']) or pending_license(record.data['license']):
            raise ValueError(f'{record.location} chưa được duyệt nguồn hoặc giấy phép. Không thể chia tập.')
        groups[record.group].append(record)
    if len(groups) < len(SPLITS):
        raise ValueError('Cần ít nhất ba nhóm nguồn khác nhau để chia thành ba tập có dữ liệu.')

    def group_order(group):
        digest = hashlib.sha256(f'{seed}\0{group}'.encode()).digest()
        return -len(groups[group]), digest, group

    destinations = [[] for _ in SPLITS]
    targets = [len(records) * ratio for ratio in ratios]
    for index, group in enumerate(sorted(groups, key=group_order)):
        empty = [i for i, output in enumerate(destinations) if not output]
        candidates = empty if len(groups) - index <= len(empty) else range(len(SPLITS))
        chosen = max(candidates, key=lambda i: targets[i] - len(destinations[i]))
        destinations[chosen].extend(sorted(groups[group], key=lambda record: normalize(record.data['id'])))
    return destinations


def output_outside_repository(path):
    resolved = path.resolve()
    repository = Path(__file__).resolve().parent.parent
    if Path(os.path.abspath(path)).is_relative_to(repository) or resolved.is_relative_to(repository):
        raise ValueError('Hãy chọn đường dẫn đầu ra nằm ngoài repository.')
    return resolved


def write_splits(directory, destinations):
    directory = output_outside_repository(directory)
    paths = [directory / f'{split}.jsonl' for split in SPLITS]
    if any(path.exists() or path.is_symlink() for path in paths):
        raise ValueError('Một hoặc nhiều tệp đầu ra đã tồn tại. Hãy chọn thư mục khác.')

    created = []
    try:
        directory.mkdir(parents=True, exist_ok=True)
        for path, records in zip(paths, destinations):
            with path.open('x', encoding='utf-8', newline='\n') as stream:
                created.append(path)
                for record in records:
                    stream.write(json.dumps(record.data, ensure_ascii=False, separators=(',', ':')) + '\n')
    except OSError:
        for path in created:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise ValueError('Không ghi được các tệp đầu ra.') from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    validate = commands.add_parser('validate', help='Kiểm tra dữ liệu JSONL.')
    validate.add_argument('files', metavar='FILE', nargs='+', type=Path)
    validate.add_argument('--cross-splits', action='store_true', help='Mỗi tệp là một tập đã chia riêng.')
    split = commands.add_parser('split', help='Chia train, validation và test theo nhóm nguồn.')
    split.add_argument('files', metavar='FILE', nargs='+', type=Path)
    split.add_argument('--output-dir', type=Path, required=True)
    split.add_argument('--seed', type=int, default=42)
    split.add_argument('--ratios', type=float, nargs=3, metavar=('TRAIN', 'VALIDATION', 'TEST'), default=(0.8, 0.1, 0.1))
    options = parser.parse_args(argv)

    cross_splits = options.command == 'validate' and options.cross_splits
    if cross_splits and len(options.files) < 2:
        parser.error('--cross-splits cần ít nhất hai tệp.')
    if options.command == 'split' and (
        not all(math.isfinite(ratio) and ratio > 0 for ratio in options.ratios) or not math.isclose(sum(options.ratios), 1.0)
    ):
        parser.error('Ba tỷ lệ phải lớn hơn 0 và có tổng bằng 1.')

    records, issues = read_records(options.files)
    issues.extend(dataset_issues(records, cross_splits=cross_splits))
    if issues:
        for issue in issues[:20]:
            print(issue, file=sys.stderr)
        print(f'Kiểm tra thất bại với {len(issues)} lỗi.', file=sys.stderr)
        return 1
    if options.command == 'validate':
        print(f'Hợp lệ: {len(records)} bản ghi, {len({record.group for record in records})} nhóm nguồn.')
        return 0

    try:
        destinations = split_records(records, options.ratios, options.seed)
        write_splits(options.output_dir, destinations)
    except (OSError, RuntimeError):
        print('Không truy cập được thư mục đầu ra.', file=sys.stderr)
        return 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print('Đã chia dữ liệu: ' + ', '.join(f'{name}={len(output)}' for name, output in zip(SPLITS, destinations)) + '.')
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
