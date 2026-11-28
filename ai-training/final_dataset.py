"""Select and verify the Final dataset without rewriting historical training material."""

import argparse
import json
import re
import tempfile
import unicodedata
import zipfile
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from benchmark import load_cases as regression_cases
from benchmark import parse_json, valid_practice_json
from benchmark_v2 import generate_cases as historical_cases
from curate_pilot import plain
from curate_v2 import DIAL, GSM, LOCAL, checked_expression, clean_source, gives_answer
from dataset import SPLITS, normalize
from evaluation_leakage import RELEASES, BenchmarkPrompts
from final_holdout import generate_cases, load_cases
from train_sft import (
    AUTO_CURATED_PILOT,
    digest_bytes,
    digest_file,
    extract_pilot_zip,
    json_bytes,
    load_splits,
)

FINAL_TAG = 'qwen-tutor-final'
QASC = 'allenai/qasc'
ORIGINAL = 'AI Study Assistant V2.1 original exercises'
FOUNDATIONS = {'OpenAssistant/oasst1', 'databricks/databricks-dolly-15k'}
PLAN = {'data_mode': AUTO_CURATED_PILOT, 'source': 'auto-curated-pilot', 'scope': 'full'}
TERSE = {'Stanford SQuAD 2.0', 'QuAC'}
NUMBER = r'-?\d[\d,]*(?:\.\d+)?'
EQUATION = re.compile(rf'(?<![\d.])(?P<left>\(?{NUMBER}(?:[ ()]*[+*/×÷\-][ ()]*{NUMBER})+\)?)'
                      rf'[ \t]*=[ \t]*(?P<right>{NUMBER}(?:[ \t]*/[ \t]*\d+)?)(?![\d]|[.,]\d)')
FINAL_NUMBER = re.compile(rf'\n\nAnswer: ({NUMBER}(?:/\d+)?)\s*\Z')
WORDS = re.compile(r'[^\W\d_]+', re.UNICODE)
OPERANDS = re.compile(r'(?<!\w)\d+(?:[.,]\d+)?')
ACTION = re.compile(r'\b(?:add|count|subtract|multiply|divid\w*|percent|per\b|total|difference|'
                    r'compar\w*|remaining|\d+|sum|same amount|each|price|before|after|times|twice|'
                    r'group|share|half|number|fraction|round|first step)\b', re.IGNORECASE)
CODE_TEXT = re.compile(r'```|(?:^|\n)\s*(?:def\s+|import\s+|from\s+\w+\s+import\s+|print\()', re.IGNORECASE)
UNWANTED_PROSE = re.compile(r'\b(?:essay|roleplay|story|as an ai|celebrity|anti-vaccine|harmful|medical advice)\b',
                            re.IGNORECASE)
# Provide extra held-out families in both languages in addition to lexical matching. These are conservative exclusions.
HELD_FAMILIES = (
    r'\b(?:hamming|setdefault|pigeonhole|dirichlet)\b',
    r'(?:median|trung vị).{0,100}(?:outlier|ngoại lai|dominates|91)',
    r'(?:resistance|điện trở).{0,90}(?:parallel|song song)|(?:parallel|song song).{0,90}(?:resistance|điện trở)',
    r'(?:percentage points?|điểm phần trăm).{0,95}(?:relative|tương đối)',
    r'(?:zip\s*\(|setdefault\s*\(|hamming distance|floor division|phép chia lấy phần nguyên)',
    r'(?:binary|nhị phân|bộ mã).{0,60}(?:choose freely|chọn tự do|number of (?:codes|combinations)|số mã)',
    r'(?:weighted (?:mean|average)|trung bình có trọng số).{0,95}(?:sample|mẫu|nhóm)',
    r'(?:air ?quality|birch harbor|moss comet|xuân cốc|mưa kính|lumen archive|kestrel tank)',
)
HELD_TOPIC = re.compile('|'.join(HELD_FAMILIES), re.IGNORECASE)
LOCAL_RELATED_RULES = {'bit-width', 'two-discounts', 'reverse-tax', 'negative-distributive', 'claim-vs-evidence'}
WORD_ALIAS = {
    'average': 'mean', 'trungbinh': 'mean', 'weighted': 'weight', 'trongso': 'weight', 'sample': 'sample', 'mau': 'sample',
    'discount': 'discount', 'giamgia': 'discount', 'price': 'price', 'gia': 'price', 'original': 'original',
    'bandau': 'original', 'remain': 'rest', 'conlai': 'rest', 'remaining': 'rest', 'rest': 'rest',
    'list': 'list', 'danhsach': 'list', 'index': 'index', 'chiso': 'index', 'sequence': 'sequence', 'dayso': 'sequence',
    'store': 'store', 'kho': 'store', 'total': 'total', 'tong': 'total', 'seconds': 'second', 'giay': 'second',
    'resistance': 'resistance', 'dientro': 'resistance', 'parallel': 'parallel', 'songsong': 'parallel',
    'điểm phần trăm': 'percentagepoint', 'percentagepoint': 'percentagepoint',
}
STOP = {'a', 'an', 'the', 'of', 'and', 'is', 'are', 'what', 'how', 'many', 'if', 'with', 'in', 'to', 'give', 'using',
        'only', 'answer', 'explain', 'trinh', 'bay', 'em', 'hay', 'mot', 'cua', 'cho', 'nao', 'bao', 'nhieu', 'tai',
        'sao', 'duoc', 'neu', 'sau', 'trong', 'tinh', 'tung', 'your', 'you', 'case', 'final', 'prompt'}


