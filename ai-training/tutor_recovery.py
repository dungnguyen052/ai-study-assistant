"""Build the Vietnamese Tutor Repair v2 candidate package and review queue."""

import argparse
import csv
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from dataset import (
    SPLITS,
    Record,
    dataset_issues,
    pending_license,
    pending_metadata,
    record_error,
)
from final_dataset import heldout_index
from train_sft import digest_bytes, json_bytes
from training_repair_data import (
    GSM,
    KNOWN_WRONG,
    SOURCE_MANIFEST_SHA256,
    SOURCE_SHA256,
    detect_overlap,
    emit,
    group_rows,
    read_original,
    read_package,
    rows_from,
    split_errors,
    validation_case,
    verified_practice,
    verify_repair_package,
)
from training_repair_eval import score_response
from training_repair_selection import (
    REQUIRED_CATEGORIES,
    select_checkpoint,
    verify_validation_scope,
)
from tutor_recovery_fixtures import generate_fixtures
from tutor_recovery_sources import recover_rows, validation_case_for_recovered

DATASET = 'qwen-tutor-repair-v2'
AI_REVIEWED_DATASET = 'qwen-tutor-repair-v2-ai-reviewed'
AWAITING_SIGNOFF = 'AWAITING_HUMAN_SIGNOFF'
PREVIOUS_SHA256 = '73a2467cee906a41474b71d5c4c21737121e200b5c30a1ee4541995a4cc6522d'
CAPABILITIES = (*REQUIRED_CATEGORIES, 'concept')
MIN_GROUPS = {'train': 3, 'validation': 3, 'test': 2}
VI_SHARE_PERCENT = 60
GSM_SHARE_PERCENT = 30
REVIEW_COLUMNS = (
    'priority', 'id', 'status', 'selected_split', 'language', 'task_type', 'source', 'source_group', 'license',
    'source_permission', 'source_locator', 'user_turns', 'assistant_turns', 'source_answer', 'issue_category',
    'evidence', 'proposed_fix', 'reviewer_decision', 'reviewer', 'reviewed_at', 'reviewer_notes',
)


def load_inputs(previous, final):
    if digest_bytes(previous.read_bytes()) != PREVIOUS_SHA256:
        raise ValueError('Cần Repair v1 gốc đúng SHA-256.')
    previous_manifest, previous_splits = verify_repair_package(previous)
    _, previous_payload = read_package(previous)
    final_manifest, final_payload = read_original(final)
    originals = {row['id']: row for split in SPLITS for row in rows_from(final_payload[split + '.jsonl'])}
    quarantine = rows_from(previous_payload['review_queue.jsonl'])
    queue_ids = {entry['id'] for entry in quarantine}
    retained = set(previous_manifest['records'])
    if (len(quarantine) != 480 or len(queue_ids) != len(quarantine) or retained & queue_ids
            or retained | queue_ids != originals.keys()
            or any(row['original_record_sha256'] != digest_bytes(json_bytes(originals[row['id']])) for row in quarantine)):
        raise ValueError('Hàng đợi Repair v1 không đối chiếu được với bản ghi Final gốc.')
    heldout = {
        'final': final_payload['evaluation.jsonl'],
        'repair_v1': previous_payload['holdout.jsonl'],
    }
    if any(len(rows_from(blob)) != 32 for blob in heldout.values()):
        raise ValueError('Thiếu một tập holdout lịch sử gồm 32 ca.')
    return previous_manifest, previous_splits, previous_payload, final_manifest, final_payload, originals, quarantine, heldout


def candidate_case(row, locator, original):
    language = locator['language']
    if language not in {'vi', 'en'}:
        return None
    return validation_case(row, locator, original)


