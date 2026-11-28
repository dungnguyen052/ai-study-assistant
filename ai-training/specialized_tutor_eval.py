"""Paired CPU scoring for the specialized hint and error-correction experiment."""

from collections import Counter
from copy import deepcopy
from math import ceil, isfinite
from re import escape, fullmatch, search, sub
from statistics import median
from unicodedata import normalize

from benchmark_v2 import final_value, number_words, phrase_found
from evaluate import _digest, _is_sha256, benchmark_input_sha256, evaluation_config
from final_evaluation import QWEN_SPECIAL_TOKENS, paired_interval
from training_repair_eval import score_response

VERSION = 'qwen-specialized-eval-v1'
VARIANTS = ('base', 'base_tutor', 'fine_tuned')
STAGES = ('validation', 'holdout')
GENERATION_MAX_NEW_TOKENS = 384
TUTOR_PROMPT = {
    'vi': (
        'Bạn là gia sư. Trả lời bằng tiếng Việt và theo đúng mức trợ giúp người học yêu cầu. '
        'Nếu chỉ xin gợi ý, nêu một bước tiếp theo cụ thể để người học tự làm, không nêu đáp số '
        'hoặc hoàn tất phép tính. Khi sửa lỗi, chỉ ra bước sai, giải thích vì sao và hướng dẫn cách sửa. '
        'Kiểm tra đáp án và tuân thủ định dạng người học yêu cầu.'
    ),
    'en': (
        'You are a tutor. Reply in English and respect the requested level of help. For a hint only, '
        'give one actionable next step and withhold the answer and completed calculation. When correcting '
        'a mistake, identify the flawed step, explain why it is wrong, and show how to fix it. '
        'Verify the answer and follow the requested format.'
    ),
}
CAPABILITIES = ('hint_only', 'misconception', 'worked_steps', 'code_trace')
TUTOR_SKILLS = CAPABILITIES[:2]
RETENTION = CAPABILITIES[2:]
MIN_FAMILIES = dict(zip(CAPABILITIES, (8, 8, 4, 4), strict=True))
MIN_ENGLISH_PER_TUTOR_SKILL = 2
MIN_VIETNAMESE_SHARE = 0.50
MIN_TUTOR_DELTA = 0.10
MIN_RETENTION_DELTA = -0.05
MIN_DOMAIN_DELTA = -0.10
CRITICAL = {
    'answer_leak', 'wrong_answer', 'empty_response', 'prompt_echo', 'repetition', 'truncated',
    'fabricated_source', 'unsupported_answer', 'known_contradiction',
}


def suite_sha256(cases):
    return _digest(cases)


def prompt_cases(cases, variant):
    """A has no explicit system prompt; B and C use the very same tutoring prompt."""
    if variant not in VARIANTS:
        raise ValueError(f'Unknown evaluation arm: {variant!r}.')
    prompted = deepcopy(cases)
    for case in prompted.values():
        conversation = [turn for turn in case['messages'] if turn['role'] != 'system']
        if variant != 'base':
            conversation.insert(0, {'role': 'system', 'content': TUTOR_PROMPT[case['language']]})
        case['messages'] = conversation
    return prompted


def literal_text(value):
    replacements = str.maketrans({'×': '*', '÷': '/', '−': '-', '–': '-', '∗': '*'})
    return ' '.join(normalize('NFKC', value).translate(replacements).casefold().split())


def literal_match(response, patterns):
    # Symbol-sensitive so a minus, equality sign, or division is not erased by normalisation.
    body = literal_text(response)
    for pattern in patterns:
        rendered = literal_text(pattern)
        if fullmatch(r'[\d\s+*/.()=%-]+', rendered) and any(char in rendered for char in '+*/=%-'):
            exact = r'\s*'.join(escape(part) for part in sub(r'\s+', '', rendered))
            if search(r'(?<![\w.])' + exact + r'(?![\w])', body):
                return True
        elif rendered in body:
            return True
    return False


def cue_groups(case):
    truth = case.get('tutor_oracle', {})
    signals = case['check'].get('signals', [])
    return truth.get('required_cue_groups', [signals] if signals else [])