def arithmetic(text):
    values = []
    for match in EQUATION.finditer(text):
        left, right = (checked_expression(match[name]) for name in ('left', 'right'))
        if left != right:
            raise ValueError('visible arithmetic conflict')
        values.append(right)
    return values


def code_oracle(rule):
    """Execute only these fixed project examples, never a string from a dataset."""
    samples = [0, -2, 3]
    if rule == 'edge-zero':
        return sum(value % 2 == 0 for value in samples) == 2 and sum(value > 0 and value % 2 == 0 for value in samples) == 0
    if rule == 'dedup-order':
        return list(dict.fromkeys([3, 1, 3, 2, 1])) == [3, 1, 2]
    if rule == 'mutable-boundary':
        return list(range(3, 6)) == [3, 4, 5] and list(range(3, 5)) == [3, 4]
    if rule == 'modulo-buckets':
        return [value % 3 for value in range(6)] == [0, 1, 2, 0, 1, 2]
    if rule == 'string-int':
        return '8' + '9' == '89' and int('8') + int('9') == 17
    if rule == 'mutable-alias':
        a = [2, 4]
        b = a
        b.append(6)
        return a == [2, 4, 6] and a is not a.copy()
    return False


def practice_oracle(rule, prompt):
    values = tuple(int(number) for number in OPERANDS.findall(prompt))
    if rule == 'protocol-payload' and len(values) == 2 and re.search(r'\b(?:six|sáu)\b', prompt, re.IGNORECASE):
        return values[0] - 6 * values[1]
    if rule == 'distance-count-bin' and len(values) == 3:
        return Fraction(values[0] - values[1], values[2])
    if rule == 'wave-travel-path' and len(values) == 1:
        return Fraction(values[0], 2)
    if (rule == 'data-rate' and len(values) == 3 and values[1] == 1
            and re.search(r'\b(?:one minute|một phút)\b', prompt, re.IGNORECASE)):
        return values[0] * values[2] * 60
    if rule == 'elapsed-period' and len(values) == 2:
        return Fraction(values[1], values[0])
    if rule == 'wave-speed' and len(values) == 2:
        return values[0] * values[1]
    if rule == 'unit-cube-volume' and len(values) == 3:
        return values[0] * values[1] * values[2]
    if rule == 'celsius-fahrenheit' and len(values) == 1:
        return Fraction(values[0] * 9, 5) + 32
    raise ValueError('prompt has no verified Practice rule')


