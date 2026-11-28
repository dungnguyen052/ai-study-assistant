"""Quality-based checkpoint selection for verified repair validation results."""

import argparse
import json
from collections import Counter
from math import isfinite
from pathlib import Path
from statistics import mean

from dataset import invalid_constant, unique_object
from evaluate import PAIRED_VARIANTS, _is_sha256, _matched_runs
from evaluation_leakage import BenchmarkPrompts
from final_evaluation import QWEN_SPECIAL_TOKENS, paired_interval
from final_holdout import generate_cases as historical_cases
from train_sft import digest_bytes, required_file
from training_repair_eval import score_response

SELECTION_VERSION = 'repair-checkpoint-v1'
REVIEW_KIND = 'independent_human_rubric'
REQUIRED_CATEGORIES = ('code_trace', 'worked_steps', 'hint_only', 'misconception',
                       'grounded', 'missing_information', 'practice')
CASE_CHECKS = {'number', 'list', 'text', 'hint', 'practice'}
METRICS = ('answer_correct', 'format_valid', 'instruction_following', 'practice_verified', 'usable')
SEVERE = {'wrong_answer', 'answer_leak', 'fabricated_source', 'unsupported_answer', 'empty_response',
          'prompt_echo', 'repetition', 'truncated', 'invalid_practice'}
ACCURACY_DELTA = -0.02
ACCURACY_CI_LOWER = -0.05
USABILITY_DELTA = 0.05
LIMIT = 32 * 1024 * 1024


def checked_json(raw, expected, label):
    if type(raw) is not bytes or not _is_sha256(expected) or digest_bytes(raw) != expected:
        raise ValueError(f'SHA-256 chưa được xác minh cho {label}.')
    result = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    if not isinstance(result, dict):
        raise TypeError(f'{label} cần là một đối tượng JSON.')
    return result


def checked_cases(raw, entry, label):
    if type(raw) is not bytes or digest_bytes(raw) != entry['sha256']:
        raise ValueError(f'SHA-256 không khớp {label}.')
    cases = {}
    for line in raw.splitlines():
        case = json.loads(line, object_pairs_hook=unique_object, parse_constant=invalid_constant)
        key = case['id']
        if key in cases or not case['source_group'] or not isinstance(case['messages'], list):
            raise ValueError(f'ID trùng hoặc thiếu provenance trong {label}.')
        cases[key] = case
    if len(cases) != entry['count']:
        raise ValueError(f'Số ca không khớp {label}.')
    return cases


def blocked(reasons):
    return {'version': SELECTION_VERSION, 'status': 'INSUFFICIENT_EVIDENCE',
            'selected_checkpoint': None, 'reasons': reasons}


def verify_validation_scope(cases, holdout, manifest):
    old_holdout = historical_cases()
    references = {**old_holdout, **holdout}
    if not holdout or cases.keys() & references.keys():
        raise ValueError('Validation chứa ID holdout hoặc thiếu holdout độc lập đã ghim.')
    benchmark_prompts = BenchmarkPrompts(references)
    groups = {case['source_group'] for case in references.values()}
    records = manifest['records']
    group_splits = {}
    for record in records.values():
        group, split = record['source_group'], record['split']
        if group_splits.setdefault(group, split) != split:
            raise ValueError('Nhóm bài trùng giữa các split.')
    if groups & group_splits.keys():
        raise ValueError('Nhóm bài của holdout xuất hiện trong dataset chia tập.')
    for key, case in cases.items():
        source = case['source']
        record = records.get(source.get('record_id'), {})
        if (key.startswith(('tutor-final-', 'repair-holdout-')) or source.get('origin') != 'repair_validation'
                or record.get('split') != 'validation' or case['source_group'] != record.get('source_group')
                or case['check']['kind'] not in CASE_CHECKS or not case['reference'] or not case['rubric']
                or [turn['role'] for turn in case['messages']] != ['system', 'user']):
            raise ValueError(f'Ca {key} thiếu oracle, rubric hoặc provenance validation tách biệt.')
        if benchmark_prompts.match(case['messages'][1]['content']) is not None:
            raise ValueError(f'Ca {key} trùng hoặc gần trùng nội dung holdout.')