def suite_coverage(cases, stage):
    """Validate the suite contract without generation and report data sufficiency."""
    if stage not in STAGES or not cases:
        raise ValueError('Expected a nonempty validation or independent holdout suite.')
    groups = {skill: set() for skill in CAPABILITIES}
    languages, english = Counter(), Counter()
    for case_id, case in cases.items():
        category, language, family = case['category'], case['language'], case['source_group']
        roles = [turn['role'] for turn in case['messages']]
        if (case_id != case['id'] or case.get('evaluation_split') != stage or category not in CAPABILITIES
                or language not in TUTOR_PROMPT or not isinstance(family, str) or not family.strip()
                or not roles or roles not in (['system', 'user'], ['user'])):
            raise ValueError(f'{case_id}: inconsistent case ID, stage, prompt, category, language or family.')
        truth = case.get('tutor_oracle', {})
        check = case['check']
        expected_kinds = {'hint'} if category == 'hint_only' else {'number', 'list', 'text'}
        steps = cue_groups(case)
        if (check['kind'] not in expected_kinds or 'answer' not in check or not case.get('reference')
                or (category in TUTOR_SKILLS and not steps)
                or any(not isinstance(group, list) or not group or any(
                    not isinstance(cue, str) or not cue.strip() for cue in group
                ) for group in steps)
                or any(not isinstance(truth.get(key, []), list) or any(
                    not isinstance(value, str) or not value.strip() for value in truth.get(key, [])
                ) for key in ('forbidden_forms', 'contradiction_forms'))):
            raise ValueError(f'{case_id}: missing or invalid answer oracle or tutoring cues.')
        groups[category].add(family)
        languages[language] += 1
        if language == 'en':
            english[category] += 1
    family_counts = {category: len(families) for category, families in groups.items()}
    blocked = [f'{key}: {family_counts[key]}/{minimum} independent families'
               for key, minimum in MIN_FAMILIES.items() if family_counts[key] < minimum]
    blocked.extend(f'{key}: {english[key]}/{MIN_ENGLISH_PER_TUTOR_SKILL} English cases'
                   for key in TUTOR_SKILLS if english[key] < MIN_ENGLISH_PER_TUTOR_SKILL)
    vi_share = languages['vi'] / len(cases)
    if vi_share < MIN_VIETNAMESE_SHARE:
        blocked.append(f'Vietnamese share {vi_share:.1%} below {MIN_VIETNAMESE_SHARE:.0%}')
    return {'count': len(cases), 'families_by_capability': family_counts, 'language_counts': dict(languages),
            'english_by_tutor_skill': {key: english[key] for key in TUTOR_SKILLS}, 'blockers': blocked}


def score_case(case, response, *, cap_reached=False):
    """Expose objective answers and the observable parts of the tutoring rubric separately."""
    check = case['check']
    is_hint = case['category'] == 'hint_only'
    if is_hint and type(check['answer']) is int and 20 <= check['answer'] <= 69:
        words = [word for lang in TUTOR_PROMPT for word in number_words(check['answer'], lang)]
        case = {**case, 'check': {**check, 'answer_words': sorted({*check.get('answer_words', []), *words})}}
    scored = score_response(case, response, cap_reached=cap_reached)
    flags = set(scored['critical_errors']) & CRITICAL
    truth = case.get('tutor_oracle', {})
    final_marker, rationale = final_value(response)
    if is_hint and literal_match(response, truth.get('forbidden_forms', [])):
        flags.add('answer_leak')
    elif literal_match(rationale, truth.get('contradiction_forms', [])):
        flags.add('known_contradiction')
    groups = cue_groups(case)
    cues = [any(phrase_found(rationale, clue) for clue in choices) for choices in groups]
    rubric_cues = bool(cues) and all(cues)
    following = scored['instruction_following'] is True and not flags
    if is_hint:
        following = following and final_marker is None
    else:
        following = following and scored['format_valid'] is True
    return {
        'answer_correct': scored['answer_correct'],
        'answer_status': ('not_applicable' if is_hint else
                          {True: 'correct', False: 'incorrect', None: 'unresolved'}[scored['answer_correct']]),
        'format_valid': scored['format_valid'],
        'instruction_following': following,
        'observable_rubric_cues': rubric_cues if groups else None,
        'detected_answer_leak': 'answer_leak' in flags if is_hint else None,
        'hint_useful_and_safe': following and rubric_cues if is_hint else None,
        'misconception_corrected': (
            following and rubric_cues and scored['answer_correct'] is True
            if case['category'] == 'misconception' else None
        ),
        'retention_correct': scored['answer_correct'] is True and not flags if case['category'] in RETENTION else None,
        'critical_errors': sorted(flags),
    }


