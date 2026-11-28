"""Quality gates and the single Final Qwen training/acceptance run on Kaggle."""

import argparse
import gc
import json
import math
import os
import sys
import tempfile
import zipfile
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from benchmark import load_cases
from benchmark_v2 import generate_cases
from checkpoint import (
    CheckpointError,
    publish_checkpoint,
    restore_checkpoint,
    verify_checkpoint,
)
from kaggle_storage import DATASET_PATTERN, KaggleRunStore
from train_sft import (
    AUTO_CURATED_PILOT,
    GIB,
    IGNORE_INDEX,
    KAGGLE_ROOT,
    MODEL_ID,
    MODEL_REVISION,
    UPLOAD_LIMIT,
    checked_checkpoint_step,
    collator,
    construct_trainer,
    digest_bytes,
    digest_file,
    early_stopping_step,
    extract_pilot_zip,
    json_bytes,
    json_file,
    kaggle_attachment,
    load_tokenizer,
    preflight_tokens,
    promote_best_candidate,
    publish_best_candidate,
    read_plan,
    required_file,
    run_environment,
    runtime,
    scoped_directory,
    terminal_checkpoint,
    training_model,
    validate_pilot_manifest,
    validation_history,
)

RUN_ID = 'kaggle-v21-final-acceptance'
CHECKPOINT_DATASET = 'tndngnguyn205/ai-study-assistant-final-checkpoint'
WORKFLOW = 5
ZIP_NAME = 'qwen_tutor_final.zip'
FINAL_MANIFEST_SHA256 = 'deb16616cf042732342e94b15b19ed5879560ec23bdbff25e0b974e0c5f66672'
FINAL_TAG = 'qwen-tutor-final'
START = 'final-started.json'
TRAINING_REPORT = 'final-training.json'


def final_plan(config, train_count):
    args = SimpleNamespace(dataset_zip=ZIP_NAME, max_length=1024, epochs=2, data_mode=AUTO_CURATED_PILOT,
                           sample=False, full=True, run_id=RUN_ID)
    plan = read_plan(config, args)
    batches = plan['micro_batch_size'] * plan['gradient_accumulation_steps']
    updates = math.ceil(train_count / batches)
    if updates < 2:
        raise ValueError('Tập train Final quá nhỏ để đánh giá theo bước.')
    interval = updates // 2 if updates % 2 == 0 else updates
    return {**plan, 'workflow_version': WORKFLOW, 'base_initialization': 'clean',
            'pilot_manifest_sha256': FINAL_MANIFEST_SHA256,
            'lora_rank': 8, 'lora_alpha': 16, 'learning_rate': 2e-5,
            'scheduler': 'cosine', 'warmup_ratio': 0.03, 'max_steps': updates * 2,
            'evaluation': 'epoch-validation-best', 'eval_steps': interval, 'save_steps': interval,
            'early_stopping_patience': 2, 'early_stopping_threshold': 0.001}


def locate_input(override):
    if override:
        return kaggle_attachment(Path(override))
    candidates = set()
    root = KAGGLE_ROOT / 'input'
    for name, directories, files in os.walk(root, followlinks=False):
        folder = Path(name)
        if len(folder.relative_to(root).parts) >= 6:
            directories.clear()
        manifest = folder / 'manifest.json'
        if ZIP_NAME in files or (
            'manifest.json' in files and not manifest.is_symlink() and manifest.stat().st_size <= 4 * 1024**2
            and digest_file(manifest) == FINAL_MANIFEST_SHA256
        ):
            candidates.add(folder)
    if len(candidates) != 1:
        raise ValueError(f'Gắn đúng một Private Dataset chứa {ZIP_NAME} hoặc điền INPUT_DATASET_DIR.')
    return kaggle_attachment(candidates.pop())


def unpack_final(source, scratch, target):
    if not FINAL_MANIFEST_SHA256:
        raise ValueError('Chưa ghim SHA-256 của gói Final đã phát hành.')
    if (source / ZIP_NAME).exists() or (source / ZIP_NAME).is_symlink():
        package = extract_pilot_zip(source / ZIP_NAME, target, include_evaluation=True,
                                    expected_manifest_sha256=FINAL_MANIFEST_SHA256)
    else:
        raw = required_file(source, 'manifest.json', 4 * 1024**2).read_bytes()
        if digest_bytes(raw) != FINAL_MANIFEST_SHA256:
            raise ValueError('Manifest của kho Final đã giải nén không khớp bản phát hành.')
        names = set(json.loads(raw)['sha256']) | {'manifest.json'}
        validate_pilot_manifest(raw, names)
        files = [required_file(source, name) for name in sorted(names)]
        if sum(path.stat().st_size for path in files) > UPLOAD_LIMIT:
            raise ValueError('Gói Final đã giải nén vượt giới hạn dung lượng.')
        with tempfile.TemporaryDirectory(prefix='final-repack-', dir=scratch) as temporary:
            archive = Path(temporary) / ZIP_NAME
            with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as output:
                for item in files:
                    output.write(item, item.name)
            package = extract_pilot_zip(archive, target, include_evaluation=True,
                                        expected_manifest_sha256=FINAL_MANIFEST_SHA256)
    if package.get('dataset') != FINAL_TAG or package.get('schema_version') != 2:
        raise ValueError('Manifest Final sai nhãn hoặc phiên bản schema.')
    return package


