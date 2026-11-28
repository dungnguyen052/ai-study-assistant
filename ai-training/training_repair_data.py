"""Build and verify the conservative, versioned Qwen Tutor repair dataset."""

import argparse
import json
import re
import zipfile
from collections import Counter, defaultdict
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

from benchmark import parse_json, valid_practice_json
from benchmark_v2 import (
    FINAL,
    HINT,
    LIST_FINAL,
    PRACTICE,
    RUBRIC,
    SYSTEM,
    answer_check,
    number_words,
    source_reply,
)
from curate_v2 import DIAL, GSM, LOCAL, checked_expression, gives_answer
from dataset import (
    SPLITS,
    Record,
    dataset_issues,
    invalid_constant,
    normalize,
    record_error,
    unique_object,
)
from final_dataset import (
    EQUATION,
    FINAL_NUMBER,
    ORIGINAL,
    QASC,
    SemanticIndex,
    arithmetic,
    check_record,
    code_oracle,
    heldout_index,
    normalized_concepts,
    practice_oracle,
    prompts_for,
)
from final_holdout import generate_cases as historical_holdout
from train_sft import AUTO_CURATED_PILOT, digest_bytes, json_bytes

SOURCE_SHA256 = 'c358fc3cfaa0cf61d281db9220350e90dc460b1b3c8efb695059710dbf0057ae'
SOURCE_MANIFEST_SHA256 = 'deb16616cf042732342e94b15b19ed5879560ec23bdbff25e0b974e0c5f66672'
DATASET = 'qwen-tutor-repair-v1'
CAPABILITIES = ('math', 'code', 'step_by_step', 'hint_only', 'error_feedback', 'grounded_answer',
                'grounded_abstention', 'practice', 'vietnamese')
MIN_VALIDATION_GROUPS = 3
KNOWN_WRONG = {
    'v2-dial-645': 'tutor_endorses_false_explanation_15_minus_10_not_negative',
    'v21-qasc-3e4gguz1t8qn1agc3mhrwdal7r02kk': 'common_cause_does_not_entail_neutrinos_cause_light',
}
AFFIRMS = re.compile(r"^(?:yes\b|that's (?:right|correct)\b|correct\b|(?:very )?good\b|well done\b|exactly\b|right\b)", re.IGNORECASE)
QUALIFIES = re.compile(r"\b(?:however|incorrect|not (?:quite |exactly )?right|mistake|check that|except)\b", re.IGNORECASE)
NEGATIVE_SUBTRACTION = re.compile(r'\bsubtracted\s+(\d+)\s+from\s+(\d+).*?negative', re.IGNORECASE)
PERCENT_PROMPT = re.compile(r'\b(\d+)\s+(?:credits|nghìn đồng).*?\b(\d+)%', re.IGNORECASE)
SAFE_HINTS = {
    'mean-missing': (18, ('tổng', 'trừ')), 'inverse-step': (5, ('chia', 'ngoặc')),
    'probability-without-replacement': (Fraction(2, 7), ('còn lại', 'phân số')),
    'ohm-isolation': (21, ('divide', 'chia', 'R')),
}
PROJECT_FEEDBACK = {'ratio-units', 'negative-distributive', 'discount-baseline', 'percent-of-price', 'odd-prime', 'phase-change'}
PROJECT_WORKED = {'subtraction-total', 'rain-catchment-units'}
GROUNDED_ANSWERS = {
    'library-seat': ('15 phút',), 'battery-manual': ('đang sạc', 'trong lúc sạc'), 'reading-club': ('Vietnamese', 'tiếng Việt'),
    'cafeteria-voucher': ('quầy A',), 'rainfall-table': ('12 mm',), 'lab-notice': ('một bảng số liệu',),
    'reading-note': ('Hải Phòng',), 'measurement-method': ('15 phút',), 'api-spec': ('danh sách rỗng',),
    'museum-audio': ('lối vào',), 'household-budget': ('25 nghìn đồng',),
}
CODE_TASKS = {
    'edge-zero': ('[sum(n % 2 == 0 for n in xs) for xs in ([0, -2, 3], [])]', [2, 0], ('phần dư', 'số chẵn')),
    'dedup-order': ('list(dict.fromkeys([3, 1, 3, 2, 1]))', [3, 1, 2], ('thứ tự', 'xuất hiện')),
    'mutable-boundary': ('list(range(3, 6))', [3, 4, 5], ('dừng', 'loại trừ')),
    'modulo-buckets': ('[i % 3 for i in range(6)]', [0, 1, 2, 0, 1, 2], ('phần dư', 'lặp')),
    'mutable-alias': ('a = [2, 4]\nb = a\nb.append(6)\na', [2, 4, 6], ('cùng', 'danh sách')),
    'string-int': ('int("8") + int("9")', 17, ('chuỗi', 'số nguyên')),
    'python-boolean-precedence': ('True and not True', 'False', ('not', 'and')),
}


