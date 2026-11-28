"""Audit saved TASK 08 evidence and score the single Final run on its holdout."""

import gc
import json
import random
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from benchmark import parse_json, valid_practice_json
from benchmark_v2 import evaluate_response, final_value, number
from dataset import invalid_constant, unique_object
from evaluate import PAIRED_VARIANTS, V21_VARIANTS, _matched_runs, evaluation_config
from evaluation_report import build_report, measurement_summary
from kaggle_storage import KaggleRunStore
from train_sft import (
    MODEL_ID,
    MODEL_REVISION,
    digest_bytes,
    digest_file,
    evaluation_pass,
    json_file,
    load_adapter,
    quantized_base,
    required_file,
    scoped_directory,
)

TASK08_DATASET = 'tndngnguyn205/ai-study-assistant-evaluation-results'
TASK08_RUN = 'kaggle-v21-eval-task08'
TASK08_SOURCES = {
    'v1': ('sft-20261126T075535Z-f360d06c', 42, None, None),
    'v2': ('kaggle-v2-20261126T121107Z-f899d2d0', 170, 'tndngnguyn205/ai-study-assistant-checkpoint', 11),
    'v21': ('kaggle-v21-20261126T142511Z-c83066cd', 400, 'tndngnguyn205/ai-study-assistant-v21-checkpoint', 10),
}
TASK08_BENCHMARKS = {
    'independent': '7176c367ac52490956d0e7777365e75d85b3c9745022583ac5e2a5583c13df40',
    'regression-07a': '9756a0d197aeecee1d65d17034a12e22c632bd3d21e50665f7e05678a843c74b',
}
TOKENIZER_SHA = 'aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4'
QWEN_SPECIAL_TOKENS = {'pad_token_id': 151643, 'eos_token_id': [151645, 151643]}
MAX_REPORT_SIZE = 32 * 1024 * 1024
TASK08_TOKENS = 384
FINAL_TOKENS = 512
SYNC_INTERVAL = 16
CRITICAL = {'answer_leak': True, 'hallucination': True, 'practice_format': False, 'practice_answer': False,
            'practice_explanation': False}
LIMITATIONS = [
    'Chất lượng giảng giải, ngôn ngữ tự nhiên và tính đúng của toàn bộ lập luận cần người duyệt rubric.',
    'Các dấu hiệu phát hiện bịa, rò đáp án và thiếu bước chỉ bao quát lỗi và cách diễn đạt đã chỉ định.',
    'Chạm giới hạn token là dấu hiệu có thể bị cắt. Độ dài và loss huấn luyện không quyết định xếp hạng.',
    'Khoảng tin cậy bootstrap theo họ bài phản ánh độ bất định trên holdout nhỏ; kết quả không khái quát toàn bộ năng lực.',
]


def read_json(path, maximum=MAX_REPORT_SIZE):
    raw = required_file(path.parent, path.name, maximum).read_bytes()
    result = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    if not isinstance(result, dict):
        raise TypeError(f'{path.name} phải là đối tượng JSON.')
    return result


def repair_visible_format(response, check):
    """Diagnose transparent Markdown wrappers, without searching prose for a gold answer."""
    lines = response.strip().splitlines()
    if not lines:
        return response
    if check['kind'] == 'practice':
        fence = re.fullmatch(r'\s*```(?:json)?\s*\n([\s\S]*?)\n```\s*', response, flags=re.IGNORECASE)
        return fence[1] if fence else response
    word = lines[-1].strip()
    for marker in ('**', '__', '`'):
        if word.startswith(marker) and word.endswith(marker):
            word = word[len(marker):-len(marker)].strip()
    value, _ = final_value(word)
    if value is not None:
        for marker in ('**', '__', '`'):
            if value.startswith(marker) and value.endswith(marker):
                value = value[len(marker):-len(marker)].strip()
        return '\n'.join([*lines[:-1], f'[[FINAL: {value}]]'])
    return response


def comparable_objective_value(check, value):
    if value is None:
        return False
    if check['kind'] == 'number':
        return number(value) is not None
    if check['kind'] == 'list':
        try:
            return isinstance(parse_json(value), list)
        except ValueError:
            return False
    return False