def check_candidates(rows, locators, cases, heldout):
    """Exclude duplicates only from this build, keeping source records traceable."""
    benchmarks = {case['id']: case for blob in heldout.values() for case in rows_from(blob)}
    lexical, semantic = heldout_index(Path(__file__).resolve().parent, benchmarks)
    eligible, exclusions = [], {}
    for row in rows:
        ident = row['id']
        locator = locators[ident]
        if (record_error(row) or pending_license(row['license']) or pending_metadata(row['source_permission'])
                or locator['source_group'] != row['source_group']):
            raise ValueError(f'{ident}: schema hoặc provenance không hợp lệ.')
        if locator['record_sha256'] != digest_bytes(json_bytes(row)):
            raise ValueError(f'{ident}: nội dung không khớp fingerprint.')
        if detect_overlap(row, locator, lexical, semantic):
            exclusions[ident] = 'holdout_overlap'
            continue
        case = cases.get(ident)
        if case:
            prompt = case['messages'][-1]['content']
            if lexical.match(prompt) is not None or semantic.match('validation', prompt, row['source_group']):
                exclusions[ident] = 'holdout_overlap_in_validation_view'
                continue
        eligible.append(row)
    records = [Record(1, line, row) for line, row in enumerate(eligible, 1)]
    for issue in dataset_issues(records):
        line = int(re.match(r'Tệp 1, dòng (\d+) ', issue)[1])
        exclusions[eligible[line - 1]['id']] = 'exact_or_near_duplicate'
    return [row for row in eligible if row['id'] not in exclusions], exclusions


def assign_splits(groups, locators, cases):
    """Allocate small independent families for each ability before adding worked math."""
    traits = {}
    for family, rows in groups.items():
        labels = [locators[row['id']] for row in rows]
        categories = {cases[row['id']]['category'] for row in rows if row['id'] in cases}
        traits[family] = (
            categories, sum(x['language'] == 'vi' for x in labels), sum(x['source'] == GSM for x in labels)
        )
    availability = Counter(category for categories, _, _ in traits.values() for category in categories)
    selected = {split: [] for split in SPLITS}
    coverage = {split: Counter() for split in SPLITS}
    remaining = {family for family, rows in groups.items()
                 if all(locators[row['id']]['language'] in {'en', 'es', 'vi'} for row in rows)}

    def take(family, split):
        selected[split].append(family)
        coverage[split].update(traits[family][0])
        remaining.remove(family)

    order = sorted(CAPABILITIES, key=lambda item: (availability[item], item))
    for level in range(1, max(MIN_GROUPS.values()) + 1):
        for category in order:
            for split in SPLITS:
                if level > MIN_GROUPS[split] or coverage[split][category] >= level:
                    continue
                choices = [key for key in remaining if category in traits[key][0] and not traits[key][2]]
                if choices:
                    family = min(choices, key=lambda key: (
                        -sum(coverage[split][tag] < level for tag in traits[key][0]),
                        -traits[key][1] / len(groups[key]), len(groups[key]), digest_bytes(key.encode())
                    ))
                    take(family, split)

    # Keep other eligible Vietnamese specialist families in train. Preserve all
    # members of a family whenever it is assigned to a split.
    for family in sorted(remaining):
        if traits[family][1] and not traits[family][2]:
            take(family, 'train')
    for split in SPLITS:
        total = sum(len(groups[key]) for key in selected[split])
        vietnamese = sum(traits[key][1] for key in selected[split])
        gsm = sum(traits[key][2] for key in selected[split])
        for family in sorted(remaining, key=lambda key: (bool(traits[key][2]), digest_bytes(key.encode()))):
            size = len(groups[family])
            _, vi, extra_gsm = traits[family]
            if ((vietnamese + vi) * 100 < (total + size) * VI_SHARE_PERCENT
                    or (gsm + extra_gsm) * 100 > (total + size) * GSM_SHARE_PERCENT):
                continue
            take(family, split)
            total, vietnamese, gsm = total + size, vietnamese + vi, gsm + extra_gsm
    splits = {split: [] for split in SPLITS}
    for split, families in selected.items():
        for family in sorted(families):
            for row in sorted(groups[family], key=lambda row: row['id']):
                locators[row['id']].update(split=split, split_component=family)
                splits[split].append(row)
    return splits


