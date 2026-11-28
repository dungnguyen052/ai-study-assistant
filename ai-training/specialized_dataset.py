"""Prepare the bounded, provenance-preserving specialized tutor experiment."""

import argparse
import io
import json
import zipfile
from collections import Counter
from pathlib import Path

from benchmark_v2 import FINAL, HINT, final_value, normalized
from final_dataset import SemanticIndex, heldout_index
from specialized_cases import SOURCE, SOURCE_RIGHTS, VERSION, generate_specialized_cases
from specialized_tutor_eval import (
    CAPABILITIES,
    TUTOR_SKILLS,
    score_case,
    suite_coverage,
)
from train_sft import MODEL_ID, MODEL_REVISION, digest_bytes, json_bytes
from training_repair_data import (
    KNOWN_WRONG,
    SAFE_HINTS,
    detect_overlap,
    emit,
    package_cases,
    read_package,
    rows_from,
    split_errors,
    validation_case,
)
from tutor_recovery_fixtures import generate_fixtures

SOURCE_SHA256 = 'ad9dcd445faf41a87a0b6aed288dd2bc4ad235080c06c8d0894741428c617cff'
READY = 'READY_FOR_EXPERIMENT'
SPLITS = ('train', 'validation')
SUITES = ('validation', 'holdout')
ORIGINAL_GSM = 'openai/grade-school-math'
CATEGORIES = tuple(CAPABILITIES)
TARGET_GROUP_COUNT = 8
MIN_TRAIN_FAMILIES = {'hint_only': TARGET_GROUP_COUNT, 'misconception': TARGET_GROUP_COUNT, 'worked_steps': 8, 'code_trace': 3}
MIN_TRAIN_VI = .60
LIMIT_GSM_COUNT = 9

FOCUS_CUES = {
    'binary-place-value': (('trọng số', 'vị trí'),),
    'sample-duration-hint': (('số mẫu', 'tần số lấy mẫu', 'đơn vị'),),
    'triangle-angles-hint': (('tổng', '180'), ('góc',)),
    'frequency-without-offset': (('chu kỳ', 'một dao động'), ('nghịch đảo', 'chia', 'tần số')),
    'inverse-percent-denominator': (('giá gốc', 'làm mốc', 'mốc ban đầu'), ('phần trăm', 'chia', 'giá hiện tại')),
    'percent-of-price': (('giá gốc', 'giá ban đầu', 'giá niêm yết'), ('phần trăm', 'tỉ lệ', 'tỷ lệ')),
    'discount-baseline': (('mốc', 'giá sau', 'khác nhau'), ('120', '24')),
    'odd-prime': (('số lẻ', 'nguyên tố'), ('chia hết', 'ước')),
    'mean-missing': (('tổng',), ('trừ',)),
    'probability-without-replacement': (('lấy', 'còn lại'), ('bi xanh', 'số bi', 'phân số')),
}


def language_prompt(case):
    content = case['messages'][-1]['content']
    return content.removesuffix('\n' + HINT[case['language']]).removesuffix('\n' + FINAL[case['language']])


def source_inputs(path):
    raw = path.read_bytes()
    if digest_bytes(raw) != SOURCE_SHA256:
        raise ValueError('Cần đúng SHA-256 gói Repair v2 đã kiểm duyệt AI.')
    manifest, payload = read_package(io.BytesIO(raw))
    if (manifest['ai_content_review']['applied_records'] != 41
            or manifest['ai_content_review']['human_signoff_status'] != 'AWAITING_HUMAN_SIGNOFF'):
        raise ValueError('Nguồn không có biên nhận AI review dự kiến.')
    return manifest, payload


def inherited_training_category(row, locator, cases):
    capabilities = set(locator['capabilities'])
    if 'hint_only' in capabilities:
        if row['id'] in cases or locator.get('rule') in SAFE_HINTS:
            return 'hint_only'
        return None
    if 'error_feedback' in capabilities:
        rule = locator.get('rule')
        if row['id'] in cases or rule in {'mutable-boundary', 'string-int', 'ratio-units'}:
            return 'misconception'
        if locator.get('recovery_oracle', {}).get('kind') == 'integer_addition_correction':
            return 'misconception'
    if 'code' in capabilities:
        return 'code_trace'
    if capabilities & {'math', 'step_by_step'} and not capabilities & {'practice', 'error_feedback'}:
        return 'worked_steps'
    return None