def coverage(cases):
    categories = Counter(case['category'] for case in cases.values())
    languages = Counter(case['language'] for case in cases.values())
    groups = {key: len({case['source_group'] for case in cases.values() if case['category'] == key})
              for key in REQUIRED_CATEGORIES}
    warnings = [f'validation_category_needs_two_groups:{key}' for key, count in groups.items() if count < 2]
    if languages['vi'] < 4:
        warnings.append('validation_needs_four_vietnamese_cases')
    return {'categories': dict(categories), 'languages': dict(languages), 'groups_by_category': groups}, warnings


def rubric_for(evidence, variant, cases, rows):
    decisions = evidence['records'].get(variant, {})
    result = {}
    for key, case in cases.items():
        row = decisions.get(key, {})
        scores = row.get('scores', {})
        note = row.get('reason')
        if (not isinstance(scores, dict) or scores.keys() != case['rubric'].keys()
                or any(type(value) is not int or value not in {0, 1, 2} for value in scores.values())
                or not isinstance(note, str) or not note.strip()
                or row.get('response_sha256') != digest_bytes(rows[key]['response'].encode())):
            raise ValueError(f'Rubric của {variant}/{key} thiếu bằng chứng, tiêu chí hoặc hash phản hồi.')
        result[key] = scores
    return result


def analyze_candidate(cases, base_rows, name, entry, reviews):
    loss = entry['validation_loss']
    if (not _is_sha256(entry['adapter_sha256']) or type(entry['step']) is not int or entry['step'] <= 0
            or type(loss) not in {int, float} or not isfinite(loss) or loss < 0):
        raise ValueError(f'Checkpoint {name} thiếu fingerprint, bước hoặc validation loss hợp lệ.')
    indexed, config = _matched_runs(cases, PAIRED_VARIANTS, (base_rows, entry['rows']), strict=True)
    base, candidate = (indexed[variant] for variant in PAIRED_VARIANTS)
    if any(row['special_tokens'] != QWEN_SPECIAL_TOKENS for row in (*base.values(), *candidate.values())):
        raise ValueError('EOS/padding không khớp cấu hình Qwen đã ghim.')
    old_rubric, new_rubric = rubric_for(reviews, 'base', cases, base), rubric_for(reviews, name, cases, candidate)
    paired = {metric: [] for metric in METRICS}
    pedagogy = ([], [])
    regressions = []
    unresolved = []
    for key, case in cases.items():
        left = score_response(case, base[key]['response'], cap_reached=base[key]['cap_reached'], rubric_scores=old_rubric[key])
        right = score_response(case, candidate[key]['response'], cap_reached=candidate[key]['cap_reached'], rubric_scores=new_rubric[key])
        expected = {'instruction_following', 'usable'}
        if case['check']['kind'] != 'hint':
            expected.update(('format_valid', 'answer_correct'))
        if case['check']['kind'] == 'practice':
            expected.add('practice_verified')
        for metric in METRICS:
            if type(left[metric]) is bool and type(right[metric]) is bool:
                paired[metric].append((case['source_group'], left[metric], right[metric]))
            elif metric in expected:
                unresolved.append({'case_id': key, 'metric': metric})
        a, b = left['pedagogy_quality'], right['pedagogy_quality']
        if a is None or b is None:
            unresolved.append({'case_id': key, 'metric': 'pedagogy_quality'})
        else:
            pedagogy[0].append(a)
            pedagogy[1].append(b)
        errors = SEVERE & (set(right['critical_errors']) - set(left['critical_errors']))
        if errors:
            regressions.append({'case_id': key, 'errors': sorted(errors)})

    metrics = {metric: paired_interval(values) for metric, values in paired.items()}
    old_pedagogy, new_pedagogy = (mean(values) if values else None for values in pedagogy)
    metrics['pedagogy_quality'] = {'n': len(pedagogy[0]), 'base': old_pedagogy, 'candidate': new_pedagogy}
    accuracy, usability = metrics['answer_correct'], metrics['usable']
    gates = {
        'complete_paired_evidence': not unresolved,
        'answer_noninferiority': bool(accuracy['n'] >= 16 and accuracy['ci95'] and accuracy['delta'] >= ACCURACY_DELTA
                                      and accuracy['ci95'][0] >= ACCURACY_CI_LOWER),
        'usage_improvement': bool(usability['n'] >= 16 and usability['ci95'] and usability['delta'] >= USABILITY_DELTA
                                  and usability['ci95'][0] > 0),
        'rubric_noninferiority': new_pedagogy is not None and new_pedagogy >= old_pedagogy,
        'format_instruction_and_practice_noninferiority': all(
            metrics[key]['delta'] is not None and metrics[key]['delta'] >= 0
            for key in ('format_valid', 'instruction_following', 'practice_verified')
        ),
        'no_new_critical_errors': not regressions,
    }
    return {'step': entry['step'], 'adapter_sha256': entry['adapter_sha256'], 'validation_loss': loss,
            'metrics': metrics, 'gates': gates, 'unresolved': unresolved, 'new_critical_errors': regressions,
            'generation': config}