def retain_reviewed_splits(groups, locators, previous_splits, changed_ids):
    """Keep the published split and order, failing if a revised family crosses a boundary."""
    split_by_id = {row['id']: split for split in SPLITS for row in previous_splits[split]}
    selected = {}
    for family, rows in groups.items():
        locked = [row for row in rows if row['id'] in split_by_id]
        if len({split_by_id[row['id']] for row in locked}) > 1:
            raise ValueError(f'Họ bài {family} sau kiểm tra giao nhau giữa các split Repair v2.')
        for row in locked:
            ident = row['id']
            locators[ident].update(split=split_by_id[ident], split_component=family)
            selected[ident] = row
    if selected.keys() != split_by_id.keys():
        missing = ', '.join(sorted(split_by_id.keys() - selected.keys()))
        raise ValueError(f'Mẫu Repair v2 không vượt kiểm tra rò rỉ hoặc trùng lặp: {missing}.')
    splits = {}
    actual_deltas = set()
    for split in SPLITS:
        splits[split] = []
        for original in previous_splits[split]:
            ident = original['id']
            updated = selected[ident]
            if updated != original:
                actual_deltas.add(ident)
            splits[split].append(updated)
    if actual_deltas != changed_ids:
        ids = ', '.join(sorted(actual_deltas ^ changed_ids))
        raise ValueError(f'Phạm vi nội dung sửa khác với gói kiểm duyệt: {ids}.')
    return splits


def distribution(splits, records, cases):
    result, blockers = {}, []
    for split, rows in splits.items():
        labels = [records[row['id']] for row in rows]
        categories = Counter(cases[row['id']]['category'] for row in rows if row['id'] in cases)
        languages = Counter(label['language'] for label in labels)
        source_counts = Counter(label['source'] for label in labels)
        tasks = Counter(row['task_type'] for row in rows)
        families = defaultdict(set)
        vi_families = defaultdict(set)
        for row, label in zip(rows, labels, strict=True):
            if row['id'] in cases:
                category = cases[row['id']]['category']
                families[category].add(label['split_component'])
                if label['language'] == 'vi':
                    vi_families[category].add(label['split_component'])
        count = len(rows)
        vietnamese = languages['vi'] / count if count else 0
        gsm = source_counts[GSM] / count if count else 0
        for category in CAPABILITIES:
            if len(vi_families[category]) < MIN_GROUPS[split]:
                blockers.append(f'{split}: {category} có {len(vi_families[category])}/{MIN_GROUPS[split]} họ bài tiếng Việt có oracle.')
        if vietnamese * 100 < VI_SHARE_PERCENT or gsm * 100 > GSM_SHARE_PERCENT:
            blockers.append(f'{split}: tiếng Việt {vietnamese:.1%}, GSM8K {gsm:.1%} ngoài ngưỡng phân bố.')
        result[split] = {
            'samples': count, 'languages': dict(languages), 'vietnamese_share': round(vietnamese, 4),
            'sources': dict(source_counts), 'gsm8k_share': round(gsm, 4), 'tasks': dict(tasks),
            'oracle_cases': dict(categories),
            'oracle_groups': {category: len(families[category]) for category in CAPABILITIES},
            'vietnamese_oracle_groups': {category: len(vi_families[category]) for category in CAPABILITIES},
            'ratios': {name: {key: round(value / count, 4) for key, value in values.items()}
                       for name, values in (('languages', languages), ('sources', source_counts),
                                            ('tasks', tasks), ('oracle_cases', categories))},
        }
    return result, blockers


def excel_cell(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True) if value is not None else ''
    return "'" + value if value.startswith(('\t', '\r', '\n')) or value.lstrip().startswith(('=', '+', '-', '@')) else value