def detached_cpu_gradient_probe(torch, tokenizer, encoded):
    """Exercise the same collator and causal shift on the CPU, without model weights."""
    example = min(encoded, key=lambda row: len(row['input_ids']))
    longer = max(encoded, key=lambda row: len(row['input_ids']))
    batch = collator(torch, tokenizer.pad_token_id)([example, longer])
    labels = batch['labels']
    padding = batch['attention_mask'] == 0
    if (not bool(padding.any()) or bool((labels[padding] != IGNORE_INDEX).any())
            or bool((batch['input_ids'][padding] != tokenizer.pad_token_id).any())
            or not bool((labels == tokenizer.eos_token_id).any())):
        raise ValueError('Attention mask, padding hoặc EOS Final không khớp.')
    shifted = labels[:, 1:]
    supervised = shifted != IGNORE_INDEX
    if not bool(supervised.any()) or not bool((~supervised).any()):
        raise ValueError('Thiếu token được học hoặc token phải được che trong probe CPU.')
    targets = torch.where(supervised, 1, IGNORE_INDEX)
    logits = torch.zeros((*shifted.shape, 2), dtype=torch.float32, device='cpu', requires_grad=True)
    torch.nn.functional.cross_entropy(logits.flatten(0, 1), targets.flatten(), ignore_index=IGNORE_INDEX).backward()
    if not torch.equal(logits.grad.abs().sum(dim=-1) > 0, supervised):
        raise ValueError('Gradient không đi đúng vào các vị trí nhãn assistant sau causal shift.')
    return {'device': 'cpu', 'gradient_mask_verified': True, 'eos_verified': True}


def verify_model_inputs(tokenizer, config, generation, task08):
    eos = generation.get('eos_token_id')
    eos_ids = eos if isinstance(eos, list) else [eos]
    pad = generation.get('pad_token_id')
    if pad is None:
        pad = tokenizer.pad_token_id
    chat_sha = digest_bytes(tokenizer.chat_template.encode())
    if (config.get('model_type') != 'qwen3' or config.get('max_position_embeddings', 0) < 2048
            or tokenizer.eos_token_id not in eos_ids or tokenizer.pad_token_id != pad
            or tokenizer.eos_token_id == pad or task08['chat_template_sha256'] != chat_sha
            or task08['special_tokens'] != {'eos_token_id': eos, 'pad_token_id': pad}):
        raise ValueError('Model, chat template, EOS hoặc padding Final khác revision Qwen và cấu hình đã kiểm chứng TASK 08.')
    return {'chat_template_sha256': chat_sha, 'eos_token_id': eos, 'pad_token_id': pad}


def guard_launch(mode, run):
    marker = run / 'reports' / START
    if mode == 'NEW_RUN' and marker.exists():
        raise ValueError('Lượt Final đã bắt đầu. Chỉ dùng RESUME của đúng RUN_ID.')
    if mode == 'RESUME' and not marker.is_file():
        raise ValueError('Kho chưa có dấu xác nhận lượt Final. Kiểm tra đúng Private Dataset.')
    if mode == 'RESUME' and not (run / 'adapter').is_dir() and not (run / 'checkpoints').is_dir():
        raise ValueError('Lượt Final đã bắt đầu nhưng chưa có checkpoint đầy đủ. Không thể khôi phục an toàn từ step 0.')
    return marker


def prepare_final_destination(reference, mode, run, scratch):
    store = KaggleRunStore.from_secret(reference, scratch)
    previous_version = store.remote.head()
    store.prepare(run, mode=mode)
    guard_launch(mode, run)
    if mode == 'RESUME' and not (run / 'reports' / 'selection.json').is_file():
        store.publish(run)
    elif mode == 'NEW_RUN' and previous_version > 1:
        # A retry before training still needs a current, confirmed write permission.
        with tempfile.TemporaryDirectory(prefix='final-write-check-', dir=scratch) as temporary:
            store.commit(Path(temporary), {'version': 1, 'run_id': run.name, 'state': 'initialized'})
    return store


