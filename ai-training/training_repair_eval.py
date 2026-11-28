"""Versioned CPU scoring for the repaired training foundation."""

import argparse
import hashlib
import json
import re
import zipfile
from collections import Counter
from pathlib import Path
from statistics import mean

from benchmark import parse_json, valid_practice_json
from benchmark_v2 import (
    FINAL_LINE,
    HINT_CONCLUSION,
    NOISE,
    NUMBER,
    SOURCE_ID,
    evaluate_response,
    expression,
    final_value,
    normalized,
    number,
    phrase_found,
)
from final_evaluation import final_comparison
from final_holdout import generate_cases

SCORER_VERSION = 'ai-study-training-foundation-evaluator/2.0.0'
HISTORICAL_REPORT_SHA = '09b67753c898cbf78e0e3267d4e8a4e111e516be7363a5da218239210669facc'
HISTORICAL_ARCHIVE_SHA = 'c358fc3cfaa0cf61d281db9220350e90dc460b1b3c8efb695059710dbf0057ae'
METRICS = ('answer_correct', 'format_valid', 'instruction_following', 'pedagogy_quality', 'practice_verified', 'usable')
PRACTICE_FIELDS = {'prompt', 'options', 'correct_option_index', 'explanation'}
ANSWER_PREFIX = re.compile(
    r'^(?:answer|final answer|final result|result|output|đáp án|đáp số|kết quả|kết luận|respuesta|réponse)\s*[:=]\s*',
    re.IGNORECASE,
)
FULL_FENCE = re.compile(r'^```(?:json|text)?[ \t]*\n([\s\S]*?)\n```$', re.IGNORECASE)
OUTPUT_HEADING = re.compile(r'^(?:#+\s*)?(?:printed (?:list|output)|output|danh sách được in|kết quả in)\s*:\s*$',
                            re.IGNORECASE)
UNKNOWN_TEXT = re.compile(
    r'\b(?:cannot be determined|can not be determined|not enough information|insufficient information|'
    r'không (?:thể|đủ dữ kiện để) xác định|không đủ (?:dữ kiện|thông tin))\b', re.IGNORECASE,
)
INTEGER = re.compile(r'[-−+]?\d{1,9}')
EQUATION_RHS = re.compile(r'^\s*([-−+]?\d{1,9}(?:[.,]\d{1,9}|\s*/\s*\d{1,9})?)\s*(?P<tail>\.[ \t\r\n]+[\s\S]*|\.)?\s*$')


def _unmark(value):
    value = value.strip()
    for mark in ('**', '__', '`'):
        if value.startswith(mark) and value.endswith(mark) and len(value) > 2 * len(mark):
            return value[len(mark):-len(mark)].strip()
    return value


def _typed_answer(kind, token):
    if token is None:
        return None
    token = _unmark(token).rstrip('.').strip()
    if kind == 'number':
        value = number(token)
        return str(value) if value is not None else None
    if kind == 'list':
        try:
            value = parse_json(token)
        except ValueError:
            return None
        return value if type(value) is list and all(type(item) is int for item in value) else None
    if kind == 'text' and token and len(token.split()) <= 8 and not any(mark in token for mark in '[]{}<>'):
        return normalized(token)
    return None


def _corroborated_list(lines, malformed):
    """Recover scalar values only when a labeled flat list corroborates a malformed array wrapper."""
    try:
        nested = parse_json(malformed)
    except ValueError:
        return None
    if not (type(nested) is list and len(nested) == 1 and type(nested[0]) is list
            and all(type(item) is str and INTEGER.fullmatch(item) for item in nested[0])):
        return None
    values = [int(item.replace('−', '-')) for item in nested[0]]
    labeled = [_typed_answer('list', lines[i + 1]) for i, line in enumerate(lines[:-1]) if OUTPUT_HEADING.fullmatch(line.strip())]
    return values if labeled == [values] else None