def check_practice(row, locator):
    prompt, response = (message['content'] for message in row['messages'][-2:])
    payload = parse_json(response)
    if locator['source'] == QASC:
        options = re.findall(r'^([0-5])\. (.+)$', prompt, re.MULTILINE)
        index = payload['correct_option_index']
        facts = re.findall(r'^Fact [12]: (.+)$', prompt, re.MULTILINE)
        if (set(payload) != {'correct_option_index', 'explanation'} or type(index) is not int or index != locator['correct_option_index']
                or not 2 <= len(options) <= 6 or not 0 <= index < len(options)
                or [int(number) for number, _ in options] != list(range(len(options)))
                or len({normalize(option) for _, option in options}) != len(options)
                or len(facts) != 2 or [digest_bytes(plain(value).encode()) for value in facts] != locator['source_facts']
                or not re.fullmatch(r'[A-H]', locator['source_answer_key'])):
            raise ValueError('multiple-choice indices, facts or key conflict')
        explanation = payload['explanation']
        if not explanation.startswith(' '.join(facts)) or not explanation.endswith(f'The supported option is {options[index][1]}.'):
            raise ValueError('selected option lacks matching provenance and explanation')
        return 'qasc_index_and_source_evidence'
    if not valid_practice_json(response) or payload['prompt'] not in prompt:
        raise ValueError('invalid Practice object')
    values = arithmetic(payload.get('explanation', ''))
    gold = practice_oracle(locator['rule'], payload['prompt'])
    if not values or values[-1] != gold or checked_expression(payload['options'][payload['correct_option_index']]) != gold:
        raise ValueError('verified arithmetic does not support selected option')
    return 'practice_arithmetic_oracle'


def check_record(row, pinned):
    source, rule = pinned['source'], pinned.get('rule', '')
    user = [message['content'] for message in row['messages'][1::2]]
    replies = [message['content'] for message in row['messages'][2::2]]
    first = pinned.get('question', user[0].split('\n\nMy attempted solution:', 1)[0])
    if source in TERSE:
        raise ValueError('extractive_qa')
    if not all(clean_source(text) for text in (*user, *replies)):
        raise ValueError('unsafe_or_private')
    if HELD_TOPIC.search(first) or rule in LOCAL_RELATED_RULES:
        raise ValueError('heldout_related_family')
    if row['task_type'] == 'practice':
        return check_practice(row, pinned)
    computed = [value for text in replies for value in arithmetic(text)]
    if source == GSM:
        gold = FINAL_NUMBER.search(replies[-1])
        if not gold or len(WORDS.findall(replies[-1])) < 12 or not computed or computed[-1] != checked_expression(gold[1]):
            raise ValueError('worked_solution_without_visible_oracle')
        if not pinned.get('verified_equations'):
            raise ValueError('missing_upstream_arithmetic_oracle')
        return 'visible_and_upstream_arithmetic'
    if source == DIAL:
        final = Fraction(pinned['verified_final'])
        if len(WORDS.findall(replies[0])) < 12 or not ACTION.search(replies[0]) or gives_answer(replies[0], final):
            raise ValueError('generic_or_answer_revealing_hint')
        return 'pinned_answer_hint_guard'
    if source == ORIGINAL:
        if code_oracle(rule):
            return 'project_code_oracle'
        if row['task_type'] == 'source_grounding' and (len(replies) != 2 or 'không đủ' not in replies[-1].casefold()
                                                       and 'does not provide' not in replies[-1].casefold()):
            raise ValueError('unverified_source_abstention')
        return 'project_arithmetic_oracle' if computed else 'project_dialogue_review_pending'
    if source == LOCAL:
        return 'project_arithmetic_oracle' if computed else 'project_dialogue_review_pending'
    if source in FOUNDATIONS:
        if CODE_TEXT.search('\n'.join((*user, *replies))) or UNWANTED_PROSE.search(first) or not 28 <= len(WORDS.findall(replies[0])) <= 330:
            raise ValueError('foundation_requires_prose_oracle_or_context')
        return 'source_prose_review_pending'
    raise ValueError('source_missing_evidence')


def normalized_concepts(text):
    folded = ''.join(char for char in unicodedata.normalize('NFKD', text.casefold().replace('đ', 'd')) if not unicodedata.combining(char))
    for pair in ('trung binh', 'trong so', 'giam gia', 'ban dau', 'con lai', 'danh sach', 'chi so', 'day so',
                 'dien tro', 'song song', 'percentage point', 'diem phan tram'):
        folded = folded.replace(pair, ' ' + pair.replace(' ', '') + ' ')
    words = {WORD_ALIAS.get(word, word) for word in WORDS.findall(folded) if word not in STOP and len(word) > 2}
    return words, frozenset(number.replace(',', '.') for number in OPERANDS.findall(folded))