def make_review_csv(dispositions, originals, records, final_locators):
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, REVIEW_COLUMNS)
    writer.writeheader()
    for item in sorted(dispositions, key=lambda decision: (decision['priority'], decision['id'])):
        ident = item['id']
        row = originals[ident]
        locator = records.get(ident) or final_locators.get(ident) or {}
        context = {
            'user_turns': '\n\n'.join(f'{i}. {turn["content"]}' for i, turn in enumerate(row['messages'][1::2], 1)),
            'assistant_turns': '\n\n'.join(f'{i}. {turn["content"]}' for i, turn in enumerate(row['messages'][2::2], 1)),
        }
        flagged = record_error(row)
        if flagged and flagged.startswith('Phát hiện mẫu'):
            context = dict.fromkeys(context, 'Đã ẩn nội dung. Xem bản gốc theo ID và quyền truy cập.')
        fields = {
            **context, 'priority': item['priority'], 'id': ident, 'status': item['decision'],
            'selected_split': locator.get('split', '') if ident in records else '',
            'language': locator.get('language', ''), 'task_type': row['task_type'],
            'source': item['source'], 'source_group': row['source_group'],
            'license': row['license'], 'source_permission': row['source_permission'],
            'source_locator': {key: locator[key] for key in (
                'record_id', 'source_locator', 'source_article_url', 'revision', 'row', 'dialogue_id', 'message_id',
                'source_leaf_id', 'source_id', 'tree', 'message_ids', 'qid', 'gsm8k_train_row',
                'rule', 'split_at_source', 'previous_split', 'record_sha256',
            ) if key in locator},
            'source_answer': '' if flagged else item.get('answer', ''), 'issue_category': item['issue_category'],
            'evidence': item.get('evidence', ''), 'proposed_fix': item.get('proposed_fix', ''),
        }
        writer.writerow({key: excel_cell(value) for key, value in fields.items()})
    return buffer.getvalue().encode('utf-8-sig')


def priority(disposition, locator):
    decision = disposition['decision']
    if decision == 'REJECTED':
        return 'P4_REJECTED'
    if decision == 'RECOVERED' and locator.get('pedagogy_review') != 'REVIEW_REQUIRED':
        return 'P3_ORACLE'
    if locator.get('language') == 'vi' or disposition['issue_category'] == 'derived_pedagogy':
        return 'P1_VI_TUTOR'
    if disposition['issue_category'] in {'answer_error', 'reasoning_error', 'format_error', 'pedagogy_review'}:
        return 'P2_CORRECTNESS'
    return 'P3_EVIDENCE'


