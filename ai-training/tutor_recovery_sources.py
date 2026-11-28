"""Recover a small, independently checked subset of the pinned Repair v1 exclusions."""

import re
from copy import deepcopy

from benchmark import parse_json
from benchmark_v2 import FINAL, RUBRIC, SYSTEM, source_reply
from curate_v2 import DIAL, LOCAL, checked_expression
from dataset import SPLITS, record_error
from final_dataset import ORIGINAL, QASC, arithmetic, check_practice
from train_sft import digest_bytes, json_bytes
from training_repair_data import KNOWN_WRONG, mathdial_review, rows_from

# These are receipts for the specific source records examined, not a rule to trust every
# reply from the same dataset. Verification below still checks the claimed answer.
GROUNDED_RECORDS = {
    'v21-vi-recycling-room': '96e7accaa7531e62b2d49700886702691852506f9adfc349bb471e694f66f17d',
    'v2-rule-fictional-field-record-vi-01': 'f9b6097b0c2b6d9e31a9f7697a36d60ef5c89bdbd8dac5b3c2741db2707f89c5',
    'v2-rule-fictional-light-log-vi-02': '04ad58c2e8ed76d26b1dcb4c2c13065eda6b966d4194cb9194ff1601730a9b28',
    'v2-rule-fictional-light-log-en-02': '7333148a3472c80537063faa3e8e44535c36d61af269e3f15998b303e104b3b8',
}
ALGEBRA_RECORDS = {
    'oa-bbb1a977-2920-4206-99bd-5847f553f471': ('a570d3cacbce00f21b4c863ff57819249ba5161d63cfc83412cbe269946cbcfd',
                                               '2x - 5 = 1', ('2x = 6', 'x = 3'), 3),
    'oa-83089338-aec5-4025-a2b1-1aa3ce088a47': ('5e9bdc950e62dfe5be6be0857f5d7a77617d8d730dd24389f762c3783f34fefc',
                                               '2x+5 = 3x-1', ('5=x-1', '6=x', 'x=6'), 6),
}
ADDITION_FEEDBACK = 'oa-0d475d7e-8ab0-43ca-9d0f-7f492b08d5a7'
ADDITION_SHA256 = 'a14bf680ef903b3261984ff68f6934d910f0c3ad78ecd7606c972c927e179937'
SIMPLE_EQUATION = re.compile(r'(?P<left>[\d x+\-]+)=(?P<right>[\d x+\-]+)\Z')


def record_hash(row):
    return digest_bytes(json_bytes(row))


def ground_source(row, original):
    """Cite the exact original passage and recover only its literal value or bounded calculation."""
    if original['source'] not in {LOCAL, ORIGINAL} or record_hash(row) != GROUNDED_RECORDS[row['id']]:
        raise ValueError('grounded source receipt mismatch')
    row = deepcopy(row)
    lang = original['language']
    turns = row['messages']
    rule = original['rule']
    snippets = turns[1]['content'].split('\n\n', 2)
    if rule == 'recycling-room':
        _, document, question = snippets
        gold = 'thứ Hai đầu tháng'
        if gold not in document or gold not in turns[2]['content'] or 'ki-lô-gam' in document:
            raise ValueError('literal or missing field does not match the recycling fixture')
        missing_question = turns[3]['content']
    else:
        document, instruction = snippets
        question = instruction.splitlines()[-1]
        missing_question = None
        if rule == 'fictional-field-record':
            if 'năm xây dựng' in document or re.search(r'\b\d{4}\b', document) or 'năm xây dựng' not in question:
                raise ValueError('year in the field record is not established as missing')
            gold, missing_question = None, question
        elif rule == 'fictional-light-log':
            before, after = map(int, re.findall(r'\b(\d+) lux\b', document))
            gold = before - after
            if arithmetic(turns[2]['content'].replace('−', '-')) != [gold]:
                raise ValueError('light reading differences do not match the passage')
        else:
            raise ValueError('unsupported grounded rule')
    reference_id = digest_bytes(document.encode())[:12].upper()
    citation = f'[V2DOC-{reference_id}]'
    cite_instruction = (f'Chỉ dùng đoạn trích và trích dẫn {citation}.' if lang == 'vi'
                        else f'Use only the excerpt and cite {citation}.')
    turns[1]['content'] = f'{citation} {document}\n\n{question}\n{cite_instruction}'
    if gold is not None:
        turns[2]['content'] += f' {citation}'
    if missing_question is not None:
        turns[-2]['content'] += '\nNếu thiếu dữ kiện, kết thúc bằng [[FINAL: UNKNOWN]].'
        turns[-1]['content'] = f'Nguồn {citation} không cung cấp dữ kiện cần để trả lời.\n[[FINAL: UNKNOWN]]'
    caps = ({'grounded_answer'} if gold is not None else set()) | (
        {'grounded_abstention'} if missing_question is not None else set())
    evidence = {'kind': 'pinned_project_grounding', 'answer': gold, 'question': question,
                'missing_question': missing_question, 'reference_id': reference_id,
                'document_sha256': digest_bytes(document.encode())}
    return row, caps, evidence