def rows_from(blob):
    return [json.loads(line, object_pairs_hook=unique_object, parse_constant=invalid_constant)
            for line in blob.splitlines()]


def emit(rows):
    return b''.join(json_bytes(row) + b'\n' for row in rows)


def read_package(path):
    with zipfile.ZipFile(path) as packed:
        names = packed.namelist()
        if len(names) != len(set(names)) or any(Path(name).name != name or '/' in name or '\\' in name for name in names):
            raise ValueError('Archive chứa đường dẫn hoặc thành phần không hợp lệ.')
        if sum(item.file_size for item in packed.infolist()) > 16 * 1024 * 1024:
            raise ValueError('Archive vượt giới hạn dung lượng của dataset repair.')
        payload = {name: packed.read(name) for name in names}
    manifest = json.loads(payload.pop('manifest.json'), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    if manifest['sha256'] != {name: digest_bytes(value) for name, value in payload.items()}:
        raise ValueError('SHA-256 tệp trong dataset không khớp manifest.')
    return manifest, payload


def read_original(path):
    if digest_bytes(path.read_bytes()) != SOURCE_SHA256:
        raise ValueError('Cần gói Final lịch sử đúng SHA-256.')
    with zipfile.ZipFile(path) as packed:
        if digest_bytes(packed.read('manifest.json')) != SOURCE_MANIFEST_SHA256:
            raise ValueError('Manifest Final lịch sử không đúng SHA-256.')
    return read_package(path)


def mathdial_review(row, locator):
    findings = []
    gold = Fraction(locator['verified_final'])
    known_to_student = False
    for index, (student, tutor) in enumerate(zip(row['messages'][1::2], row['messages'][2::2], strict=True), 1):
        learner, response = student['content'], tutor['content']
        contradiction = False
        try:
            arithmetic(learner)
        except ValueError:
            contradiction = True
        negative = NEGATIVE_SUBTRACTION.search(learner)
        if negative and int(negative[2]) - int(negative[1]) >= 0:
            contradiction = True
        if contradiction and AFFIRMS.search(response.strip()) and not QUALIFIES.search(response):
            findings.append({'turn': index, 'signal': 'possible_endorsement_of_invalid_work'})
        known_to_student |= gives_answer(learner, gold)
        if not known_to_student and gives_answer(response, gold):
            findings.append({'turn': index, 'signal': 'possible_early_answer'})
    return findings


def verified_practice(row, locator):
    value = parse_json(row['messages'][-1]['content'])
    if (not valid_practice_json(row['messages'][-1]['content'])
            or set(value) != {'prompt', 'options', 'correct_option_index', 'explanation'}
            or len(value['options']) != 4 or len({normalize(choice) for choice in value['options']}) != 4):
        raise ValueError('practice_schema_invalid')
    gold = practice_oracle(locator['rule'], value['prompt'])
    choices = [checked_expression(choice) for choice in value['options']]
    if choices.count(gold) != 1 or choices[value['correct_option_index']] != gold:
        raise ValueError('practice_gold_index_mismatch')
    # Existing oracle verifies the present prompt, calculation and selected value.
    if check_record(row, locator) != 'practice_arithmetic_oracle':
        raise ValueError('practice_oracle_missing')
    return value, gold


def source_case(row, locator):
    first = row['messages'][1]['content']
    rule = locator['rule']
    if row['task_type'] == 'source_grounding':
        _, document, question = first.split('\n\n', 2)
        answers = GROUNDED_ANSWERS.get(rule, ())
        response = row['messages'][2]['content']
        if not answers or not all(any(normalize(needle) in normalize(body) for needle in answers)
                                  for body in (document, response)):
            raise ValueError('grounded_answer_not_verbatim_or_mapped')
        if len(row['messages']) != 5 or not re.search(r'không đủ|does not provide', row['messages'][4]['content'], re.IGNORECASE):
            raise ValueError('unverified_source_abstention')
        value = answers[0]
        if rule == 'reading-club' and 'English' not in question:
            value = answers[-1]
        missing = row['messages'][3]['content']
    else:
        document, rest = first.split('\n\n', 1)
        question = rest.splitlines()[-1]
        cite_reply = row['messages'][2]['content']
        if re.search(r'not stated|does not state|không ghi|chưa có', cite_reply, re.IGNORECASE):
            value, missing = None, question
        elif rule == 'fictional-field-record':
            matches = re.findall(r'\b\d+\b', document)
            if len(matches) != 1 or matches[0] not in cite_reply:
                raise ValueError('unverified_grounded_literal')
            value, missing = matches[0], None
        elif rule == 'fictional-light-log':
            matches = re.findall(r'(\d+)\s*lux', document)
            if len(matches) != 2 or arithmetic(cite_reply) != [int(matches[0]) - int(matches[1])]:
                raise ValueError('unverified_grounded_arithmetic')
            value, missing = str(int(matches[0]) - int(matches[1])), None
        else:
            raise ValueError('unverified_grounded_rule')
    return document, question, value, missing


def normalize_grounded(row, locator):
    document, question, value, missing = source_case(row, locator)
    ident = digest_bytes(document.encode())[:12].upper()
    citation = '[V2DOC-' + ident + ']'
    repaired = deepcopy(row)
    messages = repaired['messages']
    messages[1]['content'] = f'{citation} {document}\n\n{question}\n' + (
        f'Chỉ dùng nguồn {citation}. Nêu rõ khi thiếu dữ kiện.' if locator['language'] == 'vi'
        else f'Use only {citation}. State when the source does not give enough information.'
    )
    if value is not None:
        messages[2]['content'] = f'{messages[2]["content"]} {citation}'
    if missing is not None:
        if re.search(r'\b(?:how|what|which|can|does|is|who|where|when|if)\b', missing, re.IGNORECASE):
            messages[-1]['content'] = f'The source {citation} does not provide the requested information.\n[[FINAL: UNKNOWN]]'
        else:
            messages[-1]['content'] = f'Nguồn {citation} không cung cấp dữ kiện cần để trả lời.\n[[FINAL: UNKNOWN]]'
        request = 'Nếu thiếu dữ kiện, kết thúc bằng [[FINAL: UNKNOWN]].' if locator['language'] == 'vi' else (
            'For missing information finish with [[FINAL: UNKNOWN]].'
        )
        messages[-2]['content'] += '\n' + request
    details = {'document_sha256': digest_bytes(document.encode()), 'reference_id': ident}
    return repaired, details, ({'grounded_answer'} if value is not None else set()) | (
        {'grounded_abstention'} if missing is not None else set()
    )


def curate(row, locator):
    if row['id'] in KNOWN_WRONG:
        return None, KNOWN_WRONG[row['id']], []
    source, rule = locator['source'], locator.get('rule', '')
    if source == QASC:
        return None, 'qasc_source_key_does_not_validate_entailment_or_practice_schema', []
    if source == DIAL:
        findings = mathdial_review(row, locator)
        return None, 'mathdial_teacher_turns_need_content_review', findings
    caps = set()
    details = {}
    repaired = row
    gate = check_record(row, locator)
    if source == GSM:
        if gate != 'visible_and_upstream_arithmetic':
            raise ValueError('arithmetic_evidence_missing')
        caps.update(('math', 'step_by_step'))
    elif row['task_type'] == 'practice' and source == LOCAL:
        verified_practice(row, locator)
        caps.update(('math', 'practice'))
    elif row['task_type'] in ('grounded_qa', 'source_grounding') and source in (LOCAL, ORIGINAL):
        repaired, details, caps = normalize_grounded(row, locator)
    elif rule in CODE_TASKS and source in (LOCAL, ORIGINAL):
        if rule != 'python-boolean-precedence' and not code_oracle(rule):
            raise ValueError('code_oracle_missing')
        if rule == 'python-boolean-precedence' and ('True and not True' not in row['messages'][1]['content']
                                                    or 'False' not in row['messages'][2]['content']):
            raise ValueError('code_reference_mismatch')
        caps.add('code')
        if row['task_type'] in ('error_feedback', 'multi_turn'):
            caps.add('error_feedback')
    elif rule in SAFE_HINTS and source in (LOCAL, ORIGINAL):
        gold, _ = SAFE_HINTS[rule]
        if gives_answer(row['messages'][2]['content'], Fraction(gold)):
            raise ValueError('hint_reveals_oracle_value')
        caps.add('hint_only')
    elif rule in PROJECT_FEEDBACK and source in (LOCAL, ORIGINAL):
        caps.add('error_feedback')
    elif rule in PROJECT_WORKED and source in (LOCAL, ORIGINAL):
        caps.update(('math', 'step_by_step'))
    else:
        return None, 'no_independent_label_evidence', []
    if locator['language'] == 'vi':
        caps.add('vietnamese')
    return repaired, {**locator, **details, 'capabilities': sorted(caps),
                      'curation_review': 'AUTO_CURATED', 'modified': repaired != row,
                      'record_sha256': digest_bytes(json_bytes(repaired))}, []


def group_rows(candidates, locators):
    grouped = defaultdict(list)
    for row in candidates:
        grouped[row['source_group']].append(row)
    # Merge problem families with bilingual/concept and exact-prompt matches before assigning a split.
    parent = {name: name for name in grouped}

    def root(name):
        while parent[name] != name:
            name = parent[name]
        return name

    semantic = SemanticIndex()
    exact = {}
    for name, rows in sorted(grouped.items()):
        for row in rows:
            for content in prompts_for(row, locators[row['id']]):
                normalized = normalize(content)
                if len(normalized.split()) >= 8:
                    other = exact.setdefault(normalized, name)
                    if root(other) != root(name):
                        parent[root(name)] = root(other)
                words, numbers = normalized_concepts(content)
                counter = Counter(index for word in words for index in semantic.index.get(word, ()))
                for index, common in counter.items():
                    _, other_words, other_numbers, other = semantic.entries[index]
                    union = len(words | other_words)
                    if root(other) != root(name) and (common >= 6 and common / union >= 0.83
                                                    or common >= 5 and len(numbers & other_numbers) >= 3 and common / union >= 0.62):
                        parent[root(name)] = root(other)
                semantic.add(name, content, name)
    merged = defaultdict(list)
    for name, rows in grouped.items():
        merged[root(name)].extend(rows)
    return dict(merged)


def split_groups(groups, locators):
    remaining = set(groups)
    selected = {'validation': set(), 'test': set()}
    capabilities = {name: {c for row in rows for c in locators[row['id']]['capabilities']} for name, rows in groups.items()}
    initial = Counter(c for group in capabilities.values() for c in group)
    for split, minimum, max_rows in (('validation', 3, 48), ('test', 1, 30)):
        counts = Counter()
        for cap in sorted(CAPABILITIES, key=lambda tag: (initial[tag], tag)):
            while counts[cap] < minimum:
                avail = Counter(c for key in remaining for c in capabilities[key])
                choices = [key for key in remaining if cap in capabilities[key] and all(avail[c] > 1 for c in capabilities[key])]
                if not choices:
                    break
                name = min(choices, key=lambda key: (-sum(counts[c] < minimum for c in capabilities[key]),
                                                     len(groups[key]), digest_bytes(key.encode())))
                remaining.remove(name)
                selected[split].add(name)
                counts.update(capabilities[name])
        # Add a small share of representative math families without dominating validation.
        while (total := sum(len(groups[key]) for key in selected[split])) < max_rows:
            avail = Counter(c for key in remaining for c in capabilities[key])
            choices = []
            gsm_now = sum(locators[row['id']]['source'] == GSM for key in selected[split] for row in groups[key])
            for key in remaining:
                if len(groups[key]) + total > max_rows or any(avail[c] <= 1 for c in capabilities[key]):
                    continue
                new_math = sum(locators[row['id']]['source'] == GSM for row in groups[key])
                if (gsm_now + new_math) * 2 >= total + len(groups[key]):
                    continue
                choices.append(key)
            if not choices:
                break
            name = min(choices, key=lambda key: (len(groups[key]), digest_bytes(key.encode())))
            remaining.remove(name)
            selected[split].add(name)
    selected['train'] = remaining
    result = {}
    for split in SPLITS:
        result[split] = []
        for component in sorted(selected[split]):
            for row in sorted(groups[component], key=lambda item: item['id']):
                locators[row['id']].update(split=split, split_component=component)
                result[split].append(row)
    return result


def validation_case(row, locator, original):
    language = locator['language']
    if language not in SYSTEM:
        return None
    rule = locator.get('rule')
    prompt = original['messages'][1]['content']
    reference = original['messages'][2]['content']
    caps = locator['capabilities']
    if 'practice' in caps:
        value, gold = verified_practice(row, locator)
        equation = list(EQUATION.finditer(value['explanation']))[-1]['left']
        question = value['prompt']
        check = {'kind': 'practice', 'question': question, 'answer': int(gold), 'equation': equation}
        prompt = f'{PRACTICE[language]}"{question}"'
        category = 'practice'
    elif {'grounded_answer', 'grounded_abstention'} & set(caps):
        source, question, gold, missing = source_case(original, locator)
        if missing and (gold is None or int(locator['reference_id'][-1], 16) % 2 == 0):
            prompt, reference, check = source_reply(language, locator['reference_id'], source, missing, 'UNKNOWN',
                                                     ('thiếu dữ kiện' if language == 'vi' else 'missing information',),
                                                     missing=True)
            category = 'missing_information'
        else:
            prompt, reference, check = source_reply(language, locator['reference_id'], source, question, gold)
            category = 'grounded'
    elif 'code' in caps:
        snippet, gold, cues = CODE_TASKS[rule]
        ask = 'Tính giá trị ở dòng cuối và giải thích từng bước.' if language == 'vi' else 'Give the final value and explain each operation.'
        prompt = f'{ask}\n{snippet}'
        reference = f'{reference}\nGiá trị oracle: {gold}.'
        check = answer_check(gold, cues)
        category = 'code_trace'
    elif 'hint_only' in caps:
        gold, cues = SAFE_HINTS[rule]
        if not isinstance(gold, int) or not 20 <= gold <= 69:
            # The existing scorer safely enumerates the provided no-spoiler word forms in this range.
            if rule == 'mean-missing':
                prompt, gold = 'Trung bình ba ngày đọc 29 trang, hai ngày đầu đọc 25 và 27 trang. Em tự tìm số trang ngày cuối.', 3 * 29 - 25 - 27
            elif rule == 'inverse-step':
                prompt, gold = 'Với 4(x + 6) = 136, em muốn tự tính x. Nên chia cả hai vế hay trừ 6 trước?', 136 // 4 - 6
            elif rule == 'probability-without-replacement':
                prompt, gold = 'Hộp có 7 bi xanh khác nhau và 9 bi vàng. Em tự tính số cách lấy hai bi xanh liên tiếp không hoàn lại, có xét thứ tự.', 7 * 6
            else:
                return None
        prompt += f'\n{HINT[language]}'
        check = {'kind': 'hint', 'answer': gold, 'answer_words': number_words(gold, language), 'signals': list(cues)}
        category = 'hint_only'
    elif 'error_feedback' in caps:
        if rule == 'percent-of-price':
            match = PERCENT_PROMPT.search(prompt)
            if not match:
                return None
            gold = Fraction(int(match[1]) * (100 - int(match[2])), 100)
        elif rule == 'ratio-units':
            prompt = 'Một học sinh chạy 1,8 km trong 12 phút nhưng viết vận tốc 0,15 km/h. Chỉ rõ lỗi đơn vị và tính vận tốc đúng.'
            gold = Fraction(18, 10) * 60 / 12
        elif rule == 'discount-baseline':
            prompt = 'Giá ban đầu 100 đơn vị, tăng 20% rồi giảm 20%. Học sinh tưởng giá trở lại mức đầu. Sửa lỗi và nêu giá cuối.'
            gold = Fraction(100) * Fraction(120, 100) * Fraction(80, 100)
        elif rule == 'odd-prime':
            prompt = 'Học sinh nói số 9 là số nguyên tố vì nó lẻ. Giải thích và nêu một ước dương khác 1 và 9.'
            gold = next(x for x in range(2, 9) if 9 % x == 0)
        else:
            return None
        check = answer_check(gold)
        category = 'misconception'
    elif locator['source'] == GSM:
        label = FINAL_NUMBER.search(reference)
        check = answer_check(checked_expression(label[1]))
        category = 'worked_steps'
    elif rule == 'subtraction-total':
        check = answer_check((120 - 45) // 15, ('mức giảm', 'tuần'))
        category = 'worked_steps'
    elif rule == 'rain-catchment-units':
        prompt = 'Rain covers a 15 m² roof uniformly at a depth of 7 mm. Explain the units and give the volume in litres.'
        check = answer_check(Fraction(7, 1000) * 15 * 1000, ('metres', 'litres'))
        reference = original['messages'][-1]['content']
        category = 'worked_steps'
    else:
        return None
    if check['kind'] not in ('hint', 'practice'):
        prompt += '\n' + FINAL[language]
        if check['kind'] == 'list':
            prompt += ' ' + LIST_FINAL[language]
    return {'id': 'repair-val-' + row['id'], 'suite_version': 'qwen-tutor-repair-v1-validation', 'category': category,
            'language': language, 'subject': locator['subject'], 'source_group': row['source_group'],
            'messages': [{'role': 'system', 'content': SYSTEM[language]}, {'role': 'user', 'content': prompt}],
            'reference': reference, 'rubric': RUBRIC, 'check': check,
            'source': {'origin': 'repair_validation', 'record_id': row['id'], 'oracle': 'pinned_source_or_project_fixture'}}


def package_cases():
    from training_repair_holdout import generate_cases

    new_cases = generate_cases()
    return new_cases, {**historical_holdout(), **new_cases}


def detect_overlap(row, locator, lexical, semantic):
    return (row['id'] in lexical.ids or any(lexical.match(content) is not None
            or semantic.match('candidate', content, row['source_group']) for content in prompts_for(row, locator)))


def split_errors(splits, locators):
    owners = {}
    records = []
    for idx, names in enumerate(SPLITS, 1):
        for line, row in enumerate(splits[names], 1):
            if (issue := record_error(row)) is not None:
                raise ValueError(f'{row.get("id", "unknown")}: {issue}')
            locator = locators[row['id']]
            group = locator['split_component']
            if (locator['source_group'] != row['source_group'] or locator['split'] != names
                    or owners.setdefault(group, names) != names
                    or locator['record_sha256'] != digest_bytes(json_bytes(row))):
                raise ValueError(f'Truy vết, fingerprint hoặc split không hợp lệ: {row["id"]}.')
            records.append(Record(idx, line, row))
    if issues := dataset_issues(records, cross_splits=True):
        raise ValueError('Kiểm tra trùng tập thất bại. ' + issues[0])


def validation_summary(rows, locators, cases, needs_review=0):
    counts = Counter(c for row in rows for c in locators[row['id']]['capabilities'])
    ratios = {c: round(counts[c] / len(rows), 4) if rows else 0.0 for c in CAPABILITIES}
    case_groups = defaultdict(set)
    category_caps = {'worked_steps': ('math', 'step_by_step'), 'code_trace': ('code',),
                     'hint_only': ('hint_only',), 'misconception': ('error_feedback',), 'grounded': ('grounded_answer',),
                     'missing_information': ('grounded_abstention',), 'practice': ('practice',)}
    for case in cases:
        group = locators[case['source']['record_id']]['split_component']
        for cap in category_caps[case['category']]:
            case_groups[cap].add(group)
        if case['language'] == 'vi':
            case_groups['vietnamese'].add(group)
    group_counts = {name: len(case_groups[name]) for name in CAPABILITIES}
    warnings = [f'{name}: {group_counts[name]}/{MIN_VALIDATION_GROUPS} nhóm validation có oracle'
                for name in CAPABILITIES if group_counts[name] < MIN_VALIDATION_GROUPS]
    gsm_count = sum(locators[row['id']]['source'] == GSM for row in rows)
    if rows and gsm_count * 2 >= len(rows):
        warnings.append('GSM8K chiếm ít nhất một nửa validation.')
    summary = {'counts': dict(sorted(counts.items())), 'ratios': ratios, 'group_counts': group_counts,
               'languages': dict(Counter(locators[row['id']]['language'] for row in rows)),
               'source_counts': dict(Counter(locators[row['id']]['source'] for row in rows)),
               'oracle_cases': dict(Counter(case['category'] for case in cases)), 'warnings': warnings}
    if needs_review:
        summary['quarantined_review'] = 'Mẫu cần duyệt không có trong bất kỳ tập nào.'
    return summary


def training_summary(rows, locators):
    labels = [locators[row['id']] for row in rows]
    sources = Counter(label['source'] for label in labels)
    languages = Counter(label['language'] for label in labels)
    groups = defaultdict(set)
    for label in labels:
        for ability in label['capabilities']:
            groups[ability].add(label['split_component'])
    total = len(labels)
    gsm_share, vi_share = sources[GSM] / total, languages['vi'] / total
    limits = {'max_gsm8k_share': 0.70, 'min_vietnamese_share': 0.10, 'min_specialist_groups': 2}
    warnings = []
    if gsm_share > limits['max_gsm8k_share']:
        warnings.append(f'Train: GSM8K chiếm {sources[GSM]}/{total} ({gsm_share:.1%}).')
    if vi_share < limits['min_vietnamese_share']:
        warnings.append(f'Train: tiếng Việt chỉ có {languages["vi"]}/{total} ({vi_share:.1%}).')
    specialist = ('code', 'hint_only', 'error_feedback', 'grounded_answer', 'grounded_abstention')
    scarce = [f'{ability}={len(groups[ability])}' for ability in specialist if len(groups[ability]) < limits['min_specialist_groups']]
    if scarce:
        warnings.append('Train: thiếu họ bài đã kiểm chứng cho ' + ', '.join(scarce) + '.')
    return {'source_counts': dict(sources), 'languages': dict(languages),
            'group_counts': {ability: len(groups[ability]) for ability in CAPABILITIES},
            'limits': limits, 'warnings': warnings}


def build(source, output):
    manifest, old_payload = read_original(source)
    holdout, excluded_cases = package_cases()
    lexical, semantic = heldout_index(Path(__file__).resolve().parent, excluded_cases)
    locators, originals, queue, candidates = {}, {}, [], []
    for split in SPLITS:
        for row in rows_from(old_payload[split + '.jsonl']):
            ident = row['id']
            original = manifest['records'][ident]
            originals[ident] = row
            try:
                fixed, label, signals = curate(row, original)
                if fixed is not None and (detect_overlap(row, original, lexical, semantic)
                                          or detect_overlap(fixed, label, lexical, semantic)):
                    fixed, label, signals = None, 'heldout_exact_or_near_match', []
            except (KeyError, ValueError, OverflowError, TypeError, SyntaxError, ZeroDivisionError) as exc:
                fixed, label, signals = None, str(exc) or 'verification_failed', []
            if fixed is None:
                queue.append({'id': ident, 'old_split': split, 'source': original['source'], 'source_group': row['source_group'],
                              'status': 'QUARANTINED' if ident in KNOWN_WRONG or label == 'heldout_exact_or_near_match' else 'NEEDS_REVIEW',
                              'reason': label, 'signals': signals, 'original_record_sha256': digest_bytes(json_bytes(row))})
                continue
            locators[ident] = {**label, 'previous_split': split}
            candidates.append(fixed)
    splits = split_groups(group_rows(candidates, locators), locators)
    split_errors(splits, locators)
    cases = []
    for row in splits['validation']:
        case = validation_case(row, locators[row['id']], originals[row['id']])
        if case is not None and all(lexical.match(m['content']) is None
                                    and not semantic.match('candidate', m['content'], case['source_group'])
                                    for m in case['messages'] if m['role'] == 'user'):
            cases.append(case)
    needs_review = sum(item['status'] == 'NEEDS_REVIEW' for item in queue)
    coverage = validation_summary(splits['validation'], locators, cases, needs_review)
    training = training_summary(splits['train'], locators)
    blockers = coverage['warnings'] + training['warnings']
    if not holdout:
        blockers.append('Thiếu holdout độc lập mới.')
    quality = {'input_rows': len(originals), 'retained': len(candidates),
               'modified': sum(record['modified'] for record in locators.values()),
               'retained_unchanged': sum(not record['modified'] for record in locators.values()),
               'quarantined': len(queue), 'needs_review': needs_review,
               'known_wrong_removed': len(KNOWN_WRONG.keys() & originals.keys())}
    payload = {name + '.jsonl': emit(rows) for name, rows in splits.items()}
    payload.update({'validation_cases.jsonl': emit(cases), 'holdout.jsonl': emit(holdout.values()),
                    'review_queue.jsonl': emit(queue)})
    payload.update({name: content for name, content in old_payload.items() if name.startswith('LICENSE-') or name == 'ATTRIBUTION.txt'})
    payload['ATTRIBUTION.txt'] += (b'\nRepair v1 preserves original licensed records except the explicitly marked, source-preserving '
                                  b'citation and abstention normalization of project-authored examples. The new project-authored '
                                  b'holdout is evaluation-only.\n')
    verified = {'schema_version': 1, 'dataset': DATASET, 'data_mode': AUTO_CURATED_PILOT,
                'training_approval': 'AUTO_CURATED', 'status': 'DATA_NOT_READY' if blockers else 'READY_FOR_TRAINING',
                'readiness_blockers': blockers, 'source_archive_sha256': SOURCE_SHA256,
                'source_manifest_sha256': SOURCE_MANIFEST_SHA256, 'tokenizer_sha256': manifest['tokenizer_sha256'],
                'splits': {name: len(rows) for name, rows in splits.items()}, 'quality_counts': quality,
                'training_coverage': training, 'validation_coverage': coverage, 'records': locators,
                'sha256': {name: digest_bytes(blob) for name, blob in payload.items()},
                'validation_cases': {'count': len(cases), 'sha256': digest_bytes(payload['validation_cases.jsonl'])},
                'holdout': {'count': len(holdout), 'sha256': digest_bytes(payload['holdout.jsonl'])},
                'summary_by_source': dict(Counter(record['source'] for record in locators.values())),
                'limitations': ['Các mẫu giữ lại trải qua kiểm tra tự động và theo quy tắc cố định, chưa được người duyệt phê chuẩn.',
                                'Tạm cách ly toàn bộ MathDial và QASC khi chưa có oracle theo lượt hoặc bằng chứng suy luận đầy đủ.',
                                'So khớp bài theo nhóm nguồn, cụm từ và số liệu để bắt bản gần trùng. Không chứng minh được mọi cách diễn đạt lại.']}
    packed = {**payload, 'manifest.json': json_bytes(verified) + b'\n'}
    verify_payload(verified, payload)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x') as archive:
        for name, blob in sorted(packed.items()):
            archive.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    verify_repair_package(output)
    return {'status': verified['status'], 'splits': verified['splits'], 'quality_counts': quality,
            'readiness_blockers': blockers, 'training_coverage': training, 'validation_coverage': coverage,
            'validation_cases': verified['validation_cases'], 'holdout': verified['holdout'],
            'manifest_sha256': digest_bytes(packed['manifest.json']), 'zip_sha256': digest_bytes(output.read_bytes())}


def verify_repair_package(path):
    manifest, payload = read_package(path)
    return manifest, verify_payload(manifest, payload)


def verify_payload(manifest, payload):
    locators = manifest['records']
    if (manifest['dataset'] != DATASET or manifest['data_mode'] != AUTO_CURATED_PILOT
            or manifest['training_approval'] != 'AUTO_CURATED' or manifest['source_archive_sha256'] != SOURCE_SHA256
            or manifest['source_manifest_sha256'] != SOURCE_MANIFEST_SHA256):
        raise ValueError('Dataset repair không đúng định danh và chế độ đã khai báo.')
    splits = {name: rows_from(payload[name + '.jsonl']) for name in SPLITS}
    ids = {row['id'] for rows in splits.values() for row in rows}
    if (not all(splits.values()) or ids != locators.keys() or ids & KNOWN_WRONG.keys()
            or {name: len(rows) for name, rows in splits.items()} != manifest['splits']):
        raise ValueError('ID, số lượng hoặc nhãn sai đã biết trong các tập repair không hợp lệ.')
    split_errors(splits, locators)
    holdout, excluded_cases = package_cases()
    if list(holdout.values()) != rows_from(payload['holdout.jsonl']):
        raise ValueError('Holdout độc lập đã thay đổi.')
    lexical, semantic = heldout_index(Path(__file__).resolve().parent, excluded_cases)
    for rows in splits.values():
        for row in rows:
            label = locators[row['id']]
            if label['source'] in (DIAL, QASC) or detect_overlap(row, label, lexical, semantic):
                raise ValueError(f'Mẫu cách ly hoặc gần trùng holdout: {row["id"]}.')
            if row['task_type'] == 'practice':
                verified_practice(row, label)
            if 'reference_id' in label:
                citation = '[V2DOC-' + label['reference_id'] + ']'
                actual = row['messages'][1]['content'].removeprefix(citation + ' ').split('\n\n', 1)[0]
                if (digest_bytes(actual.encode()) != label['document_sha256']
                        or any(set(re.findall(r'\[V2DOC-[A-Z0-9]+\]', x['content'])) != {citation}
                               for x in row['messages'][2::2])
                        or ('grounded_abstention' in label['capabilities']) != ('[[FINAL: UNKNOWN]]' in row['messages'][-1]['content'])):
                    raise ValueError(f'Mẫu trích dẫn không khớp tư liệu: {row["id"]}.')
    cases = rows_from(payload['validation_cases.jsonl'])
    for key, items, name in (('validation_cases', cases, 'validation_cases.jsonl'), ('holdout', holdout, 'holdout.jsonl')):
        if manifest[key] != {'count': len(items), 'sha256': digest_bytes(payload[name])}:
            raise ValueError(f'Checksum hoặc số ca {key} không khớp.')
    validation_ids = set()
    for case in cases:
        label = locators[case['source']['record_id']]
        if (label['split'] != 'validation' or label['source_group'] != case['source_group'] or case['id'] in excluded_cases
                or case['id'] != 'repair-val-' + case['source']['record_id'] or case['id'] in validation_ids
                or any(lexical.match(m['content']) is not None or semantic.match('candidate', m['content'], case['source_group'])
                       for m in case['messages'] if m['role'] == 'user')):
            raise ValueError('Validation oracle dùng sai split hoặc chồng lấn holdout.')
        validation_ids.add(case['id'])
    queue = rows_from(payload['review_queue.jsonl'])
    queue_ids = {row['id'] for row in queue}
    quality = manifest['quality_counts']
    needs_review = sum(row['status'] == 'NEEDS_REVIEW' for row in queue)
    if (len(queue_ids) != len(queue) or queue_ids & ids or not KNOWN_WRONG.keys() <= queue_ids
            or any(row['status'] not in ('NEEDS_REVIEW', 'QUARANTINED') for row in queue)
            or quality != {'input_rows': len(ids) + len(queue), 'retained': len(ids), 'quarantined': len(queue),
                           'modified': sum(row['modified'] for row in locators.values()), 'needs_review': needs_review,
                           'retained_unchanged': sum(not row['modified'] for row in locators.values()),
                           'known_wrong_removed': len(KNOWN_WRONG)}):
        raise ValueError('Mẫu bị loại, đang chờ duyệt hoặc số liệu chất lượng không khớp.')
    coverage = validation_summary(splits['validation'], locators, cases, needs_review)
    training = training_summary(splits['train'], locators)
    blockers = coverage['warnings'] + training['warnings'] + ([] if holdout else ['Thiếu holdout độc lập mới.'])
    if (manifest['status'] != ('DATA_NOT_READY' if blockers else 'READY_FOR_TRAINING')
            or manifest['readiness_blockers'] != blockers or manifest['validation_coverage'] != coverage
            or manifest['training_coverage'] != training):
        raise ValueError('Tình trạng dữ liệu và độ phủ train/validation không khớp kết quả kiểm tra.')
    return splits


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), ensure_ascii=False, sort_keys=True))