class SemanticIndex:
    """Near-paraphrase filter with topical anchors and numeric operands, across split boundaries."""

    def __init__(self):
        self.entries = []
        self.index = defaultdict(set)

    def add(self, label, text, group):
        words, numbers = normalized_concepts(text)
        position = len(self.entries)
        self.entries.append((label, words, numbers, group))
        for word in words:
            self.index[word].add(position)

    def match(self, label, text, group):
        words, numbers = normalized_concepts(text)
        if len(words) < 5:
            return False
        candidates = Counter(position for word in words for position in self.index.get(word, ()))
        for position, count in candidates.items():
            previous, other_words, other_numbers, other_group = self.entries[position]
            if previous == label:
                continue
            union = len(words | other_words)
            common_numbers = len(numbers & other_numbers)
            if (group == other_group or (count >= 6 and count / union >= 0.83)
                    or (count >= 5 and common_numbers >= 3 and count / union >= 0.62)):
                return True
        return False


def heldout_index(project, cases):
    benchmarks = {case['id']: case for case in historical_cases()}
    benchmarks.update(regression_cases(project / 'benchmark.vi.jsonl'))
    benchmarks.update(cases)
    semantic = SemanticIndex()
    for case in benchmarks.values():
        for message in case['messages']:
            if message['role'] == 'user':
                semantic.add('benchmark', message['content'].split('\nOutput', 1)[0], case.get('source_group'))
    return BenchmarkPrompts(benchmarks), semantic


def prompts_for(row, locator):
    questions = [message['content'] for message in row['messages'][1::2]]
    if locator.get('question'):
        questions.append(locator['question'])
    if locator['source'] == DIAL:
        questions.append(questions[0].split('\n\nMy attempted solution:', 1)[0])
    return list(dict.fromkeys(questions))


def acceptance_check(row, locator, split, lexical, semantic):
    if row['id'] in lexical.ids:
        raise ValueError('benchmark_id')
    questions = prompts_for(row, locator)
    for text in questions:
        if lexical.match(text) is not None or semantic.match(split, text, row['source_group']):
            raise ValueError('detected_split_or_holdout_overlap')
    check = check_record(row, locator)
    for text in questions:
        semantic.add(split, text, row['source_group'])
    return check


def verify_final_dataset(directory, manifest, *, project=None):
    project = project or Path(__file__).resolve().parent
    if manifest.get('dataset') != FINAL_TAG or manifest.get('data_mode') != AUTO_CURATED_PILOT:
        raise ValueError('Dataset Final cần schema AUTO_CURATED_PILOT đã ghim.')
    for name, sha in manifest['sha256'].items():
        if Path(name).name != name or digest_file(directory / name) != sha:
            raise ValueError(f'Checksum payload Final không hợp lệ: {name}')
    data = load_splits(project, directory, PLAN, pilot_manifest=manifest)
    holdout = load_cases(directory / 'evaluation.jsonl')
    if len(holdout) != manifest['evaluation_cases'] or len(data.train) % 16:
        raise ValueError('Holdout hoặc số mẫu theo lịch optimizer Final không hợp lệ.')
    lexical, semantic = heldout_index(project, holdout)
    checks = Counter()
    actual = set()
    for split in SPLITS:
        for record in data.splits[split]:
            row = record.data
            locator = manifest['records'].get(row['id'])
            if not locator or locator.get('split') != split or locator.get('source_group') != row['source_group']:
                raise ValueError(f'Thiếu provenance cùng split ở {record.location}.')
            actual.add(row['id'])
            try:
                check = acceptance_check(row, locator, split, lexical, semantic)
            except (KeyError, ValueError, TypeError, SyntaxError, ZeroDivisionError, OverflowError) as error:
                raise ValueError(f'Mẫu Final {row["id"]} không đạt: {error}') from None
            if locator.get('final_quality_check') != check:
                raise ValueError(f'Bằng chứng Final không khớp cho mẫu {row["id"]}.')
            checks[check] += 1
    if actual != set(manifest['records']):
        raise ValueError('Danh mục provenance Final khác ID thực tế.')
    return data, holdout, {'splits': manifest['splits'], 'holdout_cases': len(holdout), 'checks': dict(sorted(checks.items())),
                           'status': 'AUTO_CURATED_PILOT', 'known_overlap': 0,
                           'limitations': manifest['limitations']}