def linear_value(equation, value):
    match = SIMPLE_EQUATION.fullmatch(equation)
    if not match:
        raise ValueError('unsupported linear equation')

    def side(expression):
        terms = re.sub(r'(\d)x', r'\1*x', expression)
        return checked_expression(terms.replace('x', f'({value})'))

    return side(match['left']) - side(match['right'])


def verify_algebra(row):
    known_hash, equation, steps, gold = ALGEBRA_RECORDS[row['id']]
    prompt, answer = (turn['content'] for turn in row['messages'][1:])
    if record_hash(row) != known_hash or equation not in prompt or linear_value(equation, 0) == linear_value(equation, 1):
        raise ValueError('linear source receipt or unique solution missing')
    if linear_value(equation, gold) != 0 or any(step not in answer or linear_value(step, gold) != 0 for step in steps):
        raise ValueError('linear response contradicts its exact oracle')
    return {'kind': 'affine_substitution', 'answer': gold, 'equation': equation, 'checked_steps': list(steps)}


def verify_addition_feedback(row):
    prompt, answer = (turn['content'] for turn in row['messages'][1:])
    examples = [tuple(map(int, values)) for values in re.findall(r'^(\d+) \+ (\d+) = (\d+)$', prompt, re.MULTILINE)]
    if record_hash(row) != ADDITION_SHA256 or len(examples) != 3:
        raise ValueError('correction source receipt mismatch')
    if any(submitted - (first + second) != 2 for first, second, submitted in examples):
        raise ValueError('correction pattern contradicts the shown equations')
    corrected = [first + second for first, second, _ in examples]
    if arithmetic(answer) != corrected or 'sumando 2 adicionales' not in answer:
        raise ValueError('correction does not explain or correct the observed error')
    return {'kind': 'integer_addition_correction', 'answer': corrected, 'observed_extra': 2}


def recover_one(row, locator):
    if row['id'] in GROUNDED_RECORDS:
        return ground_source(row, locator)
    if locator['source'] != 'OpenAssistant/oasst1':
        return None
    if row['id'] in ALGEBRA_RECORDS:
        return row, {'math', 'step_by_step'}, verify_algebra(row)
    if row['id'] == ADDITION_FEEDBACK:
        return row, {'math', 'error_feedback'}, verify_addition_feedback(row)
    return None


def classify_review(row, locator, prior):
    ident = row['id']
    source = locator['source']
    if ident in KNOWN_WRONG:
        return 'REJECTED', 'reasoning_error', '', 'Giữ loại trừ. Nhãn lịch sử chứa lập luận sai đã xác minh.', 1, [KNOWN_WRONG[ident]]
    if prior['reason'] == 'heldout_exact_or_near_match':
        return 'REJECTED', 'holdout_overlap', '', 'Giữ ngoài dữ liệu SFT và lựa chọn checkpoint.', 1, [prior['reason']]
    if source == QASC:
        try:
            raw = parse_json(row['messages'][-1]['content'])
            choices = re.findall(r'^\d\. (.+)$', row['messages'][-2]['content'], flags=re.MULTILINE)
            selected, expected = raw['correct_option_index'], locator['correct_option_index']
            if (type(selected) is int and type(expected) is int and selected != expected
                    and 0 <= selected < len(choices) and 0 <= expected < len(choices)):
                return ('REVIEW_REQUIRED', 'answer_error', choices[expected],
                        'Chỉ số lệch với khoá nguồn. Kiểm tra riêng phần suy luận và định dạng.', 1,
                        ['option_index_conflicts_with_source_key', 'inference_from_facts_unverified'])
            check_practice(row, locator)
            key = choices[selected]
        except (IndexError, KeyError, ValueError, TypeError):
            return 'REVIEW_REQUIRED', 'format_error', '', 'Đối chiếu lựa chọn, mã nguồn, dữ kiện và suy luận.', 1, ['source_key_not_verified']
        return ('REVIEW_REQUIRED', 'format_error', key,
                ('Đối chiếu kết luận với hai dữ kiện. Chỉ phân loại lại nếu quan hệ được chứng minh. '
                 'Không bổ sung trường Practice bằng suy đoán.'), 3,
                ['source_key_matches_literal_option', 'two_field_record_is_not_practice', 'inference_from_facts_unverified'])
    if source == DIAL:
        flags = list(prior.get('signals', []))
        try:
            for signal in mathdial_review(row, locator):
                if signal not in flags:
                    flags.append(signal)
        except (KeyError, ValueError, SyntaxError, ZeroDivisionError):
            flags.append({'signal': 'arithmetic_parse_unverified'})
        code = 'reasoning_error' if any('invalid_work' in item['signal'] for item in flags) else 'human_review_pending'
        if any(item['signal'] == 'arithmetic_parse_unverified' for item in flags):
            code = 'evidence_missing'
        return ('REVIEW_REQUIRED', code, locator.get('verified_final', ''),
                ('Kiểm tra từng lượt gia sư, lỗi của người học và thời điểm tiết lộ đáp án. '
                 'Đáp án gốc không chứng minh hội thoại đúng.'), 2 if flags else 4, flags)
    has_source_locator = any(key in locator for key in ('tree', 'row', 'rule'))
    code = 'human_review_pending' if has_source_locator and prior['reason'] == 'no_independent_label_evidence' else 'evidence_missing'
    return ('REVIEW_REQUIRED', code, '', 'Kiểm tra nội dung, tiếng Việt và cách hướng dẫn trước khi quyết định.',
            1 if locator['language'] == 'vi' else 3, [prior['reason']])