def _extract_answer(check, response, strict_value):
    kind = check['kind']
    if strict_value is not None:
        return _typed_answer(kind, strict_value), 'strict_marker'
    fence = FULL_FENCE.fullmatch(response.strip())
    body = fence[1] if fence else response
    lines = [line for line in body.strip().splitlines() if line.strip()]
    if not lines:
        return None, None
    candidate = _unmark(lines[-1])
    if (wrapped := FINAL_LINE.fullmatch(candidate)) and sum('[[final:' in line.casefold() for line in lines) == 1:
        return _typed_answer(kind, wrapped[1]), 'wrapped_marker'
    if (prefix := ANSWER_PREFIX.match(candidate)) and sum(bool(ANSWER_PREFIX.match(line.strip())) for line in lines) == 1:
        return _typed_answer(kind, candidate[prefix.end():]), 'explicit_answer_line'
    if kind == 'number' and candidate.count('=') == 1:
        left, right = candidate.split('=')
        if expression(left) is not None:
            return _typed_answer(kind, right), 'terminal_equation_rhs'
    if kind == 'text' and check.get('insufficient') and UNKNOWN_TEXT.search(candidate):
        return normalized('UNKNOWN'), 'explicit_abstention'
    if kind == 'list' and (corroborated := _corroborated_list(lines, candidate)) is not None:
        return corroborated, 'corroborated_list_wrapper'
    if kind != 'text' or len(lines) == 1:
        return _typed_answer(kind, candidate), 'bare_terminal_value'
    return None, None


def _evidence_flags(case, response, cap_reached):
    flags = []
    if not response.strip():
        return ['empty_response']
    user = next((msg['content'] for msg in reversed(case.get('messages', [])) if msg['role'] == 'user'), '')
    copy = normalized(response)
    if len(copy.split()) >= 12 and copy in normalized(user):
        flags.append('prompt_echo')
    repeated = Counter(
        normalized(unit) for unit in re.split(r'\n+|(?<=[.!?])\s+', response) if len(unit.split()) >= 4
    )
    if max(repeated.values(), default=0) >= 3:
        flags.append('repetition')
    if cap_reached and ('repetition' in flags or not final_value(response)[0] and case['check']['kind'] != 'practice'):
        flags.append('truncated')
    return flags


def _practice_oracle(check, response):
    stripped = response.strip()
    wrapped = FULL_FENCE.fullmatch(stripped)
    try:
        obj = parse_json(wrapped[1] if wrapped else stripped)
    except ValueError:
        return False, False, None, None, False, None, False
    if type(obj) is not dict:
        return False, False, None, None, False, None, False
    oracle = number(str(check['answer']))
    reference = expression(check['equation'])
    if oracle is None or reference is None or reference[0] != oracle:
        raise ValueError('Practice fixture has no consistent arithmetic oracle.')
    options = obj.get('options')
    index = obj.get('correct_option_index')
    explanation = obj.get('explanation')
    quantities = []
    if type(options) is list:
        quantities = [number(choice.strip()) if isinstance(choice, str) and INTEGER.fullmatch(choice.strip()) else None
                      for choice in options]
    option_values_ok = len(quantities) == 4 and None not in quantities and len(set(quantities)) == 4
    selected = quantities[index] if type(index) is int and 0 <= index < len(quantities) else None
    answer_correct = selected == oracle if selected is not None else None
    schema_ok = (set(obj) == PRACTICE_FIELDS and valid_practice_json(json.dumps(obj)) and option_values_ok
                 and isinstance(explanation, str) and bool(explanation.strip()))
    prompt = obj.get('prompt')
    prompt_ok = isinstance(prompt, str) and normalized(prompt) == normalized(check['question'])
    reasoning = None
    equation_only = False
    if isinstance(explanation, str) and explanation.count('=') == 1:
        left, right = explanation.split('=')
        actual = expression(left)
        rhs = EQUATION_RHS.fullmatch(right)
        if actual is not None and rhs is not None:
            reasoning = actual == reference and number(rhs[1]) == oracle
            equation_only = rhs['tail'] is None
    format_ok = schema_ok and wrapped is None
    instructed = prompt_ok and equation_only
    verified = format_ok and instructed and answer_correct is True and reasoning is True and quantities.count(oracle) == 1
    wrong_index = selected is not None and selected != oracle and oracle in quantities
    return format_ok, instructed, answer_correct, reasoning, verified, str(selected) if selected is not None else None, wrong_index