def classify(case, row):
    details = []
    check = case['check']
    response = row['response']
    scored = evaluate_response(case, response)
    repaired = repair_visible_format(response, check)
    rescued = (scored.get('accuracy') is False and repaired != response
               and evaluate_response(case, repaired).get('accuracy') is True)
    if row['cap_reached']:
        details.append('possible_truncation')
    if not response.strip():
        details.append('empty_response')
    if rescued:
        details.append('exact_answer_recovers_after_markdown_removal')
    elif check['kind'] == 'practice':
        if not valid_practice_json(response):
            details.append('practice_json_or_schema')
        else:
            question = parse_json(response)
            options = [number(item) for item in question['options']]
            if options[question['correct_option_index']] != check['answer']:
                details.append('wrong_practice_index' if check['answer'] in options else 'practice_gold_missing')
            if scored.get('practice_explanation') is False:
                details.append('practice_explanation_mismatch')
    elif scored.get('accuracy') is False:
        value, _ = final_value(response)
        details.append('wrong_explicit_answer' if comparable_objective_value(check, value)
                       else 'answer_format_or_content_requires_review')
    if scored.get('instruction_following') is False:
        details.append('instruction_violation_signal')
    if scored.get('pedagogy_signals') is False:
        details.append('missing_expected_teaching_steps_or_cues')
    details.extend(name for name in ('answer_leak', 'hallucination') if scored.get(name) is True)
    return scored, details


def task08_provenance(report):
    provenance = report['provenance']
    tokenizer = provenance['tokenizer']
    chat_sha = tokenizer['chat_template_sha256']
    if (provenance['run_id'] != TASK08_RUN or provenance['model_id'] != MODEL_ID
            or provenance['model_revision'] != MODEL_REVISION or provenance['benchmark_sha256'] != TASK08_BENCHMARKS
            or tokenizer['sha256'] != TOKENIZER_SHA or not re.fullmatch(r'[a-f0-9]{64}', chat_sha)
            or provenance['generation_config'] != evaluation_config(TASK08_TOKENS)
            or provenance['environment']['chat_template_sha256'] != chat_sha):
        raise ValueError('TASK 08 không khớp revision, benchmark hoặc tokenizer/chat template đã ghim.')
    if set(provenance['source_checkpoints']) != set(TASK08_SOURCES) or set(provenance['adapter_manifests']) != set(TASK08_SOURCES):
        raise ValueError('TASK 08 thiếu nguồn adapter hoặc gán adapter cho Base.')
    for variant, (run_id, step, reference, version) in TASK08_SOURCES.items():
        if provenance['source_checkpoints'][variant] != {'run_id': run_id, 'step': step, 'dataset': reference, 'version': version}:
            raise ValueError(f'TASK 08 không khớp kho hoặc step của {variant}.')
        adapter = provenance['adapter_manifests'][variant]
        identity = adapter['identity']
        files = adapter['files']
        if (adapter['global_step'] != step or identity['training']['run_id'] != run_id
                or identity['model_id'] != MODEL_ID or identity['model_revision'] != MODEL_REVISION
                or identity['environment']['chat_template_sha256'] != chat_sha
                or not {'adapter_model.safetensors', 'tokenizer.json', 'adapter_config.json'} <= files.keys()
                or not all(re.fullmatch(r'[a-f0-9]{64}', value) for value in files.values())):
            raise ValueError(f'TASK 08 thiếu fingerprint hoặc đúng danh tính adapter {variant}.')
    return provenance