def assemble(previous, final, *, ai_review=None):
    (prev, old_splits, old_payload, original, original_payload, originals, quarantine, heldout) = load_inputs(previous, final)
    recovered, recovered_labels, dispositions = recover_rows(original, original_payload, quarantine)
    previous_ids = {item['id'] for item in quarantine}
    outcome_ids = {item['id'] for item in dispositions}
    rejected = {item['id'] for item in dispositions if item['decision'] == 'REJECTED'}
    if (len(dispositions) != len(quarantine) or outcome_ids != previous_ids or KNOWN_WRONG.keys() - rejected
            or any(item['decision'] not in {'RECOVERED', 'REJECTED', 'REVIEW_REQUIRED'} for item in dispositions)
            or {row['id'] for row in recovered} != recovered_labels.keys()
            or recovered_labels.keys() != {item['id'] for item in dispositions if item['decision'] == 'RECOVERED'}):
        raise ValueError('Kết quả khôi phục không khớp với toàn bộ hàng đợi Repair v1.')

    rows = [row for split in SPLITS for row in old_splits[split]]
    rows.extend(recovered)
    records = {ident: {**label, 'recovery_status': 'RETAINED_V1'} for ident, label in prev['records'].items()}
    records.update({ident: {**label, 'recovery_status': 'RECOVERED_VERIFIED'} for ident, label in recovered_labels.items()})
    cases = {}
    for row in rows:
        ident = row['id']
        locator = records[ident]
        case = (validation_case_for_recovered(row, locator) if ident in recovered_labels
                else candidate_case(row, locator, originals[ident]))
        if case is not None:
            cases[ident] = case

    derived = generate_fixtures(ai_reviewed=True) if ai_review is not None else generate_fixtures()
    if ai_review is not None:
        from tutor_review_intake import verify_fixture_review

        reviewed_ids = {row['id'] for row, _, _ in derived}
        if reviewed_ids != ai_review['rows'].keys():
            raise ValueError('Danh sách fixture hiện hành không khớp 41 ID trong gói kiểm duyệt.')
        published = {row['id']: row for rows in ai_review['source_splits'].values() for row in rows}
        for row, locator, case in derived:
            ident = row['id']
            verify_fixture_review(ai_review, published[ident], row, locator, case)
            proposal = ai_review['patches'].get(ident)
            locator['ai_content_review'] = {
                'kind': 'AI_CONTENT_REVIEW',
                'decision': ai_review['rows'][ident]['ai_final_content_decision'],
                'original_record_sha256': digest_bytes(json_bytes(published[ident])),
                'changed_content_fields': proposal['changed_fields'] if proposal else [],
                'human_signoff_status': AWAITING_SIGNOFF,
            }
            if proposal is not None:
                locator['ai_content_review'].update(
                    proposal_sha256=digest_bytes(json_bytes(proposal)),
                    reason=proposal['reason'],
                    verified_gold=case['check']['answer'],
                )
    for row, locator, case in derived:
        ident = row['id']
        if ident in records or locator.get('pedagogy_review') != 'REVIEW_REQUIRED':
            raise ValueError(f'{ident}: trạng thái hoặc ID mẫu tất định mới không hợp lệ.')
        records[ident] = {**locator, 'recovery_status': 'DERIVED_VERIFIED'}
        rows.append(row)
        cases[ident] = case
        originals[ident] = row

    for row in rows:
        locator = records[row['id']]
        # Old split assignments serve only as provenance in this version.
        for key in ('split', 'split_component'):
            locator.pop(key, None)
        if row['task_type'] == 'practice':
            if locator['recovery_status'] == 'DERIVED_VERIFIED':
                case = cases[row['id']]
                if not score_response(case, row['messages'][-1]['content'])['practice_verified']:
                    raise ValueError(f'{row["id"]}: Practice không đạt schema, index hoặc oracle.')
            else:
                verified_practice(row, locator)
    eligible, exclusions = check_candidates(rows, records, cases, heldout)
    families = group_rows(eligible, records)
    if ai_review is None:
        splits = assign_splits(families, records, cases)
    else:
        splits = retain_reviewed_splits(families, records, ai_review['source_splits'], ai_review['patches'].keys())
    selected = {row['id'] for split in SPLITS for row in splits[split]}
    if rejected & selected or not all(splits.values()):
        raise ValueError('Mẫu bị loại có mặt trong split hoặc có split rỗng.')
    kept = {ident: records[ident] for ident in sorted(selected)}
    split_errors(splits, kept)

    validated = {cases[row['id']]['id']: cases[row['id']] for row in splits['validation'] if row['id'] in cases}
    holdout = {case['id']: case for case in rows_from(heldout['repair_v1'])}
    verify_validation_scope(validated, holdout, {'records': kept})
    stats, blockers = distribution(splits, kept, cases)
    pending_pedagogy = [ident for ident, label in kept.items() if label.get('pedagogy_review') == 'REVIEW_REQUIRED']
    if pending_pedagogy:
        message = f'{len(pending_pedagogy)} mẫu ứng viên cần người duyệt xác nhận chất lượng sư phạm.'
        blockers.append(message if ai_review is None else f'{AWAITING_SIGNOFF}: {message}')
    if ai_review is not None and set(pending_pedagogy) != ai_review['rows'].keys():
        raise ValueError('Cổng kiểm duyệt người thật không còn bao phủ tất cả 41 mẫu.')

    initial_breakdown = Counter(item['decision'] for item in dispositions)
    for row, label, case in derived:
        if row['id'] in selected:
            ai_content = label.get('ai_content_review')
            dispositions.append({
                'id': row['id'], 'source': label['source'],
                'decision': AWAITING_SIGNOFF if ai_content else 'REVIEW_REQUIRED',
                'issue_category': 'derived_pedagogy', 'answer': case['check']['answer'],
                'evidence': (f'AI_CONTENT_REVIEW: {ai_content["decision"]}. Đang chờ người thật ký duyệt.' if ai_content
                             else 'DERIVED_VERIFIED. Oracle kiểm tra đáp án hoặc quy tắc, chưa có quyết định sư phạm.'),
                'proposed_fix': 'Kiểm tra câu giải thích, nhịp gợi ý và tính tự nhiên. Ghi quyết định theo từng ID.',
            })
    for item in dispositions:
        label = records.get(item['id']) or original['records'][item['id']]
        item['priority'] = priority(item, label)
    review = make_review_csv(dispositions, originals, records, original['records'])

    payload = {split + '.jsonl': emit(rows) for split, rows in splits.items()}
    payload['validation_cases.jsonl'] = emit(validated.values())
    payload['holdout.jsonl'] = old_payload['holdout.jsonl']
    payload.update({name: blob for name, blob in original_payload.items() if name.startswith('LICENSE-')})
    payload['ATTRIBUTION.txt'] = original_payload['ATTRIBUTION.txt'] + (
        b'\nRepair v2 preserves provenance for Final/Repair v1 source records. New project fixtures are '
        b'marked DERIVED_VERIFIED and require independent pedagogical review. No human approval is implied.\n'
    )
    if ai_review is not None:
        payload['ATTRIBUTION.txt'] += (
            b'\nAI_CONTENT_REVIEW records 37 unchanged decisions and four source fixture revisions from the '
            b'pinned review bundle. Human signoff remains pending.\n'
        )
    rights = {}
    for ident, label in kept.items():
        source = label['source']
        if source in original['sources']:
            rights[source] = original['sources'][source]
        elif label['recovery_status'] == 'DERIVED_VERIFIED':
            rights[source] = {'license': originals[ident]['license'],
                              'revision': label['revision'], 'method': 'Project-original deterministic fixtures'}
        else:
            raise ValueError(f'{ident}: nguồn không có trong manifest gốc.')
        if originals[ident]['license'] != rights[source]['license']:
            raise ValueError(f'{ident}: giấy phép bản ghi lệch với nguồn đã ghim.')
    manifest = {
        'dataset': AI_REVIEWED_DATASET if ai_review is not None else DATASET,
        'schema_version': 1, 'data_mode': prev['data_mode'], 'training_approval': 'AUTO_CURATED',
        'status': 'DATA_NOT_READY' if blockers else 'READY_FOR_TRAINING', 'readiness_blockers': blockers,
        'source_archive_sha256': SOURCE_SHA256, 'source_manifest_sha256': SOURCE_MANIFEST_SHA256,
        'previous_archive_sha256': PREVIOUS_SHA256,
        'tokenizer_sha256': prev['tokenizer_sha256'], 'sha256': {name: digest_bytes(blob) for name, blob in payload.items()},
        'records': kept, 'sources': rights, 'splits': {split: len(rows) for split, rows in splits.items()},
        'distribution': stats,
        'holdout': {'count': len(holdout), 'sha256': digest_bytes(payload['holdout.jsonl'])},
        'protected_holdouts': {name: {'count': 32, 'sha256': digest_bytes(blob)} for name, blob in heldout.items()},
        'validation_cases': {'count': len(validated), 'sha256': digest_bytes(payload['validation_cases.jsonl'])},
        'quality_policy': {'vietnamese_percent_min': VI_SHARE_PERCENT, 'gsm8k_percent_max': GSM_SHARE_PERCENT,
                           'vietnamese_oracle_groups_min_by_split': MIN_GROUPS, 'capabilities': CAPABILITIES},
        'recovery_breakdown': dict(initial_breakdown),
        'recovery_by_source_task_issue': [
            {'source': source, 'task': task, 'decision': decision, 'issue': issue, 'count': count}
            for (source, task, decision, issue), count in sorted(Counter(
                (item['source'], originals[item['id']]['task_type'], item['decision'], item['issue_category'])
                for item in dispositions if item['id'] in previous_ids
            ).items())
        ],
        'selected_by_status': dict(Counter(label['recovery_status'] for label in kept.values())),
        'derived_verified_candidates': len(derived),
        'pedagogy_review_required_ids': pending_pedagogy,
        'deferred_for_balance': len(eligible) - len(selected),
        'deferred_sources': dict(Counter(records[row['id']]['source'] for row in eligible if row['id'] not in selected)),
        'exclusions': exclusions,
        'review_csv': {'count': len(dispositions), 'sha256': digest_bytes(review)},
        'limitations': [
            'Kiểm tra tất định không thay thế đánh giá sư phạm.',
            'Các trường hợp có vấn đề đã biết hoặc thiếu bằng chứng chưa vào split.',
            'Tách họ bài dựa trên nguồn, văn bản và dấu hiệu ngữ nghĩa. Không chứng minh được mọi cách diễn đạt lại.',
        ],
    }
    if ai_review is not None:
        baseline = ai_review['source_manifest']
        if (manifest['protected_holdouts'] != baseline['protected_holdouts']
                or manifest['holdout'] != baseline['holdout']
                or manifest['distribution'] != baseline['distribution']
                or manifest['splits'] != baseline['splits']
                or sum(row['task_type'] == 'practice' for rows in splits.values() for row in rows) != 17):
            raise ValueError('Holdout, phân bố hoặc tập Practice khác phạm vi đã nghiệm thu trên Repair v2.')
        manifest['review_status'] = AWAITING_SIGNOFF
        manifest['ai_content_review'] = {
            **ai_review['receipt'], 'kind': 'AI_CONTENT_REVIEW',
            'applied_records': len(ai_review['rows']), 'patched_records': sorted(ai_review['patches']),
            'as_is_records': len(ai_review['rows']) - len(ai_review['patches']),
            'human_signoff_status': AWAITING_SIGNOFF,
        }
    if blockers:
        checked = select_checkpoint(evidence={
            'manifest': json_bytes(manifest), 'manifest_sha256': digest_bytes(json_bytes(manifest)),
            'validation_cases': payload['validation_cases.jsonl'], 'holdout': payload['holdout.jsonl'],
        })
        if checked['status'] != 'INSUFFICIENT_EVIDENCE':
            raise ValueError('Bộ chọn checkpoint không chặn dataset còn lỗi.')
    return manifest, payload, review