def select_checkpoint(*, evidence, base_rows=(), candidates=None, human_reviews=None, expected_review_sha256=None):
    """Use only the pinned validation split; a separately pinned review binds every score to a reply hash."""
    manifest = checked_json(evidence['manifest'], evidence['manifest_sha256'], 'manifest repair')
    if manifest.get('status') != 'READY_FOR_TRAINING':
        return blocked(['dataset_not_ready', *manifest.get('readiness_blockers', [])])
    cases = checked_cases(evidence['validation_cases'], manifest['validation_cases'], 'validation')
    holdout = checked_cases(evidence['holdout'], manifest['holdout'], 'holdout')
    verify_validation_scope(cases, holdout, manifest)
    support, warnings = coverage(cases)
    if warnings:
        return {**blocked(warnings), 'validation_coverage': support}
    if human_reviews is None or expected_review_sha256 is None:
        return blocked(['rubric_evidence_required'])
    reviews = checked_json(human_reviews, expected_review_sha256, 'phiếu rubric nguồn người duyệt')
    reviewer, reviewed_at = reviews.get('reviewer'), reviews.get('reviewed_at')
    if (reviews.get('kind') != REVIEW_KIND or reviews.get('validation_sha256') != manifest['validation_cases']['sha256']
            or not all(isinstance(value, str) and value.strip() for value in (reviewer, reviewed_at))):
        raise ValueError('Phiếu rubric thiếu nguồn người duyệt, thời gian hoặc hash validation.')
    if not base_rows or not candidates or 'base' in candidates:
        return blocked(['paired_base_and_checkpoint_rows_required'])
    reports = {name: analyze_candidate(cases, base_rows, name, entry, reviews) for name, entry in candidates.items()}
    eligible = [name for name, report in reports.items() if all(report['gates'].values())]
    # Loss is diagnostic only, including when quality scores tie.
    def rank(name):
        report = reports[name]
        metrics = report['metrics']
        return (metrics['usable']['delta'], metrics['pedagogy_quality']['candidate'], metrics['answer_correct']['final'],
                metrics['practice_verified']['final'], -report['step'], name)

    selected = max(eligible, key=rank) if eligible else None
    return {'version': SELECTION_VERSION, 'status': 'CHECKPOINT_SELECTED' if selected else 'NO_CHECKPOINT_PASSED',
            'selected_checkpoint': selected, 'validation_coverage': support,
            'validation_sha256': manifest['validation_cases']['sha256'], 'review_sha256': expected_review_sha256,
            'candidates': reports,
            'limitations': ['Selection on validation does not establish independent holdout acceptance.',
                            'Externally pinned rubric evidence binds reviewer claims to responses; reviewer identity is not authenticated by this tool.']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('manifest', 'validation-cases', 'holdout', 'measurements', 'review'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--review-sha256', required=True)
    args = parser.parse_args(argv)

    def read(path):
        return required_file(path.parent, path.name, LIMIT).read_bytes()

    measurements = json.loads(read(args.measurements), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    evidence = {'manifest': read(args.manifest), 'manifest_sha256': args.manifest_sha256,
                'validation_cases': read(args.validation_cases), 'holdout': read(args.holdout)}
    result = select_checkpoint(evidence=evidence, base_rows=measurements['base_rows'], candidates=measurements['candidates'],
                               human_reviews=read(args.review), expected_review_sha256=args.review_sha256)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if result['selected_checkpoint'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