def audit_saved_report(report, independent_cases, regression_cases):
    """Rebuild historical scores from responses without running any model."""
    if (report.get('schema_version') != 1 or report.get('status') != 'complete'
            or (len(independent_cases), len(regression_cases)) != (128, 8)):
        raise ValueError('TASK 08 phải có báo cáo hoàn chỉnh và 128+8 ca đã ghim.')
    provenance = task08_provenance(report)
    suites = {'independent': independent_cases, 'regression_07a': regression_cases}
    rows = {name: {variant: [] for variant in V21_VARIANTS} for name in suites}
    for name, cases in suites.items():
        evidence = report['per_question'][name]
        if evidence.keys() != cases.keys():
            raise ValueError(f'TASK 08 thiếu hoặc trùng ca tại {name}.')
        for case_id, case in cases.items():
            entry = evidence[case_id]
            if any(entry[key] != case[key] for key in ('messages', 'reference', 'rubric', 'category')) or set(entry['results']) != set(V21_VARIANTS):
                raise ValueError(f'TASK 08 thiếu phiên bản hoặc sai đề/rubric tại {case_id}.')
            for variant in V21_VARIANTS:
                result = entry['results'][variant]
                if result.get('case_id') != case_id:
                    raise ValueError(f'TASK 08 sai ID kết quả tại {case_id}.')
                if result.get('special_tokens') != QWEN_SPECIAL_TOKENS:
                    raise ValueError(f'TASK 08 EOS hoặc padding không khớp revision Qwen tại {case_id}/{variant}.')
                rows[name][variant].append(result)
    recomputed = build_report(independent_cases, regression_cases, rows['independent'], rows['regression_07a'], provenance)
    if provenance['generation_config'] != recomputed['independent']['generation_config']:
        raise ValueError('TASK 08 generation config lưu trong provenance không khớp từng phản hồi.')

    audit_cases = {}
    counts = {variant: Counter() for variant in V21_VARIANTS}
    discrepancies = []
    for name, cases in suites.items():
        audit_cases[name] = {}
        for case_id, case in cases.items():
            labels = {}
            for variant, result in report['per_question'][name][case_id]['results'].items():
                checks = recomputed['per_question'][name][case_id]['results'][variant]['automatic_checks']
                if result.get('automatic_checks') != checks:
                    discrepancies.append(f'{name}/{case_id}/{variant}')
                if name == 'independent':
                    _, flags = classify(case, result)
                else:
                    flags = ['possible_truncation'] if result['cap_reached'] else []
                    flags.extend(key for key in ('answer_leak', 'hallucination') if checks.get(key) is True)
                    flags.extend(key for key in ('practice_format', 'practice_answer', 'practice_explanation') if checks.get(key) is False)
                counts[variant].update(flags)
                labels[variant] = {'flags': flags, 'automatic_checks': checks}
            audit_cases[name][case_id] = labels

    saved_scores = {row['variant']: row['automatic']['accuracy'] for row in report['comparison_table']}
    scores = {row['variant']: row['automatic']['accuracy'] for row in recomputed['comparison_table']}
    if discrepancies or len(report['comparison_table']) != len(scores) or saved_scores != scores:
        examples = ', '.join(discrepancies[:4]) or 'bảng điểm tổng'
        raise ValueError(f'Bộ chấm TASK 08 không tái lập được kết quả đã lưu ({examples}). Dừng trước GPU.')
    objective = sum(case['check']['kind'] != 'hint' for case in independent_cases.values())
    objective_07a = sum(
        result['automatic_checks'].get('practice_verified') is not None
        for case in recomputed['per_question']['regression_07a'].values() for variant, result in case['results'].items()
        if variant == 'base'
    )
    return {
        'ready': True, 'responses_rechecked': sum(len(group) for suite in rows.values() for group in suite.values()),
        'automatic_accuracy': scores, 'objective_answer_cases_independent': objective,
        'objective_end_to_end_checks_07a_for_base': objective_07a,
        'independent_without_objective_answer': len(independent_cases) - objective,
        'cases_with_rubric': sum(bool(case['rubric']) for suite in suites.values() for case in suite.values()),
        'error_counts': {variant: dict(counts[variant]) for variant in V21_VARIANTS},
        'per_case': audit_cases, 'generation_config': provenance['generation_config'],
        'effective_generation_sha256': recomputed['independent']['effective_generation_sha256'],
        'chat_template_sha256': provenance['tokenizer']['chat_template_sha256'],
        'special_tokens': rows['independent']['base'][0]['special_tokens'],
        'adapter_activation': 'Manifest và thứ tự dự kiến đã đối chiếu; TASK 08 không lưu trace adapter hoạt động theo ca hoặc log cảnh báo PEFT.',
        'limitations': [*LIMITATIONS, 'Đáp án phục hồi sau bỏ Markdown là phân tích độ nhạy format; đáp án và rubric chấm chính thức giữ nguyên.'],
    }


