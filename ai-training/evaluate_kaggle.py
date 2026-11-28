"""Run the pinned TASK 08 evaluation with read-only adapters and durable results."""

import argparse
import gc
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from benchmark import load_cases
from evaluate import V21_VARIANTS, evaluation_config, load_v2_cases
from kaggle_storage import (
    BUNDLE,
    DATASET_PATTERN,
    INDEX,
    RUN_PATTERN,
    KaggleRunStore,
    unpack_bundle,
)
from train_sft import (
    KAGGLE_ROOT,
    KAGGLE_V2_MANIFEST_SHA256,
    KAGGLE_V21_MANIFEST_SHA256,
    KAGGLE_V21_ZIP,
    MODEL_ID,
    MODEL_REVISION,
    V1_RUN_ID,
    V2_WORKFLOW_VERSION,
    V21_WORKFLOW_VERSION,
    WORKFLOW_VERSION,
    digest_bytes,
    digest_file,
    evaluation_pass,
    json_file,
    kaggle_attachment,
    load_adapter,
    load_tokenizer,
    pilot_input_manifest,
    quantized_base,
    required_file,
    run_environment,
    runtime,
    scoped_directory,
)

SOURCES = {
    'v1': (V1_RUN_ID, 42, WORKFLOW_VERSION, None, None),
    'v2': ('kaggle-v2-20261126T121107Z-f899d2d0', 170, V2_WORKFLOW_VERSION, KAGGLE_V2_MANIFEST_SHA256,
           11),
    'v21': ('kaggle-v21-20261126T142511Z-c83066cd', 400, V21_WORKFLOW_VERSION, KAGGLE_V21_MANIFEST_SHA256,
            10),
}
BENCHMARKS = {
    'independent': ('evaluation.jsonl', 128, '7176c367ac52490956d0e7777365e75d85b3c9745022583ac5e2a5583c13df40'),
    'regression-07a': ('benchmark.vi.jsonl', 8, '9756a0d197aeecee1d65d17034a12e22c632bd3d21e50665f7e05678a843c74b'),
}
V21_BASELINE_LOSS = 0.469063
MAX_NEW_TOKENS = 384
SYNC_INTERVAL = 16
STATE = 'state.json'
REPORT = 'report.json'
JSON_LIMIT = 32 * 1024 * 1024
PRE_ROUTING_RUNNER_SHA256 = '8dad4fb5bda3a8480e88751e7f9dad41b74cff9541f2246616bc708e5a557788'


class ResultWriteError(RuntimeError):
    """A progress version was not confirmed by Kaggle."""


def attached_folders(input_root):
    for folder, dirs, _ in os.walk(input_root, followlinks=False):
        path = Path(folder)
        if len(path.relative_to(input_root).parts) >= 6:
            dirs.clear()
        if path != input_root:
            yield path


def locate_dataset(args):
    if args.input_root:
        return kaggle_attachment(Path(args.input_root))
    candidates = []
    for path in attached_folders(KAGGLE_ROOT / 'input'):
        archive = path / KAGGLE_V21_ZIP
        manifest = path / 'manifest.json'
        has_zip = archive.is_file() and not archive.is_symlink()
        if has_zip or (manifest.is_file() and not manifest.is_symlink() and manifest.stat().st_size <= 4 * 1024**2
                       and digest_file(manifest) == KAGGLE_V21_MANIFEST_SHA256):
            candidates.append(path)
    if len(candidates) != 1:
        raise ValueError(f'Gắn đúng một bộ {KAGGLE_V21_ZIP} qua Add Input hoặc điền INPUT_DATASET_DIR.')
    return kaggle_attachment(candidates[0])


def locate_v1(args):
    if args.v1_adapter_root:
        path = kaggle_attachment(Path(args.v1_adapter_root))
        return kaggle_attachment(path / 'adapter') if (path / 'adapter').is_dir() else path
    sources = []
    for path in attached_folders(KAGGLE_ROOT / 'input'):
        manifest = path / 'training-manifest.json'
        if not manifest.is_file() or manifest.is_symlink() or manifest.stat().st_size > 128 * 1024:
            continue
        try:
            value = json.loads(manifest.read_bytes())
            run_id = value['identity']['training']['run_id']
        except (KeyError, OSError, TypeError, ValueError):
            continue
        if run_id == V1_RUN_ID:
            sources.append(path)
    if len(sources) != 1:
        raise ValueError(f'Gắn adapter V1 của {V1_RUN_ID}/adapter, gồm training-manifest.json và các tệp adapter, '
                         'hoặc điền V1_ADAPTER_DIR nếu có nhiều bản.')
    return kaggle_attachment(sources[0])