def recover_rows(original_manifest, original_payload, previous_queue):
    """Return rescued records, their provenance, and one decision for every prior queue ID."""
    original_rows = {row['id']: row for name in SPLITS for row in rows_from(original_payload[name + '.jsonl'])}
    recovered, locators, dispositions = [], {}, []
    seen = set()
    for prior in previous_queue:
        ident = prior['id']
        row = original_rows[ident]
        locator = original_manifest['records'][ident]
        source = original_manifest['sources'][locator['source']]
        if (ident in seen or prior['source'] != locator['source'] or prior['source_group'] != row['source_group']
                or prior['original_record_sha256'] != record_hash(row)
                or prior['old_split'] != locator['split'] or not source.get('license')):
            raise ValueError(f'Repair v1 provenance mismatch for {ident}')
        seen.add(ident)
        verified = None
        if ident not in KNOWN_WRONG and prior['reason'] != 'heldout_exact_or_near_match':
            verified = recover_one(row, locator)
        if verified is None:
            decision, category, answer, proposal, priority, evidence = classify_review(row, locator, prior)
        else:
            updated, capabilities, receipt = verified
            if updated['license'] != source['license'] or (locator['source'] not in {LOCAL, ORIGINAL} and not source.get('revision')):
                raise ValueError(f'Recovered record {ident} has inconsistent rights or revision evidence')
            if issue := record_error(updated):
                raise ValueError(f'Recovered record {ident} failed schema: {issue}')
            if locator['language'] == 'vi':
                capabilities.add('vietnamese')
            provenance = 'DERIVED_VERIFIED' if updated != row else 'SOURCE_VERIFIED'
            locators[ident] = {**locator, 'capabilities': sorted(capabilities), 'curation_review': 'AUTO_CURATED',
                               'evidence_status': provenance, 'modified': updated != row,
                               'record_sha256': record_hash(updated), 'original_record_sha256': record_hash(row),
                               'recovery_oracle': receipt, 'rights': source}
            recovered.append(updated)
            decision, category, answer, proposal, priority, evidence = (
                'RECOVERED', 'verified_attribute', receipt['answer'],
                'Đã xác minh tự động theo oracle ghi trong manifest.', 5, [receipt['kind']])
        dispositions.append({**prior, 'task_type': row['task_type'], 'language': locator['language'], 'decision': decision,
                             'issue_category': category, 'evidence': evidence, 'answer': answer,
                             'proposed_fix': proposal, 'review_priority': priority})
    return recovered, locators, dispositions


def validation_case_for_recovered(row, locator):
    rule = locator['recovery_oracle']
    language = locator['language']
    if rule['kind'] != 'pinned_project_grounding':
        # The v2 scorer supports English/Vietnamese wrappers. Spanish source labels remain
        # traceable SFT data but do not count toward validation-oracle coverage.
        return None
    question = rule['question']
    insufficient = rule['answer'] is None
    # For this specific multi-turn record, prioritize the otherwise scarce abstention family.
    if rule['missing_question'] is not None:
        question, insufficient = rule['missing_question'], True
    quote = row['messages'][1]['content'].split('\n\n', 1)[0]
    source_text = quote.split(' ', 1)[1]
    if digest_bytes(source_text.encode()) != rule['document_sha256']:
        raise ValueError('Recovered validation source checksum mismatch')
    gold = 'UNKNOWN' if insufficient else rule['answer']
    cue = ('thiếu dữ kiện' if language == 'vi' else 'missing information',) if insufficient else ()
    prompt, reference, check = source_reply(language, rule['reference_id'], source_text, question, gold, cue,
                                           missing=insufficient)
    return {'id': 'repair-val-' + row['id'], 'suite_version': 'qwen-tutor-repair-v2-validation',
            'category': 'missing_information' if insufficient else 'grounded', 'language': language,
            'subject': locator['subject'], 'source_group': row['source_group'],
            'messages': [{'role': 'system', 'content': SYSTEM[language]},
                         {'role': 'user', 'content': prompt + '\n' + FINAL[language]}],
            'reference': reference, 'rubric': RUBRIC, 'check': check,
            'source': {'origin': 'repair_validation', 'record_id': row['id'], 'oracle': rule['kind']}}
