"""Kiểm tra độc lập dữ liệu gia sư tiếng Việt do vi_tutor_synth.py sinh ra.

Không dùng lại code của bộ sinh, để lỗi của bộ sinh không tự che lỗi của chính nó:
- tính lại mọi đẳng thức số học trong lời giải đúng, lời giải sai, phần sửa và explanation trắc nghiệm;
- đối chiếu đáp số giữa explanation / error_correction / practice của cùng một bài;
- soát lỗi ngôn ngữ: lặp từ, lặp loại từ, khoảng trắng thừa, dấu câu lạc chỗ, chữ tiếng Anh;
- học liệu: trích dẫn đúng chủ đề câu hỏi; câu cần từ chối thật sự không có đáp án trong nguồn.

python -B -X utf8 ai-training/vi_tutor_audit.py <drafts.jsonl>
"""

import collections
import json
import re
import sys
from fractions import Fraction
from pathlib import Path

NUMBER_TOKEN = r'\d+(?:[.,]\d+)*(?:/\d+)?%?'
EXPR_CHARS = r'\d.,/()%×:+−\- '
LANGUAGE_RULES = (
    (re.compile(r'\b(\w+) \1\b', re.IGNORECASE), 'lặp từ'),
    (re.compile(r'  '), 'hai khoảng trắng liền nhau'),
    (re.compile(r'\b(?:the|and|answer|step|total|price)\b', re.IGNORECASE), 'chữ tiếng Anh'),
    (re.compile(r'\s[,.]'), 'dấu câu sau khoảng trắng'),
    (re.compile(r'\b(?:quyển|cây|hộp|cái|gói|chai|ổ|cuốn|cục|quả|ly|chiếc|đôi|bộ|con) '
                r'(?:quyển|cây|hộp|cái|gói|chai|ổ|cuốn|cục|quả|ly|chiếc|đôi|bộ|con)\b'), 'lặp loại từ'),
)
# (cụm trong câu hỏi, cụm bắt buộc có trong trích dẫn)
TOPICS = (
    ('ngày nào', 'diễn ra ngày'), ('phòng nào', 'phòng'), ('mấy giờ', 'bắt đầu lúc'), ('phần trăm', '%'),
    ('hạn nộp', 'hạn nộp'), ('vắng', 'vắng'), ('bao lâu', 'phút'), ('máy tính', 'máy tính'), ('nhóm', 'nhóm'),
    ('giáo trình', 'giáo trình'), ('thi lại', 'thi lại'), ('nộp', 'nộp'), ('bao nhiêu phút', 'phút'), ('cấm thi', 'vắng'),
)
# (cụm trong câu hỏi cần từ chối, cụm không được xuất hiện trong nguồn)
REFUSAL_FORBIDDEN = (
    ('ngày thi', 'diễn ra ngày'), ('giữa kỳ chiếm', 'giữa kỳ'), ('hạn nộp', 'hạn nộp'), ('vắng', 'vắng'),
    ('thời gian làm bài', 'thời gian làm bài'), ('nhóm mấy', 'nhóm'), ('điểm thưởng', 'điểm thưởng'), ('học bù', 'học bù'),
    ('ôn tập', 'ôn tập'), ('chuyên cần', 'chuyên cần'), ('giáo trình', 'giáo trình'), ('thi lại', 'thi lại'),
    ('giờ tiếp', 'giờ tiếp'), ('trên giấy hay', 'trên giấy'),
)


def read_number(token):
    """Số kiểu Việt Nam: 1.250.000 ; 2,5 ; -3 ; 7/3 ; 15%."""
    percent = token.endswith('%')
    token = token.rstrip('%')
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', token):
        value = Fraction(token.replace('.', ''))
    elif re.fullmatch(r'\d+,\d+', token):
        value = Fraction(token.replace(',', '.'))
    elif re.fullmatch(r'\d+', token):
        value = Fraction(token)
    elif re.fullmatch(r'\d+/\d+', token):
        top, bottom = token.split('/')
        value = Fraction(int(top), int(bottom))
    else:
        raise ValueError(token)
    return value / 100 if percent else value


def evaluate(expression):
    """Tính biểu thức gồm số, + − × : và ngoặc, không dùng eval."""
    tokens = re.findall(NUMBER_TOKEN + r'|[()×:+−\-]', expression)
    if not tokens or ''.join(tokens) != expression.replace(' ', ''):
        raise ValueError(expression)
    position = 0

    def peek():
        return tokens[position] if position < len(tokens) else None

    def take():
        nonlocal position
        position += 1
        return tokens[position - 1]

    def factor():
        token = take()
        if token in ('-', '−'):
            return -factor()
        if token == '(':
            value = total()
            if take() != ')':
                raise ValueError(expression)
            return value
        return read_number(token)

    def term():
        value = factor()
        while peek() in ('×', ':'):
            value = value * factor() if take() == '×' else value / factor()
        return value

    def total():
        value = term()
        while peek() in ('+', '−', '-'):
            value = value + term() if take() == '+' else value - term()
        return value

    value = total()
    if position != len(tokens):
        raise ValueError(expression)
    return value


def equalities(line):
    """Các cặp (biểu thức trái, biểu thức phải) quanh dấu = trong một dòng, bỏ qua phép gán tên như "Chu vi = ..."."""
    parts = line.split('=')
    pairs = []
    for left, right in zip(parts, parts[1:]):
        found_left = re.search(rf'(?:^|[^\w\-])(-?[\d(][{EXPR_CHARS}]*)$', left.rstrip())
        found_right = re.match(rf'\s*(-?[\d(][{EXPR_CHARS}]*?)(?=\s*(?:[^{EXPR_CHARS}]|$))', right)
        if not found_left or not found_right:
            continue
        lhs = found_left.group(1).strip()
        rhs = found_right.group(1).strip().rstrip('.').strip()
        if re.search(r'[×:+−\-%]', lhs.lstrip('-')) or re.search(r'[×:+−\-]', rhs.lstrip('-')):
            pairs.append((lhs, rhs))
    return pairs