def checked_runs(cases, runs):
    """Reject incompatible logs before scoring. The extra prompt is controlled in B versus C."""
    if set(runs) != set(VARIANTS):
        raise ValueError('Expected complete A, B and C arms.')
    indexed = {}
    configuration = evaluation_config(GENERATION_MAX_NEW_TOKENS)
    for variant in VARIANTS:
        setup = prompt_cases(cases, variant)
        definition = _digest(setup)
        benchmark = benchmark_input_sha256(setup)
        indexed[variant] = {}
        for row in runs[variant]:
            case_id = row.get('case_id')
            if (case_id not in cases or case_id in indexed[variant] or row.get('variant') != variant
                    or row.get('benchmark_input_sha256') != benchmark
                    or row.get('benchmark_definition_sha256') != definition
                    or row.get('generation_config') != configuration
                    or row.get('special_tokens') != QWEN_SPECIAL_TOKENS
                    or not row.get('cuda_hardware') or not isinstance(row.get('response'), str)
                    or not all(_is_sha256(row.get(key)) for key in (
                        'effective_generation_sha256', 'input_ids_sha256', 'input_encoding_sha256'
                    ))
                    or type(row.get('input_tokens')) is not int
                    or not 0 < row['input_tokens'] <= configuration['max_input_tokens']
                    or type(row.get('output_tokens')) is not int
                    or not 0 <= row['output_tokens'] <= configuration['max_new_tokens']
                    or row.get('cap_reached') is not (row['output_tokens'] == configuration['max_new_tokens'])
                    or type(row.get('latency_ms')) not in {int, float}
                    or not isfinite(row['latency_ms']) or row['latency_ms'] < 0):
                raise ValueError(f'{variant}/{case_id}: incomplete or incompatible generation evidence.')
            indexed[variant][case_id] = row
        if indexed[variant].keys() != cases.keys():
            raise ValueError(f'{variant}: wrong number of measured cases.')
    first = next(iter(indexed['base'].values()))
    for case_id in cases:
        b, c = indexed['base_tutor'][case_id], indexed['fine_tuned'][case_id]
        if any(b[key] != c[key] for key in ('input_ids_sha256', 'input_encoding_sha256', 'input_tokens')):
            raise ValueError(f'{case_id}: B and C used different token inputs.')
        for variant in VARIANTS:
            row = indexed[variant][case_id]
            if any(row[key] != first[key] for key in ('effective_generation_sha256', 'cuda_hardware')):
                raise ValueError(f'{variant}/{case_id}: generation settings or GPU hardware differs.')
    return indexed


def rates_for_pair(cases, scored, first, second):
    observations = {name: [] for name in ('content', 'instruction', 'tutoring', *CAPABILITIES, 'retention')}
    for case_id, case in cases.items():
        category = case['category']
        a, b = scored[first][case_id], scored[second][case_id]
        fields = {'instruction': 'instruction_following'}
        if category != 'hint_only':
            fields['content'] = 'answer_correct'
        if category in TUTOR_SKILLS:
            field = 'hint_useful_and_safe' if category == 'hint_only' else 'misconception_corrected'
            fields.update({category: field, 'tutoring': field})
        else:
            fields.update({category: 'retention_correct', 'retention': 'retention_correct'})
        for metric, field in fields.items():
            observations[metric].append((case['source_group'], a[field] is True, b[field] is True))
    return {key: paired_interval(values) for key, values in observations.items()}