def load_suites(project, dataset_root, scratch, work):
    target = scoped_directory(work / 'benchmark', work)
    args = SimpleNamespace(runtime='kaggle', dataset_zip=KAGGLE_V21_ZIP)
    package = pilot_input_manifest(args, dataset_root, scratch, target, evaluation=True)
    suites = {}
    for name, (filename, count, expected) in BENCHMARKS.items():
        path = required_file(target if name == 'independent' else project, filename, 2 * 1024**2)
        if digest_file(path) != expected:
            raise ValueError(f'SHA-256 benchmark {name} không khớp bản đã ghim.')
        suites[name] = load_v2_cases(path) if name == 'independent' else load_cases(path)
        if len(suites[name]) != count:
            raise ValueError(f'Benchmark {name} cần đúng {count} ca.')
    return package, suites


def retrieve_adapter(variant, v1_source, target, scratch, *, reference):
    run_id, _, _, _, version = SOURCES[variant]
    if version is None:
        return load_adapter(v1_source, target)
    store = KaggleRunStore.from_secret(reference, scratch)
    if store.remote.head() < version:
        raise ValueError(f'Chưa thấy version {version}.')
    files = store.remote.files(version)
    if INDEX not in files:
        raise ValueError('Thiếu run-state.json.')
    with tempfile.TemporaryDirectory(prefix=f'source-{variant}-', dir=scratch) as temporary:
        folder = Path(temporary)
        index = store.read_remote_index(version, run_id, files, folder)
        if index['state'] != 'complete' or 'adapter/training-manifest.json' not in index['files']:
            raise ValueError('Snapshot chưa có adapter cuối đã xuất.')
        bundle = store.remote.download(version, BUNDLE, folder, index['bundle']['size'])
        unpacked = scoped_directory(folder / 'unpacked', folder)
        unpack_bundle(bundle, unpacked, index)
        return load_adapter(unpacked / 'adapter', target)


def verify_adapter(variant, manifest, *, chat_sha=None, training_fingerprint=None):
    run_id, step, workflow, package, _ = SOURCES[variant]
    identity = manifest['identity']
    training = identity['training']
    if (manifest['global_step'] != step or identity['model_id'] != MODEL_ID or identity['model_revision'] != MODEL_REVISION
            or training['run_id'] != run_id or training['workflow_version'] != workflow or training['scope'] != 'full'
            or (package is not None and training.get('pilot_manifest_sha256') != package)
            or (training_fingerprint is not None and identity.get('dataset_fingerprint') != training_fingerprint)
            or (chat_sha is not None and identity['environment']['chat_template_sha256'] != chat_sha)):
        raise ValueError(f'Adapter {variant} cần đúng lượt {run_id}, step {step}, dataset và revision đã ghim.')
    if variant == 'v21':
        selection = manifest.get('selection', {})
        loss = selection.get('value')
        if selection.get('metric') != 'eval_loss' or type(loss) not in (int, float) or f'{loss:.6f}' != f'{V21_BASELINE_LOSS:.6f}':
            raise ValueError('Adapter V2.1 cần đúng step 400 với validation loss gốc 0.469063.')


def prepare_adapters(v1_source, work, scratch, audit, source_datasets):
    adapters, manifests = {}, {}
    for variant, (run_id, step, _, _, version) in SOURCES.items():
        reference = source_datasets.get(variant)
        target = scoped_directory(work / f'adapter-{variant}', work)
        try:
            manifest = retrieve_adapter(variant, v1_source, target, scratch, reference=reference)
            fingerprints = audit['releases'].get(variant, {})
            verify_adapter(variant, manifest, training_fingerprint=fingerprints.get('dataset_fingerprint'))
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            location = f'{reference} version {version}' if reference else 'V1_ADAPTER_DIR trên /kaggle/input'
            message = str(error) if isinstance(error, (RuntimeError, ValueError)) else type(error).__name__
            raise ValueError(f'Không xác minh được {variant}, {run_id} step {step} tại {location}. {message}') from None
        adapters[variant], manifests[variant] = target, manifest
    return adapters, manifests


def verify_tokenizer(tokenizer, options, package, manifests):
    from huggingface_hub import hf_hub_download

    raw_path = Path(hf_hub_download(MODEL_ID, 'tokenizer.json', revision=MODEL_REVISION,
                                    cache_dir=options['cache_dir'], token=False))
    token_sha = digest_file(raw_path)
    if token_sha != package['tokenizer_sha256']:
        raise ValueError('SHA-256 tokenizer không khớp ZIP V2.1 đã ghim.')
    chat_sha = digest_bytes(tokenizer.chat_template.encode())
    for name, manifest in manifests.items():
        verify_adapter(name, manifest, chat_sha=chat_sha)
    return {'sha256': token_sha, 'chat_template_sha256': chat_sha}