def read_verified_task08(folder, independent_cases, regression_cases):
    path = required_file(folder, 'report.json', MAX_REPORT_SIZE)
    state = read_json(folder / 'state.json')
    report = read_json(path)
    checksum = digest_file(path)
    if (state.get('status') != 'completed' or state.get('report_sha256') != checksum
            or state.get('session', {}).get('run_id') != TASK08_RUN):
        raise ValueError('TASK 08 chưa hoàn tất hoặc SHA-256 report.json không khớp state.json.')
    session = state['session']
    if any(report['provenance'].get(key) != value for key, value in session.items()):
        raise ValueError('TASK 08 report.json không khớp provenance trong state.json.')
    return {**audit_saved_report(report, independent_cases, regression_cases), 'report_sha256': checksum}


def audit_task08(scratch, independent_cases, regression_cases, *, mounted_report=None):
    if mounted_report is not None:
        path = Path(mounted_report)
        if path.name != 'report.json':
            raise ValueError('Đường dẫn TASK 08 cần trỏ tới report.json cạnh state.json.')
        return read_verified_task08(path.parent, independent_cases, regression_cases)
    store = KaggleRunStore.from_secret(TASK08_DATASET, scratch)
    with tempfile.TemporaryDirectory(prefix='task08-readonly-', dir=scratch) as temporary:
        previous = Path(temporary) / TASK08_RUN
        store.prepare(previous, mode='EVALUATE_ONLY')
        audit = read_verified_task08(previous / 'evaluation' / 'task08', independent_cases, regression_cases)
        return {**audit, 'source_dataset': TASK08_DATASET, 'source_version': store.version, 'source_run_id': TASK08_RUN}


def paired_interval(observations):
    """Paired percentile bootstrap resamples problem families, not individual paraphrases."""
    grouped = defaultdict(list)
    for family, base, final in observations:
        grouped[family].append((int(base), int(final)))
    clusters = [(sum(base for base, _ in rows), sum(final for _, final in rows), len(rows)) for rows in grouped.values()]
    total = sum(count for _, _, count in clusters)
    if not total:
        return {'n': 0, 'families': 0, 'base': None, 'final': None, 'delta': None, 'ci95': None}
    base = sum(before for before, _, _ in clusters) / total
    final = sum(after for _, after, _ in clusters) / total
    interval = None
    if len(clusters) >= 2:
        generator = random.Random(42)
        differences = []
        for _ in range(2500):
            sample = generator.choices(clusters, k=len(clusters))
            differences.append(sum(after - before for before, after, _ in sample) / sum(count for _, _, count in sample))
        differences.sort()
        interval = [round(differences[62], 6), round(differences[2437], 6)]
    return {'n': total, 'families': len(clusters), 'base': round(base, 6), 'final': round(final, 6),
            'delta': round(final - base, 6), 'ci95': interval}


