"""Check the fixed evaluation suites against the released Qwen training splits."""

import tempfile
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

from dataset import TOKEN, near_match, normalize
from train_sft import (
    AUTO_CURATED_PILOT,
    KAGGLE_V2_MANIFEST_SHA256,
    KAGGLE_V2_ZIP,
    KAGGLE_V21_MANIFEST_SHA256,
    KAGGLE_V21_ZIP,
    digest_bytes,
    digest_file,
    extract_pilot_zip,
    json_bytes,
    load_splits,
    pilot_input_manifest,
    required_file,
)

RELEASES = {
    'v1': ('qwen_tutor_auto_curated_pilot_v1.zip',
           'cb29c67889a5cc94d110045213de7606ede24ad6f12dc3c4b44e4d299b4583f8',
           '88f732dbf40720fdbc5a58f6904949f38b44f0a7c492c5e2f5543a805dfd2f6c'),
    'v2': (KAGGLE_V2_ZIP, 'd27de7c6ac71f0dd2f18937494a40341e28e94999497e0a0133db56e8a365028',
           KAGGLE_V2_MANIFEST_SHA256),
    'v21': (KAGGLE_V21_ZIP, '69f0029d054df106b54a79aa02358a3a8695e6b96d69997a161af464d49b0d49',
            KAGGLE_V21_MANIFEST_SHA256),
}
MATCH_POLICY = 'case-id / normalized user text / verbatim embedded prompt >=8 tokens / existing bigram near_match'
SCANNED_SPLITS = ('train', 'validation')

# Filled from a CPU comparison against the exact historical archives in RELEASES.
# Read-only frozen results avoid requiring two extra Dataset attachments to run the evaluation.
SUITE_SHA256 = 'd700c2ec0297e386bfa7de90bf90bd90bb2413dad288cca205d448bd862cff4d'
HISTORICAL_CHECKS = {
    'v1': {
        'archive_sha256': 'cb29c67889a5cc94d110045213de7606ede24ad6f12dc3c4b44e4d299b4583f8',
        'manifest_sha256': '88f732dbf40720fdbc5a58f6904949f38b44f0a7c492c5e2f5543a805dfd2f6c',
        'dataset_fingerprint': '553b6db1a4b0dc695c4040d81fd569413955376980d666e763a2fc89abcb480d',
        'train_sha256': 'c5e2b3bdd513d5ac5fa13c30e7f2c247ec211f2bb7c78c4941d9966d41af8ca2',
        'validation_sha256': 'd71109cfaf3a57bb179e463c8365be87cc96ce51d4274de5a6d614491c0618a0',
        'rows_examined': {'train': 162, 'validation': 20},
        'prompts_examined': 187,
        'matches': [],
        'verified_input': 'official_archive',
    },
    'v2': {
        'archive_sha256': 'd27de7c6ac71f0dd2f18937494a40341e28e94999497e0a0133db56e8a365028',
        'manifest_sha256': 'deeebee423792315d8c68b25738158bf34f21eec4cb37be8a43a69b0feb38478',
        'dataset_fingerprint': '16b7e20900466c3e74cffcf98273ad7492d13497334221e1f90a24c2473db436',
        'train_sha256': 'b17b05b295f60656b7e0423d746dbc932eb8cc87bd3d88c9a2b6703e5dcc92b8',
        'validation_sha256': 'c068a4f7d8d7df775bfda50591bba0a260fa34e2caadbb03ead57baeba243658',
        'rows_examined': {'train': 675, 'validation': 85},
        'prompts_examined': 1087,
        'matches': [],
        'verified_input': 'official_archive',
    },
}


class BenchmarkPrompts:
    def __init__(self, cases):
        self.ids = set(cases)
        self.exact = {}
        self.entries = []
        self.index = defaultdict(list)
        for case_id, case in cases.items():
            for message in case['messages']:
                if message['role'] != 'user':
                    continue
                tokens = tuple(TOKEN.findall(normalize(message['content'])))
                if not tokens:
                    raise ValueError(f'Benchmark có câu hỏi rỗng: {case_id}.')
                self.exact.setdefault(tokens, case_id)
                pairs = set(pairwise(tokens))
                for pair in pairs:
                    self.index[pair].append(len(self.entries))
                self.entries.append((case_id, tokens, len(pairs)))

    def match(self, text):
        tokens = tuple(TOKEN.findall(normalize(text)))
        if tokens in self.exact:
            return self.exact[tokens], 'exact_prompt'
        pairs = set(pairwise(tokens))
        counts = Counter(index for pair in pairs for index in self.index[pair])
        flat = ' ' + ' '.join(tokens) + ' '
        for index in sorted(counts):
            case_id, previous, previous_size = self.entries[index]
            if len(previous) >= 8 and ' ' + ' '.join(previous) + ' ' in flat:
                return case_id, 'embedded_prompt'
            if near_match(tokens, previous, counts[index], len(pairs), previous_size):
                return case_id, 'near_prompt'
        return None