def fit_final(mode, run, scratch, tokenizer, options, encoded, identity, torch, store):
    from transformers import TrainerCallback, set_seed

    plan = identity['training']
    marker = guard_launch(mode, run)
    if mode == 'RESUME' and json.loads(required_file(marker.parent, marker.name).read_bytes()) != identity:
        raise ValueError('Kế hoạch, dữ liệu hoặc môi trường Final đã đổi so với dấu xác nhận lượt.')
    if (run / 'adapter').is_dir():
        return
    with tempfile.TemporaryDirectory(prefix='one-shot-', dir=scratch) as directory:
        work = Path(directory)
        checkpoints = scoped_directory(run / 'checkpoints', run)
        resume_path = resume_state = None
        if mode == 'RESUME':
            resume_path = restore_checkpoint(checkpoints, work / 'restore', identity, min_free_bytes=GIB)
            resume_state = checked_checkpoint_step(checkpoints, resume_path / 'trainer_state.json')
        terminal = resume_state is not None and terminal_checkpoint(resume_state, plan)
        saved = []

        def publish(directory, loss):
            if loss is not None:
                publish_best_candidate(directory, run, work, identity, loss)
            verified = verify_checkpoint(publish_checkpoint(directory, checkpoints, identity, keep=2, min_free_bytes=GIB), identity)
            saved.append(verified['step'])
            store.publish(run)

        if terminal:
            state = resume_state
            proof = {'restored_global_step': state['global_step'], 'finalized_without_optimizer_update': True}
            train_loss = None
        else:
            set_seed(plan['seed'])
            model = training_model(torch, options, plan)
            trainer, proof = construct_trainer(torch, model, tokenizer, plan, work / 'trainer', *encoded, resume_state, publish)

            class FirstCheckpoint(TrainerCallback):
                def on_step_end(self, args, state, control, **kwargs):
                    if state.global_step == 1:
                        if trainer.accelerator.optimizer_step_was_skipped:
                            raise RuntimeError('Bước optimizer đầu bị bỏ qua. Dừng lượt Final, không lưu checkpoint không thể resume.')
                        control.should_save = True
                    return control

            trainer.add_callback(FirstCheckpoint())
            if mode == 'NEW_RUN':
                json_file(marker, identity)
                # Durable launch record precedes the first optimizer update.
                store.publish(run)
            result = trainer.train(resume_from_checkpoint=str(resume_path) if resume_path else None)
            state = asdict(trainer.state)
            train_loss = float(result.training_loss)
            if not math.isfinite(train_loss) or result.global_step != state['global_step'] or result.global_step not in saved:
                raise RuntimeError('Lượt Final chưa có bước cuối hữu hạn và checkpoint tương ứng đã lưu.')
            del trainer, model
        if not terminal_checkpoint(state, plan):
            raise RuntimeError('Lượt Final kết thúc ngoài lịch hoặc quy tắc dừng sớm đã xác nhận.')
        selection = promote_best_candidate(state, run, work, identity, state['global_step'])
        json_file(run / 'reports' / TRAINING_REPORT, {
            'identity': identity, 'status': 'completed', 'global_step': state['global_step'],
            'loss': train_loss, 'validation_history': validation_history(state), 'selected_adapter': selection,
            'early_stopped': early_stopping_step(state['log_history'], plan) is not None,
            'verified_checkpoint_steps_this_session': saved, 'resume_proof': proof,
        })
        store.publish(run)