def prepare_results(reference, run, scratch):
    store = KaggleRunStore.from_secret(reference, scratch)
    version = store.remote.head()
    if version == 1:
        store.prepare(run, mode='NEW_RUN', require_fresh=True)
    else:
        files = store.remote.files(version)
        if INDEX not in files:
            raise ValueError('Kho kết quả cần version 1 chỉ có qwen-kaggle-store.txt hoặc index của đúng RUN_ID đánh giá.')
        with tempfile.TemporaryDirectory(prefix='evaluation-index-', dir=scratch) as temporary:
            index = store.read_remote_index(version, run.name, files, Path(temporary))
        store.prepare(run, mode='RESUME' if index['state'] == 'complete' else 'NEW_RUN')
    return store


def result_state(output, description):
    path = output / STATE
    if not (path.exists() or path.is_symlink()):
        if any(output.iterdir()):
            raise ValueError('Thư mục đánh giá có tệp nhưng chưa có trạng thái đã xác minh.')
        state = {'status': 'in_progress', 'session': description, 'errors': []}
        json_file(path, state)
        return state
    state = json.loads(required_file(output, STATE, JSON_LIMIT).read_bytes())
    # The former runner kept the same verified routes in source instead of notebook settings.
    former_session = {**description, 'code_sha256': {
        **description.get('code_sha256', {}), 'evaluate_kaggle.py': PRE_ROUTING_RUNNER_SHA256,
    }}
    if state.get('session') not in (description, former_session) or state.get('status') not in {'in_progress', 'completed'}:
        raise ValueError('Cấu hình thay đổi hoặc trạng thái kết quả không hợp lệ. Dùng kho kết quả mới cho lượt mới.')
    if state['status'] == 'completed' and digest_file(required_file(output, REPORT, JSON_LIMIT)) != state.get('report_sha256'):
        raise ValueError('SHA-256 của báo cáo tổng hợp không khớp.')
    return state


def evaluate_models(torch, tokenizer, options, adapters, suites, output, state, store, run):
    from peft import PeftModel

    rows = {suite: {} for suite in suites}
    generation = {'device': 'cuda:0', 'max_new_tokens': MAX_NEW_TOKENS}
    dirty = 0

    def sync(*, force=False):
        nonlocal dirty
        if not force:
            dirty += 1
        if dirty and (force or dirty >= SYNC_INTERVAL):
            try:
                store.publish(run)
            except (OSError, RuntimeError, ValueError) as error:
                raise ResultWriteError(f'Chưa xác nhận version kết quả. {error}') from None
            dirty = 0

    base = None
    for variant in V21_VARIANTS:
        tasks = []
        for suite, cases in suites.items():
            filename = f'{suite}-{variant}.jsonl'
            rows[suite][variant], remaining = evaluation_pass(output, cases, variant, filename, generation)
            if remaining:
                tasks.append((suite, cases, filename))
        if not tasks:
            continue
        stage = 'model_load'
        model = None
        try:
            if base is None:
                base = quantized_base(torch, options)
                if getattr(base.config, '_commit_hash', None) != MODEL_REVISION:
                    raise ValueError('Base không báo cáo đúng model revision.')
            model = base if variant == 'base' else PeftModel.from_pretrained(
                base, adapters[variant], is_trainable=False, local_files_only=True, token=False,
            )
            for suite, cases, filename in tasks:
                stage = f'generation/{suite}'
                print(f'Đang đánh giá {variant} / {suite}', flush=True)
                rows[suite][variant], _ = evaluation_pass(
                    output, cases, variant, filename, generation, model=model, tokenizer=tokenizer, on_record=sync,
                )
                sync(force=True)
        except ResultWriteError:
            raise
        except (KeyboardInterrupt, OSError, RuntimeError, TypeError, ValueError) as error:
            kind = type(error).__name__
            state['errors'].append({'variant': variant, 'stage': stage, 'type': kind})
            json_file(output / STATE, state)
            # Write completed rows and the sanitized failure. If Kaggle is unreachable,
            # the last confirmed version remains the resume point.
            store.publish(run)
            raise RuntimeError(f'Dừng tại {variant} / {stage} ({kind}). Chạy lại cùng RUN_ID để tiếp tục.') from None
        finally:
            if model is not None and model is not base:
                base = model.unload()
                del model
                gc.collect()
                torch.cuda.empty_cache()
    return rows