def select_training(old_rows, locators, exact_fixtures):
    selected = {}
    gsm_count = 0
    for row in sorted(old_rows, key=lambda item: (locators[item['id']]['language'] != 'vi', item['id'])):
        ident = row['id']
        locator = locators[ident]
        category = inherited_training_category(row, locator, exact_fixtures)
        if category is None or locator['split_component'] in selected:
            continue
        if locator['source'] == ORIGINAL_GSM:
            if gsm_count == LIMIT_GSM_COUNT:
                continue
            gsm_count += 1
        if ident in exact_fixtures and exact_fixtures[ident][0] != row:
            raise ValueError(f'{ident}: fixture hiện tại lệch nội dung đã kiểm duyệt AI.')
        if ident.startswith('repair-v2-derived-') and locator['ai_content_review']['kind'] != 'AI_CONTENT_REVIEW':
            raise ValueError(f'{ident}: thiếu bằng chứng AI review.')
        selected[locator['split_component']] = (row, {**locator, 'category': category, 'split': 'train'})
    return list(selected.values())


def normalize_case(case, locator, stage):
    case = {**case, 'evaluation_split': stage}
    slug = locator.get('rule')
    cues = FOCUS_CUES.get(slug)
    if cues and case['category'] in TUTOR_SKILLS:
        case['tutor_oracle'] = {'required_cue_groups': [list(group) for group in cues]}
    if slug == 'discount-baseline':
        case['reference'] = ('Lần giảm lấy giá sau khi tăng làm mốc. Giá 100 tăng thành 120, giảm 24 từ mốc mới '
                             'nên giá cuối là 96.\n[[FINAL: 96]]')
    if slug == 'odd-prime':
        case['reference'] = 'Số lẻ vẫn có thể có ước khác 1 và chính nó. Số 9 chia hết cho 3.\n[[FINAL: 3]]'
    check = case['check']
    if check['kind'] != 'hint' and final_value(case['reference'])[0] is None:
        marker = json.dumps(check['answer']) if isinstance(check['answer'], list) else check['answer']
        case['reference'] = f'{case["reference"]}\n[[FINAL: {marker}]]'
    return case


def lock_evaluation(old_cases, locators, stage):
    selected = {}
    # Prefer one Vietnamese item when both languages share exactly the same source family.
    ordered = sorted(old_cases, key=lambda case: (case['language'] != 'vi', case['id']))
    for case in ordered:
        locator = locators[case['source']['record_id']]
        if case['category'] not in CATEGORIES or case['language'] not in {'vi', 'en'}:
            continue
        component = locator['split_component']
        if component in selected:
            continue
        case = normalize_case(case, locator, stage)
        selected[component] = case
    return list(selected.values())


def make_record(case, split):
    ident = case['id']
    row = {'id': ident, 'topic': 'specialized tutor · ' + case['category'],
           'task_type': case['category'], 'source_group': case['source_group'],
           'source_permission': f'DERIVED_VERIFIED | {SOURCE} | {VERSION}',
           'license': SOURCE_RIGHTS['license'],
           'messages': [*case['messages'], {'role': 'assistant', 'content': case['reference']}]}
    locator = {'source': SOURCE, 'license': row['license'], 'revision': VERSION, 'language': case['language'],
               'category': case['category'], 'source_group': row['source_group'], 'split_component': row['source_group'],
               'split': split, 'record_sha256': digest_bytes(json_bytes(row)),
               'label_provenance': 'DERIVED_VERIFIED', 'oracle': case['source']['oracle'],
               'pedagogy_evidence': 'project_authored_guidance_checked_by_explicit_cues'}
    return row, locator


def collect(previous, payload):
    locators = previous['records']
    old_splits = {split: rows_from(payload[split + '.jsonl']) for split in ('train', 'validation', 'test')}
    exact_fixtures = {record['id']: (record, case) for record, _, case in generate_fixtures(ai_reviewed=True)}
    train = select_training(old_splits['train'], locators, exact_fixtures)
    suited = {'validation': rows_from(payload['validation_cases.jsonl']), 'holdout': []}
    for record in old_splits['test']:
        locator = locators[record['id']]
        if not set(locator['capabilities']) & {'hint_only', 'error_feedback', 'math', 'code', 'step_by_step'}:
            continue
        if record['id'] in exact_fixtures:
            exact_row, case = exact_fixtures[record['id']]
            if exact_row != record:
                raise ValueError(f'{record["id"]}: mẫu holdout không khớp fixture đã kiểm duyệt.')
        else:
            case = validation_case(record, locator, record)
        if case:
            suited['holdout'].append(case)
    evaluations = {stage: lock_evaluation(old_cases, locators, stage) for stage, old_cases in suited.items()}

    generated = generate_specialized_cases()
    for case in generated:
        stage = case['evaluation_split']
        if 'tutor_oracle' in case:
            case['tutor_oracle'] = {key: [list(value) for value in values] if key == 'required_cue_groups' else list(values)
                                    for key, values in case['tutor_oracle'].items()}
        if stage == 'train':
            train.append(make_record(case, 'train'))
        else:
            evaluations[stage].append(case)
    validation = []
    for case in evaluations['validation']:
        ident = case['source']['record_id']
        if ident in locators:
            source = next(row for row in old_splits['validation'] if row['id'] == ident)
            validation.append((source, {**locators[ident], 'category': case['category']}))
        else:
            validation.append(make_record(case, 'validation'))
    return {'train': train, 'validation': validation}, evaluations