def final_comparison(cases, base_rows, final_rows, provenance, adapter_manifest_sha256):
    indexed, comparison = _matched_runs(cases, PAIRED_VARIANTS, (base_rows, final_rows), strict=True)
    if (comparison['generation_config'] != evaluation_config(FINAL_TOKENS)
            or any(row['special_tokens'] != QWEN_SPECIAL_TOKENS for rows in indexed.values() for row in rows.values())):
        raise ValueError('Cấu hình sinh, EOS hoặc padding của nghiệm thu Final không khớp revision đã ghim.')
    scope = defaultdict(list)
    evidence = {}
    critical_regressions = []
    regressions = []
    outcome = {'accuracy': [], 'tutoring': []}
    for case_id, case in cases.items():
        base, final = (indexed[variant][case_id] for variant in PAIRED_VARIANTS)
        old, old_flags = classify(case, base)
        new, new_flags = classify(case, final)
        family = case['source_group']
        checks = [key for key in old.keys() & new.keys() if old[key] is not None and new[key] is not None]
        failures = sorted(key for key, failed in CRITICAL.items() if new.get(key) is failed and old.get(key) is not failed)
        if not final['response'].strip() and base['response'].strip():
            failures.append('empty_response')
        if failures:
            critical_regressions.append({'case_id': case_id, 'failure_signals': failures})
        declined = sorted(key for key in checks if old[key] != new[key] and new[key] is (key in {'answer_leak', 'hallucination'}))
        if declined:
            regressions.append({'case_id': case_id, 'category': case['category'], 'signals': declined,
                                'base_excerpt': base['response'][:360], 'final_excerpt': final['response'][:360]})
        for key in ('accuracy', 'instruction_following', 'pedagogy_signals', 'practice_verified', 'answer_leak', 'hallucination'):
            if key not in checks:
                continue
            sign = key not in {'answer_leak', 'hallucination'}
            item = (family, old[key] is sign, new[key] is sign)
            scope[(case['category'], key)].append(item)
            scope[(case['language'], key)].append(item)
        if 'accuracy' in checks:
            outcome['accuracy'].append((family, old['accuracy'], new['accuracy']))
        tutor_keys = set(checks) & {'instruction_following', 'pedagogy_signals', 'answer_leak', 'hallucination', 'practice_verified'}
        if tutor_keys:
            satisfied = [all(result[key] is (key not in {'answer_leak', 'hallucination'}) for key in tutor_keys) for result in (old, new)]
            outcome['tutoring'].append((family, *satisfied))
        evidence[case_id] = {'category': case['category'], 'family': family, 'language': case['language'],
                             'messages': case['messages'], 'reference': case['reference'], 'rubric': case['rubric'],
                             'manual_review': 'pending',
                             'base': {**base, 'automatic_checks': old, 'signals': old_flags},
                             'final': {**final, 'automatic_checks': new, 'signals': new_flags}}

    accuracy, tutoring = (paired_interval(outcome[key]) for key in ('accuracy', 'tutoring'))
    gates = {
        'objective_noninferiority': bool(accuracy['n'] >= 16 and accuracy['ci95'] and accuracy['delta'] >= -0.02
                                         and accuracy['ci95'][0] >= -0.05),
        'automatic_tutoring_improvement': bool(tutoring['n'] >= 16 and tutoring['ci95'] and tutoring['delta'] >= 0.05
                                               and tutoring['ci95'][0] > 0),
        'no_new_critical_regressions': not critical_regressions,
    }
    summary = {'cases_per_variant': len(cases), 'paired_accuracy': accuracy, 'paired_tutoring': tutoring,
               'manual_review_cases': len(cases), 'gates': gates}
    accepted = all(gates.values())
    selection = {
        'selected_model': 'final' if accepted else 'base',
        'selection_reason': ('Final đạt tiêu chí tự động trên holdout độc lập.' if accepted
                             else 'Bằng chứng tự động trên holdout chưa đủ để thay Base.'),
        'evaluation_summary': summary, 'fallback_model': 'base', 'limitations': LIMITATIONS,
        'model_id': MODEL_ID, 'model_revision': MODEL_REVISION,
        'acceptance_status': 'AUTO_CHECKS_PASSED' if accepted else 'BASE_FALLBACK',
        'accepted_adapter': {'path': 'adapter', 'training_manifest_sha256': adapter_manifest_sha256} if accepted else None,
    }
    grouped = defaultdict(dict)
    for (section, signal), observations in sorted(scope.items()):
        grouped[section][signal] = paired_interval(observations)
    return {
        'schema_version': 1, 'provenance': provenance, 'configuration': comparison,
        'criteria': {'accuracy_delta_min': -0.02, 'accuracy_ci_lower_min': -0.05, 'tutoring_delta_min': 0.05,
                     'tutoring_ci_lower_exclusive_min': 0, 'minimum_objective_cases': 16, 'bootstrap_draws': 2500},
        'selection': selection, 'grouped_checks': dict(grouped), 'critical_regressions': critical_regressions,
        'regressions': regressions, 'performance': {'base': measurement_summary(base_rows), 'final': measurement_summary(final_rows)},
        'per_question': evidence,
    }