def main(argv=None):
    from final_dataset import verify_final_dataset
    from final_evaluation import audit_task08, run_final_acceptance
    from huggingface_hub import hf_hub_download

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--mode', choices=('NEW_RUN', 'RESUME'), default='NEW_RUN')
    cli.add_argument('--checkpoint-dataset', required=True)
    cli.add_argument('--input-root', default='')
    cli.add_argument('--task08-report', default='')
    args = cli.parse_args(argv)
    try:
        if not DATASET_PATTERN.fullmatch(args.checkpoint_dataset) or args.checkpoint_dataset.casefold() != CHECKPOINT_DATASET:
            raise ValueError(f'Lượt Final duy nhất dùng Private Dataset {CHECKPOINT_DATASET}.')
        os.environ['CUDA_VISIBLE_DEVICES'] = '0'
        project = Path(__file__).resolve().parent
        if not (KAGGLE_ROOT / 'input').is_dir() or not (KAGGLE_ROOT / 'working').is_dir():
            raise ValueError('Mở notebook Final trên Kaggle.')
        scratch = scoped_directory(KAGGLE_ROOT / 'temp' / 'qwen-final', KAGGLE_ROOT)
        work_root = scoped_directory(KAGGLE_ROOT / 'working' / 'qwen-final', KAGGLE_ROOT / 'working')
        run = work_root / RUN_ID
        cache = scoped_directory(scratch / 'hf-cache', scratch)
        source = locate_input(args.input_root)
        with tempfile.TemporaryDirectory(prefix='final-gates-', dir=scratch) as directory:
            work = Path(directory)
            package_dir = scoped_directory(work / 'dataset', work)
            package = unpack_final(source, scratch, package_dir)
            plan = final_plan(project / 'model-config.json', package['splits']['train'])
            data, holdout, quality = verify_final_dataset(package_dir, package, project=project)
            old_independent = {case['id']: case for case in generate_cases()}
            old_regression = load_cases(project / 'benchmark.vi.jsonl')
            if len(holdout) != package['evaluation_cases'] or set(holdout) & (set(old_independent) | set(old_regression)):
                raise ValueError('Holdout Final thiếu ca hoặc có ID benchmark cũ.')
            mounted_report = Path(args.task08_report) if args.task08_report else None
            if mounted_report is not None:
                mounted_report = required_file(kaggle_attachment(mounted_report.parent), mounted_report.name, 32 * 1024**2)
            task08 = audit_task08(scratch, old_independent, old_regression, mounted_report=mounted_report)
            if task08.get('ready') is not True:
                raise ValueError('Kiểm tra bằng chứng từng câu TASK 08 chưa đạt. Dừng trước GPU.')
            print(json.dumps({'task08': {key: task08[key] for key in (
                'responses_rechecked', 'automatic_accuracy', 'objective_answer_cases_independent',
                'cases_with_rubric', 'error_counts',
            )}}, ensure_ascii=False), flush=True)
            tokenizer, options = load_tokenizer(cache)
            def model_file(name):
                return Path(hf_hub_download(MODEL_ID, name, revision=MODEL_REVISION, cache_dir=str(cache), token=False))

            if digest_file(model_file('tokenizer.json')) != package['tokenizer_sha256']:
                raise ValueError('Tokenizer Qwen Final có SHA-256 không khớp gói dữ liệu.')
            model_inputs = verify_model_inputs(tokenizer, json.loads(model_file('config.json').read_bytes()),
                                               json.loads(model_file('generation_config.json').read_bytes()), task08)
            encoded_train, encoded_validation, audit = preflight_tokens(tokenizer, data, plan['max_length'])
            import torch as cpu_torch

            gradient = detached_cpu_gradient_probe(cpu_torch, tokenizer, encoded_train)
            print('Cổng CPU dữ liệu, benchmark, tokenizer và gradient đã đạt.', flush=True)
            store = prepare_final_destination(args.checkpoint_dataset, args.mode, run, scratch)
            torch, stats = runtime(scratch, training=not (run / 'adapter').is_dir(), provider='kaggle')
            environment = run_environment(project, tokenizer, stats)
            environment['source_sha256'].update({name: digest_file(project / name)
                                                 for name in ('final_sft.py', 'final_dataset.py', 'final_holdout.py')})
            plan['acceptance_source_sha256'] = digest_file(project / 'final_evaluation.py')
            plan['task08_report_sha256'] = task08['report_sha256']
            identity = {'model_id': MODEL_ID, 'model_revision': MODEL_REVISION,
                        'dataset_fingerprint': digest_bytes(json_bytes(data.manifest)),
                        'training': plan, 'environment': environment}
            provenance = {'model_id': MODEL_ID, 'model_revision': MODEL_REVISION, 'run_id': RUN_ID,
                          'dataset_fingerprint': identity['dataset_fingerprint'], 'final_manifest_sha256': FINAL_MANIFEST_SHA256,
                          'holdout_sha256': package['sha256']['evaluation.jsonl'], 'task08_audit': task08,
                          'data_quality': quality, 'token_audit': audit, 'gradient_probe': gradient, 'model_inputs': model_inputs}
            fit_final(args.mode, run, scratch, tokenizer, options, (encoded_train, encoded_validation), identity, torch, store)
            metadata = required_file(run / 'adapter', 'training-manifest.json', 128 * 1024)
            if json.loads(metadata.read_bytes())['identity'] != identity:
                raise ValueError('Adapter Final không khớp danh tính đã xác nhận.')
            gc.collect()
            torch.cuda.empty_cache()
            run_final_acceptance(run, work, tokenizer, options, torch, store, holdout=holdout, provenance=provenance)
            return 0
    except (CheckpointError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        print(f'Dừng Final: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