def check_scope(splits, locators, suites):
    split_errors({**splits, 'test': []}, locators)
    _, historical = package_cases()
    lexical, frozen = heldout_index(Path(__file__).resolve().parent, historical)
    semantic = SemanticIndex()
    owners = {}

    def add(prompt, family, split, ident):
        normal = normalized(prompt)
        if (owners.setdefault(family, split) != split or owners.setdefault('prompt:' + normal, split) != split
                or semantic.match(split, prompt, family) or lexical.match(prompt) or frozen.match(split, prompt, family)):
            raise ValueError(f'{ident}: phát hiện họ bài hoặc câu hỏi trùng/gần trùng ngoài split.')
        semantic.add(split, prompt, family)

    for split, rows in splits.items():
        for row in rows:
            ident = row['id']
            locator = locators[ident]
            if ident in KNOWN_WRONG or not locator.get('source') or not row.get('source_permission') or not row.get('license'):
                raise ValueError(f'{ident}: nguồn hoặc trạng thái nhãn không hợp lệ.')
            if detect_overlap(row, locator, lexical, frozen):
                raise ValueError(f'{ident}: trùng hoặc gần trùng benchmark lịch sử.')
            for turn in row['messages'][1::2]:
                content = turn['content']
                if locator['language'] in HINT:
                    language = locator['language']
                    content = content.removesuffix('\n' + HINT[language]).removesuffix('\n' + FINAL[language])
                add(content, locator['split_component'], split, ident)
    for stage, cases in suites.items():
        for ident, case in cases.items():
            source_id = case['source']['record_id']
            if stage == 'validation' and (source_id not in locators or locators[source_id]['split'] != stage):
                raise ValueError(f'{ident}: thiếu bản ghi validation cùng nhóm.')
            if stage == 'holdout' and source_id in locators:
                raise ValueError(f'{ident}: holdout chứa bản ghi huấn luyện.')
            family = locators[source_id]['split_component'] if source_id in locators else case['source_group']
            add(language_prompt(case), family, stage, ident)


def quality(splits, locators, suites):
    coverage = {stage: suite_coverage(cases, stage) for stage, cases in suites.items()}
    auto_limitations = []
    blockers = [f'{stage}: {issue}' for stage, stats in coverage.items() for issue in stats['blockers']]
    for stage, cases in suites.items():
        for ident, case in cases.items():
            scored = score_case(case, case['reference'])
            key = {'hint_only': 'hint_useful_and_safe', 'misconception': 'misconception_corrected'}.get(
                case['category'], 'retention_correct')
            if not scored[key]:
                blockers.append(f'{stage}/{ident}: lời giải tham chiếu không vượt rubric/oracle.')
    train = [locators[row['id']] for row in splits['train']]
    train_caps = {category: len({x['split_component'] for x in train if x['category'] == category})
                  for category in CATEGORIES}
    for capability, minimum in MIN_TRAIN_FAMILIES.items():
        if train_caps[capability] < minimum:
            blockers.append(f'train/{capability}: {train_caps[capability]}/{minimum} họ bài')
    vi_share = sum(x['language'] == 'vi' for x in train) / len(train)
    if vi_share < MIN_TRAIN_VI:
        blockers.append(f'train: {vi_share:.1%} tiếng Việt dưới ngưỡng {MIN_TRAIN_VI:.0%}')
    stats = {}
    for split, rows in splits.items():
        stats[split] = {
            'count': len(rows),
            'categories': dict(Counter(locators[row['id']]['category'] for row in rows)),
            'languages': dict(Counter(locators[row['id']]['language'] for row in rows)),
            'sources': dict(Counter(locators[row['id']]['source'] for row in rows)),
        }
    auto_limitations.extend([
        'Regexes/cues estimate observable behavior. They cannot certify every pedagogically valid wording or indirect spoiler.',
        'A small suite supports an exploratory experiment; interval estimates may be wide.',
        'Historical holdouts are excluded. Qwen pretraining-corpus membership is unknown.',
        'AI_CONTENT_REVIEW and DERIVED_VERIFIED record different evidence; neither establishes HUMAN_APPROVED.',
    ])
    return stats, coverage, blockers, auto_limitations