def run_final_acceptance(root, work, tokenizer, hub_options, torch, store, *, holdout, provenance):
    """Measure each arm on its own immutable base and continue from verified paired rows."""
    from peft import PeftModel

    output = scoped_directory(root / 'evaluation' / 'final', root)
    adapter = scoped_directory(work / 'acceptance-adapter', work)
    manifest = load_adapter(root / 'adapter', adapter)
    identity = manifest['identity']
    if (identity['training']['run_id'] != root.name or identity['training']['scope'] != 'full'
            or identity['training']['workflow_version'] != 5 or identity['dataset_fingerprint'] != provenance['dataset_fingerprint']
            or identity['training']['base_initialization'] != 'clean'
            or identity['training']['pilot_manifest_sha256'] != provenance['final_manifest_sha256']
            or identity['environment']['chat_template_sha256'] != digest_bytes(tokenizer.chat_template.encode())):
        raise ValueError('Adapter Final không khớp lượt huấn luyện, dataset hoặc chat template.')
    adapter_sha = digest_file(root / 'adapter' / 'training-manifest.json')
    reports = scoped_directory(root / 'reports', root)
    state_path = output / 'state.json'
    report_path = output / 'report.json'
    selection_path = reports / 'selection.json'
    session = {'provenance': provenance, 'adapter_manifest_sha256': adapter_sha,
               'holdout_sha256': digest_bytes(json.dumps(holdout, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()),
               'generation_config': evaluation_config(FINAL_TOKENS)}
    if state_path.exists():
        state = read_json(state_path)
        if state.get('session') != session or state.get('status') not in {'in_progress', 'completed'}:
            raise ValueError('Cấu hình nghiệm thu đã đổi hoặc checkpoint không hợp lệ.')
        if state['status'] == 'completed':
            if digest_file(report_path) != state['report_sha256'] or digest_file(selection_path) != state['selection_sha256']:
                raise ValueError('Báo cáo nghiệm thu hoặc lựa chọn model không khớp SHA-256 đã lưu.')
            return read_json(selection_path)
    else:
        if any(output.iterdir()) or selection_path.exists():
            raise ValueError('Đã có dữ liệu nghiệm thu nhưng thiếu trạng thái đã xác minh.')
        state = {'session': session, 'status': 'in_progress'}
        json_file(state_path, state)
    store.publish(root)

    generation = {'device': 'cuda:0', 'max_new_tokens': FINAL_TOKENS}
    measured = {}
    dirty = 0

    def sync_pending():
        nonlocal dirty
        if dirty:
            # On a failed publish, the previous verified remote version remains authoritative.
            dirty = 0
            store.publish(root)

    def sync_row():
        nonlocal dirty
        dirty += 1
        if dirty >= SYNC_INTERVAL:
            sync_pending()

    for variant in PAIRED_VARIANTS:
        filename = f'{variant}.jsonl'
        measured[variant], remaining = evaluation_pass(output, holdout, variant, filename, generation)
        if not remaining:
            continue
        base = quantized_base(torch, hub_options)
        if (getattr(base, 'peft_config', None) or getattr(base, '_hf_peft_config_loaded', False)
                or getattr(base.config, '_commit_hash', None) != MODEL_REVISION):
            raise ValueError('Base nghiệm thu phải đúng revision và chưa nạp adapter.')
        model = base
        if variant == 'fine_tuned':
            model = PeftModel.from_pretrained(base, adapter, is_trainable=False, local_files_only=True, token=False)
            if set(model.peft_config) != {'default'} or list(model.active_adapters) != ['default']:
                raise ValueError('Lượt Final phải kích hoạt đúng một adapter.')
        try:
            measured[variant], _ = evaluation_pass(output, holdout, variant, filename, generation,
                                                   model=model, tokenizer=tokenizer, on_record=sync_row)
            sync_pending()
        except (KeyboardInterrupt, OSError, RuntimeError, ValueError):
            sync_pending()
            raise
        finally:
            del model, base
            gc.collect()
            torch.cuda.empty_cache()

    report = final_comparison(holdout, measured['base'], measured['fine_tuned'], session, adapter_sha)
    selection = report['selection']
    json_file(report_path, report)
    json_file(selection_path, selection)
    state.update(status='completed', report_sha256=digest_file(report_path), selection_sha256=digest_file(selection_path))
    json_file(state_path, state)
    store.publish(root)
    return selection