def main(argv=None):
    from evaluation_leakage import audit_benchmark_leakage
    from evaluation_report import build_report

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--v2-checkpoint-dataset', required=True)
    parser.add_argument('--v21-checkpoint-dataset', required=True)
    parser.add_argument('--result-dataset', required=True)
    parser.add_argument('--run-id', default='kaggle-v21-eval-task08')
    parser.add_argument('--input-root', default='')
    parser.add_argument('--v1-adapter-root', default='')
    args = parser.parse_args(argv)
    try:
        if not RUN_PATTERN.fullmatch(args.run_id) or not args.run_id.startswith('kaggle-v21-eval-'):
            raise ValueError('Cần RUN_ID tiền tố kaggle-v21-eval-.')
        source_datasets = {'v2': args.v2_checkpoint_dataset, 'v21': args.v21_checkpoint_dataset}
        routes = (*source_datasets.values(), args.result_dataset)
        if any(not DATASET_PATTERN.fullmatch(reference) for reference in routes):
            raise ValueError('Cần owner/slug hợp lệ cho kho V2, V2.1 và kết quả.')
        if len({reference.casefold() for reference in routes}) != len(routes):
            raise ValueError('Kho V2, V2.1 và kho kết quả phải là ba Private Dataset riêng.')
        os.environ['CUDA_VISIBLE_DEVICES'] = '0'
        project = Path(__file__).resolve().parent
        working = KAGGLE_ROOT / 'working'
        if not working.is_dir() or not (KAGGLE_ROOT / 'input').is_dir():
            raise ValueError('Chạy TASK 08 trên Kaggle.')
        scratch = scoped_directory(KAGGLE_ROOT / 'temp' / 'qwen-eval-task08', KAGGLE_ROOT)
        base_output = scoped_directory(working / 'qwen-evaluation', working)
        run = base_output / args.run_id
        if run.is_symlink():
            raise ValueError('Thư mục RUN_ID chứa liên kết tượng trưng.')
        dataset_root, v1_source = locate_dataset(args), locate_v1(args)
        with tempfile.TemporaryDirectory(prefix='verify-task08-', dir=scratch) as temporary:
            work = Path(temporary)
            package, suites = load_suites(project, dataset_root, scratch, work)
            audit = audit_benchmark_leakage(dataset_root, suites['independent'], suites['regression-07a'], scratch=scratch)
            adapters, manifests = prepare_adapters(v1_source, work, scratch, audit, source_datasets)
            tokenizer, options = load_tokenizer(scoped_directory(scratch / 'hf-cache', scratch))
            token_data = verify_tokenizer(tokenizer, options, package, manifests)
            store = prepare_results(args.result_dataset, run, scratch)
            output = scoped_directory(run / 'evaluation' / 'task08', base_output)
            torch, stats = runtime(scratch, training=False, provider='kaggle')
            description = {
                'model_id': MODEL_ID, 'model_revision': MODEL_REVISION, 'tokenizer': token_data,
                'generation_config': evaluation_config(MAX_NEW_TOKENS),
                'benchmark_sha256': {name: item[2] for name, item in BENCHMARKS.items()},
                'adapter_manifests': manifests,
                'source_checkpoints': {name: {'run_id': info[0], 'step': info[1], 'dataset': source_datasets.get(name),
                                              'version': info[4]}
                                       for name, info in SOURCES.items()},
                'run_id': args.run_id, 'leakage_audit': audit,
                'environment': run_environment(project, tokenizer, stats),
                'code_sha256': {name: digest_file(project / name) for name in (
                    'evaluate.py', 'evaluate_kaggle.py', 'evaluation_report.py', 'evaluation_leakage.py', 'benchmark_v2.py',
                )},
            }
            state = result_state(output, description)
            if state['status'] == 'completed':
                print(f'Báo cáo đã hoàn tất và xác minh SHA-256: {output / REPORT}', flush=True)
                return 0
            # A write and confirmed version before model load also tests a resumed session's permissions.
            store.publish(run)
            rows = evaluate_models(torch, tokenizer, options, adapters, suites, output, state, store, run)
            report = build_report(suites['independent'], suites['regression-07a'], rows['independent'],
                                  rows['regression-07a'], {**description, 'errors': state['errors']})
            json_file(output / REPORT, report)
            state.update(status='completed', report_sha256=digest_file(output / REPORT))
            json_file(output / STATE, state)
            store.publish(run)
            print(f'Báo cáo đã hoàn tất: {output / REPORT}', flush=True)
            return 0
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        print(f'Dừng TASK 08: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