def assemble(source):
    previous, payload = source_inputs(source)
    active, suites_as_lists = collect(previous, payload)
    splits = {split: [row for row, _ in rows] for split, rows in active.items()}
    locators = {row['id']: locus for rows in active.values() for row, locus in rows}
    suites = {stage: {case['id']: case for case in cases} for stage, cases in suites_as_lists.items()}
    check_scope(splits, locators, suites)
    stats, coverage, blockers, limits = quality(splits, locators, suites)
    contents = {split + '.jsonl': emit(rows) for split, rows in splits.items()}
    contents.update({'validation_cases.jsonl': emit(suites['validation'].values()),
                     'holdout.jsonl': emit(suites['holdout'].values())})
    contents.update({key: value for key, value in payload.items() if key.startswith('LICENSE-')})
    contents['ATTRIBUTION.txt'] = payload['ATTRIBUTION.txt'] + (
        b'\nSpecialized tutor experiment includes bounded project-original oracle fixtures. '
        b'AI review and automated answer checks are separately recorded.\n'
    )
    manifest = {
        'schema_version': 1, 'dataset': VERSION, 'source_archive_sha256': SOURCE_SHA256,
        'status': 'DATA_NOT_READY' if blockers else READY, 'ready_for_production': False,
        'readiness_blockers': blockers, 'scope': 'exploratory_academic_experiment',
        'production_status': 'NOT_EVALUATED_FOR_PRODUCTION', 'human_approval': 'NOT_ATTESTED_BY_HUMAN',
        'model': {'id': MODEL_ID, 'revision': MODEL_REVISION}, 'tokenizer_sha256': previous['tokenizer_sha256'],
        'protected_holdouts': previous['protected_holdouts'], 'records': locators,
        'sources': {**previous['sources'], SOURCE: SOURCE_RIGHTS}, 'distribution': stats, 'coverage': coverage,
        'reference_verification': {'ai_content_review_source_record_count': 41,
                                   'ai_content_review_selected_record_count': sum(
                                       'ai_content_review' in x for x in locators.values())},
        'limitations': limits, 'sha256': {key: digest_bytes(value) for key, value in contents.items()},
    }
    return manifest, contents


def load_package(path, *, require_ready=False):
    manifest, payload = read_package(path)
    return validate_package(manifest, payload, require_ready=require_ready)


def validate_package(manifest, payload, *, require_ready=False):
    """Check the decoded dataset after the input transport has verified its checksums."""
    if (manifest.get('dataset') != VERSION or manifest.get('source_archive_sha256') != SOURCE_SHA256
            or manifest.get('ready_for_production') is not False
            or manifest['model'] != {'id': MODEL_ID, 'revision': MODEL_REVISION}
            or manifest.get('human_approval') != 'NOT_ATTESTED_BY_HUMAN'):
        raise ValueError('Gói chuyên biệt không khớp nguồn hoặc phạm vi thí nghiệm.')
    splits = {split: rows_from(payload[split + '.jsonl']) for split in SPLITS}
    suites = {stage: rows_from(payload[file]) for stage, file in
              (('validation', 'validation_cases.jsonl'), ('holdout', 'holdout.jsonl'))}
    if any(len(cases) != len({case['id'] for case in cases}) for cases in suites.values()):
        raise ValueError('Ca đánh giá trùng ID.')
    suites = {stage: {case['id']: case for case in cases} for stage, cases in suites.items()}
    locators = manifest['records']
    check_scope(splits, locators, suites)
    stats, coverage, blockers, _ = quality(splits, locators, suites)
    status = 'DATA_NOT_READY' if blockers else READY
    if (manifest['status'] != status or manifest['readiness_blockers'] != blockers
            or manifest['distribution'] != stats or manifest['coverage'] != coverage):
        raise ValueError('Manifest không khớp kiểm tra chất lượng dữ liệu.')
    if require_ready and status != READY:
        raise ValueError('DATA_NOT_READY: ' + '; '.join(blockers))
    return manifest, splits, suites['validation'], suites['holdout']


def build(source, output):
    if output.exists():
        raise FileExistsError(output)
    manifest, payload = assemble(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x') as archive:
        for name, blob in sorted({**payload, 'manifest.json': json_bytes(manifest) + b'\n'}.items()):
            archive.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    load_package(output)
    return {'sha256': digest_bytes(output.read_bytes()), 'status': manifest['status'],
            'distribution': manifest['distribution'], 'coverage': manifest['coverage'],
            'blockers': manifest['readiness_blockers']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), ensure_ascii=False, indent=2))