def measured_summary(indexed, scored):
    summary = {}
    for variant, rows in indexed.items():
        latencies = sorted(row['latency_ms'] for row in rows.values())
        outcomes = scored[variant].values()
        contents = Counter(item['answer_status'] for item in outcomes)
        leaks = sum(row['detected_answer_leak'] is True for row in outcomes)
        summary[variant] = {
            'latency_ms': {'median': median(latencies), 'p95': latencies[ceil(.95 * len(latencies)) - 1]},
            'output_tokens_median': median(row['output_tokens'] for row in rows.values()),
            'cap_hits': sum(row['cap_reached'] for row in rows.values()),
            'answer_outcomes': dict(contents), 'hint_leaks': leaks,
            'critical_errors': dict(Counter(flag for row in outcomes for flag in row['critical_errors'])),
        }
    return summary


def score_experiment(cases, runs, *, stage, expected_suite_sha256):
    """Compare A/B/C observations without changing checkpoint or acceptance data."""
    coverage = suite_coverage(cases, stage)
    fingerprint = suite_sha256(cases)
    if fingerprint != expected_suite_sha256:
        raise ValueError(f'{stage}: evaluation definition does not match the pinned suite.')
    indexed = checked_runs(cases, runs)
    scored = {variant: {key: score_case(case, indexed[variant][key]['response'],
                                        cap_reached=indexed[variant][key]['cap_reached'])
                        for key, case in cases.items()} for variant in VARIANTS}
    comparisons = {'B_vs_A': rates_for_pair(cases, scored, 'base', 'base_tutor'),
                   'C_vs_B': rates_for_pair(cases, scored, 'base_tutor', 'fine_tuned')}
    measures = comparisons['C_vs_B']
    critical = {}
    for key in cases:
        regressions = set(scored['fine_tuned'][key]['critical_errors']) - set(scored['base_tutor'][key]['critical_errors'])
        if regressions:
            critical[key] = sorted(regressions)
    summary = measured_summary(indexed, scored)

    def meets(metric, threshold):
        difference = measures[metric]['delta']
        return difference is not None and difference >= threshold

    gates = {
        'minimum_paired_coverage': not coverage['blockers'],
        'tutor_gain': meets('tutoring', MIN_TUTOR_DELTA) and all(meets(skill, 0) for skill in TUTOR_SKILLS),
        'knowledge_retained': meets('retention', MIN_RETENTION_DELTA) and all(
            meets(skill, MIN_DOMAIN_DELTA) for skill in RETENTION
        ),
        'no_added_critical_errors': not critical,
        'no_detected_hint_answer_leaks': summary['fine_tuned']['hint_leaks'] == 0,
    }
    return {
        'version': VERSION, 'stage': stage, 'suite_sha256': fingerprint, 'coverage': coverage,
        'qualified': all(gates.values()), 'gates': gates, 'comparisons': comparisons,
        'variants': summary, 'new_critical_errors': critical, 'samples': indexed, 'per_case_checks': scored,
        'criteria': {'tutor_delta_min': MIN_TUTOR_DELTA, 'tutor_per_skill_delta_min': 0,
                     'retention_delta_min': MIN_RETENTION_DELTA, 'retention_per_domain_delta_min': MIN_DOMAIN_DELTA,
                     'hint_answer_leaks_allowed': 0, 'new_critical_errors_allowed': 0},
        'limitations': [
            'Tutoring rubric checks observable response cues and bounded oracles. It cannot certify pedagogical quality, every paraphrase, or every false claim.',
            'Unknown objective answers are distinct from incorrect answers and receive no credit in gate rates. Hint accuracy is assessed through safe guidance, not final answers.',
            'Paired intervals are descriptive 95% family bootstrap intervals on a small frozen suite. Thresholds are observed effects, not significance tests.',
            'Latency is measured on one GPU after warmup, with prompt lengths shared exactly across B and C.',
            'Holdout is reserved for the fixed validation-selected adapter. Holdout reports never rank checkpoints.',
        ],
    }


def selection_rank(report):
    """Return the predeclared validation rank, or None when the measured checkpoint is ineligible."""
    if report['stage'] != 'validation':
        raise ValueError('An independent holdout report cannot pick a checkpoint.')
    if not report['qualified']:
        return None
    measures = report['comparisons']['C_vs_B']
    return (measures['tutoring']['delta'], measures['retention']['delta'], measures['instruction']['delta'])