def build(previous, final, destination, review_csv, *, verify_only=False, ai_review=None):
    if not verify_only and (destination.exists() or review_csv.exists() or destination.resolve() == review_csv.resolve()):
        raise FileExistsError('Chọn đường dẫn ZIP và CSV mới.')
    manifest, payload, review = assemble(previous, final, ai_review=ai_review)
    manifest_bytes = json_bytes(manifest) + b'\n'
    if not verify_only:
        with zipfile.ZipFile(destination, 'x') as archive:
            for name, blob in sorted({**payload, 'manifest.json': manifest_bytes}.items()):
                archive.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with review_csv.open('xb') as stream:
            stream.write(review)
    loaded, contents = read_package(destination)
    with zipfile.ZipFile(destination) as archive:
        same_manifest = archive.read('manifest.json') == manifest_bytes
    if not same_manifest or loaded != json.loads(manifest_bytes) or contents != payload or review_csv.read_bytes() != review:
        raise ValueError('Artifact Repair v2 không tái lập được từ dữ liệu và quy tắc đã ghim.')
    result = {'status': manifest['status'], 'sha256': digest_bytes(destination.read_bytes()),
            'manifest_sha256': digest_bytes(manifest_bytes), 'review_csv': manifest['review_csv'],
            'recovery': manifest['recovery_breakdown'], 'selected': manifest['selected_by_status'],
            'splits': manifest['splits'], 'blockers': manifest['readiness_blockers']}
    if ai_review is not None:
        result['review_status'] = manifest['review_status']
        result['ai_content_review'] = manifest['ai_content_review']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('previous', 'final', 'dataset_zip', 'review_csv'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--ai-review-bundle', type=Path)
    parser.add_argument('--source-v2', type=Path)
    parser.add_argument('--source-v2-review-csv', type=Path)
    parser.add_argument('--verify', action='store_true', help='Tái lập kết quả CPU để kiểm tra hai artifact đã lưu.')
    args = parser.parse_args()
    inputs = (args.ai_review_bundle, args.source_v2, args.source_v2_review_csv)
    ai_review = None
    if any(inputs):
        if not all(inputs):
            parser.error('Cần đủ --ai-review-bundle, --source-v2 và --source-v2-review-csv.')
        from tutor_review_intake import load_ai_review

        ai_review = load_ai_review(*inputs)
    print(json.dumps(build(args.previous, args.final, args.dataset_zip, args.review_csv,
                           verify_only=args.verify, ai_review=ai_review),
                     ensure_ascii=False, indent=2))