def _rubric_quality(case, supplied):
    if supplied is None:
        return None
    rubric = case.get('rubric', {})
    if not rubric or type(supplied) is not dict or supplied.keys() != rubric.keys() or any(
        type(value) is not int or not 0 <= value <= 2 for value in supplied.values()
    ):
        raise ValueError('Human rubric requires every named criterion and integer scores from 0 to 2.')
    return supplied.get('teaching_quality', mean(supplied.values()))


def score_response(case, response, *, cap_reached=False, rubric_scores=None):
    """Separate objective evidence, protocol conformance and supplied human rubric scores."""
    check = case['check']
    kind = check['kind']
    flags = _evidence_flags(case, response, cap_reached)
    pedagogy_quality = _rubric_quality(case, rubric_scores)
    format_valid = answer_correct = follow = practice_verified = reasoning = extracted = method = None
    legacy_signals = None
    if kind == 'practice':
        format_valid, follow, answer_correct, reasoning, practice_verified, extracted, wrong_index = _practice_oracle(check, response)
        method = 'selected_option' if extracted is not None else None
        if not practice_verified:
            flags.append('invalid_practice')
        if wrong_index:
            flags.append('wrong_practice_index')
        if cap_reached and not format_valid:
            flags.append('truncated')
    elif kind == 'hint':
        gold = number(str(check['answer']))
        if any(number(token.group()) == gold for token in NUMBER.finditer(response) if gold is not None) or any(
            phrase_found(response, spelling) for spelling in check.get('answer_words', [])
        ):
            flags.append('answer_leak')
        cues = check.get('signals', [])
        legacy_signals = any(phrase_found(response, cue) for cue in cues) if cues else None
        follow = bool(4 <= len(response.split()) <= 60 and not HINT_CONCLUSION.search(response) and not NOISE.match(response)
                      and 'answer_leak' not in flags)
    else:
        explicit, rationale = final_value(response)
        typed = _typed_answer(kind, explicit)
        format_valid = typed is not None and explicit == _unmark(explicit)
        if format_valid and kind == 'number':
            format_valid = number(explicit) is not None
        if format_valid and kind == 'list':
            try:
                format_valid = parse_json(explicit) == typed
            except ValueError:
                format_valid = False
        extracted, method = _extract_answer(check, response, explicit)
        gold = check['answer']
        expected = _typed_answer(kind, str(gold)) if kind != 'list' else gold
        if extracted is not None and 'prompt_echo' not in flags:
            answer_correct = extracted == expected
        else:
            extracted = method = None
        legacy_signals = evaluate_response(case, response).get('pedagogy_signals')
        # An answer alone cannot prove the explanations asked in this benchmark.
        follow = bool(rationale.strip())
        if explicit is None and method is not None and len(response.strip().splitlines()) == 1:
            follow = False
        if 'source_id' in check:
            source = check['source_id'].casefold()
            cited = {match.group().casefold() for match in SOURCE_ID.finditer(response)}
            follow = follow and source in cited
            if source not in cited:
                flags.append('missing_citation')
            if cited - {source}:
                flags.append('fabricated_source')
            if check.get('insufficient') and answer_correct is False:
                flags.append('unsupported_answer')
            if check.get('insufficient') and not re.sub(SOURCE_ID, '', rationale).strip():
                follow = False
    if answer_correct is False:
        flags.append('wrong_answer')
    if {'empty_response', 'prompt_echo', 'repetition', 'truncated'} & set(flags):
        follow = False
    reviewed_pass = rubric_scores is not None and all(value == 2 for value in rubric_scores.values())
    unusable = (bool(flags) or answer_correct is False or format_valid is False or follow is False
                or practice_verified is False or (rubric_scores is not None and not reviewed_pass))
    known_objective = kind == 'hint' or answer_correct is True
    usable = False if unusable else (True if known_objective and follow and reviewed_pass else None)
    return {
        'answer_correct': answer_correct, 'format_valid': format_valid, 'instruction_following': follow,
        'pedagogy_quality': pedagogy_quality, 'practice_verified': practice_verified, 'usable': usable,
        'pedagogy_signals': legacy_signals, 'practice_reasoning_correct': reasoning,
        'critical_errors': sorted(set(flags)), 'answer_extraction': method, 'extracted_answer': extracted,
        'cap_reached': cap_reached, 'rubric_status': 'reviewed' if rubric_scores is not None else 'pending',
    }


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def historical_rescore(report_path, zip_path):
    raw = report_path.read_bytes()
    archive_bytes = zip_path.read_bytes()
    if _sha(raw) != HISTORICAL_REPORT_SHA or _sha(archive_bytes) != HISTORICAL_ARCHIVE_SHA:
        raise ValueError('Historical evidence differs from the frozen Final artifacts.')
    report = parse_json(raw)
    with zipfile.ZipFile(zip_path) as archive:
        rows = archive.read('evaluation.jsonl').splitlines()
    loaded = {case['id']: case for case in map(parse_json, rows)}
    cases = generate_cases()
    if len(rows) != 32 or loaded != cases or list(loaded) != list(cases):
        raise ValueError('Historical holdout differs from the frozen case oracles.')
    saved = report['per_question']
    if saved.keys() != cases.keys():
        raise ValueError('Historical report does not contain every frozen case.')
    reproducible = final_comparison(cases, [saved[case]['base'] for case in cases], [saved[case]['final'] for case in cases],
                                    report['provenance'], report['provenance']['adapter_manifest_sha256'])
    if reproducible['selection']['evaluation_summary'] != report['selection']['evaluation_summary']:
        raise ValueError('Legacy evaluator could not reproduce the historical scores.')
    totals = {variant: {metric: Counter() for metric in METRICS} for variant in ('base', 'final')}
    objective = {variant: Counter() for variant in totals}
    evidence = {}
    recovered = {'base': [], 'final': []}
    for ident, case in cases.items():
        entry = saved[ident]
        evidence[ident] = {'category': case['category'], 'language': case['language'], 'variants': {}}
        for variant in totals:
            old = entry[variant]
            score = score_response(case, old['response'], cap_reached=old['cap_reached'])
            if old['automatic_checks'].get('accuracy') is False and score['answer_correct'] is True:
                recovered[variant].append(ident)
            if case['check']['kind'] == 'hint':
                objective[variant]['not_applicable'] += 1
            else:
                objective[variant][{True: 'correct', False: 'incorrect', None: 'unresolved'}[score['answer_correct']]] += 1
            for key in METRICS:
                value = score[key]
                totals[variant][key]['unknown_or_not_applicable' if value is None else str(value).lower()] += 1
            evidence[ident]['variants'][variant] = {'historical_automatic_checks': old['automatic_checks'],
                                                     'score': score, 'response': old['response']}
    return {
        'scorer_version': SCORER_VERSION, 'historical_report_sha256': _sha(raw),
        'historical_zip_sha256': _sha(archive_bytes), 'holdout_only': True, 'responses_rescored': 64,
        'historical_accuracy': report['selection']['evaluation_summary']['paired_accuracy'],
        'scores': totals, 'objective_answer_counts': objective,
        'historical_failure_new_content_pass': recovered, 'per_question': evidence,
        'limitations': [
            'Unknown content was not counted as correct. Pending rubric and nonapplicable dimensions are reported.',
            'Format recovery uses explicit bounded markers and terminal answers, not a search for the gold anywhere in the text.',
            'A cap-reached response with repetition or missing required output is flagged as likely truncated, without inferring its missing text.',
            'Rubric-quality and usability cannot be certified without a reviewed rubric. This is not a new model run.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = historical_rescore(args.report, args.archive)
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write('\n')
    print(json.dumps({key: result[key] for key in ('scorer_version', 'responses_rescored', 'historical_accuracy', 'objective_answer_counts', 'scores',
                                                   'historical_failure_new_content_pass')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