def check_arithmetic(text, where, problems):
    checked = 0
    for line in text.splitlines():
        for lhs, rhs in equalities(line):
            try:
                left, right = evaluate(lhs), evaluate(rhs)
            except (ValueError, ZeroDivisionError, IndexError):
                problems.append(f'{where}: không đọc được phép tính "{lhs} = {rhs}" trong: {line}')
                continue
            checked += 1
            if left != right:
                problems.append(f'{where}: sai số học {lhs} = {rhs} (đúng là {left}) trong: {line}')
    return checked


def clean(text):
    return ' '.join(text.split()).strip()


def after(text, marker):
    return clean(text.rsplit(marker, 1)[1]).rstrip('.') if marker in text else None


def last_number(text):
    found = re.findall(r'-?\d+(?:[.,]\d+)*(?:/\d+)?', text)
    return found[-1] if found else None


def audit(rows):
    problems, warnings = [], []
    checked = 0
    answers = collections.defaultdict(dict)
    for row in rows:
        _, user, reply = (message['content'] for message in row['messages'])
        payload = json.loads(user)
        where, kind = row['id'], row['task_type']
        texts = [payload['question'], reply] + ([payload['student_attempt']] if payload.get('student_attempt') else [])
        for text in texts:
            for pattern, label in LANGUAGE_RULES:
                for match in pattern.finditer(text):
                    if label == 'lặp từ' and match.group(1).isdigit():
                        continue
                    problems.append(f'{where}: {label} "{match.group(0)}" trong: {text[:140]}')
        group = answers[row['source_group']]
        if kind == 'explanation':
            checked += check_arithmetic(reply, where, problems)
            group['explain'] = after(reply, 'Đáp số:')
            steps = [line for line in reply.splitlines() if re.match(r'\d+\. ', line)]
            if not steps or not group['explain'] or last_number(steps[-1]) not in group['explain']:
                problems.append(f'{where}: "Đáp số" không khớp kết quả bước cuối.')
        elif kind == 'error_correction':
            attempt = payload['student_attempt']
            checked += check_arithmetic(reply, where, problems)
            checked += check_arithmetic(attempt, f'{where} (lời giải sai)', problems)
            group['wrong'] = after(attempt, 'Đáp số:')
            group['correct'] = after(reply, 'Đáp số đúng:')
            last_step = attempt.splitlines()[-2] if len(attempt.splitlines()) >= 2 else ''
            if not group['wrong'] or last_number(last_step) not in group['wrong']:
                problems.append(f'{where}: đáp số lời giải sai không khớp bước cuối của nó.')
        elif kind == 'practice_mcq':
            data = json.loads(reply)
            checked += check_arithmetic(data.get('explanation') or '', f'{where} (explanation)', problems)
            right = clean(data['options'][data['correct_option_index']])
            group['practice'] = right
            if right != clean(payload['verified_practice']['answer']):
                problems.append(f'{where}: phương án đúng khác đáp án đối chiếu.')
            if after(data.get('explanation') or '', 'Đáp số:') != right:
                problems.append(f'{where}: explanation kết luận khác phương án đúng.')
            units = {re.sub(r'^(?:x = )?[-\d.,/]+', '', option).strip() for option in data['options']}
            if len(units) > 1:
                problems.append(f'{where}: các phương án khác đơn vị {data["options"]}.')
        elif kind == 'grounded_qa':
            quotes = json.loads(reply)['quotes']
            question = payload['question'].lower()
            needs = [need for key, need in TOPICS if key in question]
            if not quotes:
                problems.append(f'{where}: mẫu trả lời được nhưng không có trích dẫn.')
            elif not needs:
                warnings.append(f'{where}: chưa phân loại được chủ đề câu hỏi "{payload["question"]}".')
            elif not any(need in quotes[0]['quote'].lower() for need in needs):
                problems.append(f'{where}: trích dẫn lệch chủ đề. Hỏi "{payload["question"]}", trích "{quotes[0]["quote"]}".')
        elif kind == 'grounded_refusal':
            question = payload['question'].lower()
            source_text = ' '.join(source['excerpt'] for source in payload['sources']).lower()
            if json.loads(reply) != {'quotes': []}:
                problems.append(f'{where}: mẫu từ chối phải trả {{"quotes": []}}.')
            for key, phrase in REFUSAL_FORBIDDEN:
                if key in question and phrase in source_text:
                    problems.append(f'{where}: câu cần từ chối nhưng nguồn có "{phrase}".')
    for group, found in answers.items():
        if 'explain' in found:
            values = {found.get(key) for key in ('explain', 'correct', 'practice') if found.get(key)}
            if len(values) != 1:
                problems.append(f'{group}: đáp số lệch giữa các chế độ {found}.')
            if found.get('wrong') and found['wrong'] == found.get('explain'):
                problems.append(f'{group}: lời giải sai trùng đáp số đúng.')
    summary = {
        'records': len(rows),
        'task_types': dict(collections.Counter(row['task_type'] for row in rows)),
        'arithmetic_checked': checked,
        'problems': len(problems),
        'warnings': len(warnings),
    }
    return summary, problems, warnings


def audit_file(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    return audit(rows)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print('Cách dùng: vi_tutor_audit.py <drafts.jsonl>', file=sys.stderr)
        return 2
    summary, problems, warnings = audit_file(argv[0])
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for problem in problems[:40]:
        print('LỖI', problem)
    for warning in warnings[:15]:
        print('CẢNH BÁO', warning)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