def inspect_training_splits(prepared, manifest, benchmark):
    examined = {name: len(prepared.splits[name]) for name in SCANNED_SPLITS}
    locators = manifest.get('records', {})
    matches = []
    prompt_count = 0
    for split in SCANNED_SPLITS:
        for record in prepared.splits[split]:
            row = record.data
            record_id = row['id']
            prompts = [turn['content'] for turn in row['messages'] if turn['role'] == 'user']
            question = locators.get(record_id, {}).get('question')
            if isinstance(question, str) and question not in prompts:
                prompts.append(question)
            prompt_count += len(prompts)
            match = (record_id, 'same_id') if record_id in benchmark.ids else None
            if match is None:
                for prompt in prompts:
                    match = benchmark.match(prompt)
                    if match is not None:
                        break
            if match is not None:
                matches.append({'split': split, 'record_id': record_id, 'case_id': match[0], 'reason': match[1]})
    return {'rows_examined': examined, 'prompts_examined': prompt_count, 'matches': matches}


def scan_release(version, dataset_root, scratch, benchmark):
    filename, archive_sha, manifest_sha = RELEASES[version]
    archive = dataset_root / filename
    verify_archive = version != 'v21' or archive.exists() or archive.is_symlink()
    if verify_archive and digest_file(required_file(dataset_root, filename)) != archive_sha:
        raise ValueError(f'SHA-256 ZIP của {version} không khớp bản đã phát hành.')
    with tempfile.TemporaryDirectory(prefix='eval-leakage-', dir=scratch) as temporary:
        staged = Path(temporary)
        if version == 'v21':
            args = SimpleNamespace(runtime='kaggle', dataset_zip=filename)
            manifest = pilot_input_manifest(args, dataset_root, scratch, staged)
        else:
            manifest = extract_pilot_zip(archive, staged, expected_manifest_sha256=manifest_sha)
        prepared = load_splits(None, staged, {'scope': 'full', 'data_mode': AUTO_CURATED_PILOT}, pilot_manifest=manifest)
        return {
            'archive_sha256': archive_sha,
            'manifest_sha256': manifest_sha,
            'verified_input': 'official_archive' if verify_archive else 'members_from_pinned_manifest',
            'dataset_fingerprint': digest_bytes(json_bytes(prepared.manifest)),
            'train_sha256': manifest['sha256']['train.jsonl'],
            'validation_sha256': manifest['sha256']['validation.jsonl'],
            **inspect_training_splits(prepared, manifest, benchmark),
        }


def audit_benchmark_leakage(dataset_root, independent_cases, regression_cases, *, scratch=None):
    """Fail before generation on detected overlap or unverified historical evidence."""
    cases = {**independent_cases, **regression_cases}
    if len(cases) != len(independent_cases) + len(regression_cases):
        raise ValueError('Hai bộ benchmark có ID chồng lặp.')
    suite_sha = digest_bytes(json_bytes({'independent': independent_cases, 'regression': regression_cases}))
    if suite_sha != SUITE_SHA256:
        raise ValueError('SHA-256 nội dung benchmark không khớp 128 ca độc lập và 8 ca hồi quy đã ghim.')
    benchmark = BenchmarkPrompts(cases)
    releases = {}
    for version, (filename, archive_sha, manifest_sha) in RELEASES.items():
        archive = dataset_root / filename
        if version == 'v21' or archive.exists() or archive.is_symlink():
            result = scan_release(version, dataset_root, scratch, benchmark)
            evidence = 'verified_and_scanned_in_session'
        else:
            result = HISTORICAL_CHECKS.get(version)
            if result is None or result['archive_sha256'] != archive_sha or result['manifest_sha256'] != manifest_sha:
                raise ValueError(f'Chưa có kiểm tra tương thích cho {version}. Cần gói chính thức {filename}.')
            evidence = 'verified_cpu_scan_of_frozen_archive'
        if result['matches']:
            details = ', '.join(f"{found['record_id']} → {found['case_id']} ({found['reason']})"
                                for found in result['matches'][:4])
            raise ValueError(f'Phát hiện prompt benchmark trùng hoặc gần trùng trong {version}: {details}.')
        releases[version] = {**result, 'evidence': evidence}
    return {
        'suite_sha256': suite_sha,
        'cases': {'independent': len(independent_cases), 'regression': len(regression_cases)},
        'method': MATCH_POLICY,
        'releases': releases,
        'limitation': 'Lexical check of the published SFT train/validation splits. Semantic paraphrases, translations and base-model pretraining overlap remain unverified.',
    }