def build(source, output):
    project = Path(__file__).resolve().parent
    archive_name, archive_sha, manifest_sha = RELEASES['v21']
    if source.name != archive_name or digest_file(source) != archive_sha:
        raise ValueError('Cần đúng gói V2.1 chính thức đã ghim.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        root = Path(folder)
        inherited = extract_pilot_zip(source, root, expected_manifest_sha256=manifest_sha)
        data = load_splits(project, root, PLAN, pilot_manifest=inherited)
        holdout = generate_cases()
        lexical, semantic = heldout_index(project, holdout)
        kept = {split: [] for split in SPLITS}
        excluded = Counter()
        kept_records = {}
        qasc_caps = {'train': 176, 'validation': 23, 'test': 23}
        for split in SPLITS:
            qasc = 0
            for row in sorted((record.data for record in data.splits[split]), key=lambda value: digest_bytes(value['id'].encode())):
                locator = inherited['records'][row['id']]
                if locator['source'] == QASC and qasc >= qasc_caps[split]:
                    excluded['science_mcq_balance_cap'] += 1
                    continue
                try:
                    check = acceptance_check(row, locator, split, lexical, semantic)
                except (KeyError, ValueError, TypeError, SyntaxError, ZeroDivisionError, OverflowError) as error:
                    excluded[str(error)] += 1
                    continue
                kept[split].append(row)
                kept_records[row['id']] = {**locator, 'final_quality_check': check}
                qasc += int(locator['source'] == QASC)
        remainder = len(kept['train']) % 16
        if remainder:
            remove = sorted(kept['train'], key=lambda row: (kept_records[row['id']]['source'] != QASC, row['id']))[:remainder]
            removed = {row['id'] for row in remove}
            kept['train'] = [row for row in kept['train'] if row['id'] not in removed]
            for ident in removed:
                del kept_records[ident]
            excluded['aligned_optimizer_schedule'] = remainder
        if len(kept['train']) < 160 or not kept['validation'] or not kept['test']:
            raise ValueError('Lọc Final còn quá ít mẫu có căn cứ để huấn luyện.')
        payloads = {f'{name}.jsonl': b''.join(json_bytes(row) + b'\n' for row in kept[name]) for name in SPLITS}
        payloads['evaluation.jsonl'] = b''.join(json_bytes(row) + b'\n' for row in holdout.values())
        used_sources = Counter(locator['source'] for locator in kept_records.values())
        for name in inherited['sha256']:
            if name.startswith('LICENSE-'):
                payloads[name] = (root / name).read_bytes()
        payloads['ATTRIBUTION.txt'] = ((root / 'ATTRIBUTION.txt').read_text(encoding='utf-8') +
            '\nFinal is a content-preserving subset of the licensed V2.1 snapshot. Per-record source, revision evidence, '
            'release checksums and split assignments are kept in manifest.json. The project-authored holdout is evaluation-only.\n').encode()
        manifest = {
            'schema_version': 2, 'seed': 42, 'dataset': FINAL_TAG, 'data_mode': AUTO_CURATED_PILOT,
            'source_archive_sha256': archive_sha, 'source_manifest_sha256': manifest_sha,
            'tokenizer_sha256': inherited['tokenizer_sha256'], 'evaluation_cases': len(holdout),
            'splits': {name: len(rows) for name, rows in kept.items()},
            'sources': {name: inherited['sources'][name] for name in sorted(used_sources)},
            'records': kept_records, 'sources_count': dict(used_sources),
            'languages_count': dict(Counter(locator['language'] for locator in kept_records.values())),
            'excluded_counts': dict(sorted(excluded.items())),
            'sha256': {name: digest_bytes(data) for name, data in payloads.items()},
            'limitations': [
                ('AUTO_CURATED_PILOT, not human-approved. Numerical rules, code fixtures and answer indices are checked where present. '
                'Licensed foundational explanation and pedagogical quality of open responses still need domain review.'),
                ('Exact source and grouped split checks, lexical near matches, conservative bilingual family exclusions and numeric/concept '
                'signatures were applied. Arbitrary multilingual paraphrases and unknown pretraining contamination are not ruled out.'),
                ('GSM arithmetic is rechecked on visible equations; provenance points to the officially verified original source gold. '
                'QASC rechecks inherited original answer key, exact facts, option index and explanation in each item.'),
            ],
        }
        payloads['manifest.json'] = json_bytes(manifest) + b'\n'
        checked = root / 'final'
        checked.mkdir()
        for name, blob in payloads.items():
            (checked / name).write_bytes(blob)
        _, _, audit = verify_final_dataset(checked, manifest, project=project)
        with zipfile.ZipFile(output, 'x') as packed:
            for name, blob in sorted(payloads.items()):
                packed.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        return {'manifest_sha256': digest_bytes(payloads['manifest.json']), 'zip_sha256': digest_file(output),
                'sources': dict(used_sources), **audit}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), ensure_ascii=False, sort_keys=True))
