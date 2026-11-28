"""Run the bounded, isolated Qwen Tutor research experiment on one Kaggle T4."""

import argparse
import gc
import json
import math
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from checkpoint import publish_checkpoint, restore_checkpoint, verify_checkpoint
from dataset import SPLITS, Record
from evaluate import generate_runs
from final_evaluation import QWEN_SPECIAL_TOKENS
from final_sft import detached_cpu_gradient_probe
from kaggle_storage import DATASET_PATTERN, KaggleRunStore
from train_sft import (
    AUTO_CURATED_PILOT,
    GIB,
    KAGGLE_ROOT,
    MODEL_ID,
    MODEL_REVISION,
    PreparedData,
    checked_checkpoint_step,
    construct_trainer,
    digest_file,
    json_file,
    kaggle_attachment,
    load_adapter,
    load_tokenizer,
    preflight_tokens,
    publish_adapter,
    quantized_base,
    read_plan,
    required_file,
    run_environment,
    runtime,
    scoped_directory,
    training_model,
)

PROJECT = Path(__file__).resolve().parent
RUN_PREFIX = 'kaggle-v2-tutor-specialized-'
STORE_PREFIX = 'ai-study-tutor-specialized-'
ZIP_NAME = 'qwen_tutor_specialized.zip'
START = 'experiment-started.json'
PROGRESS = 'training.json'
BASELINES = 'validation-baselines.json'
ACCEPTANCE = 'acceptance.json'
MAX_UPDATES = 32
MAX_QUALITY_CHECKS = 4
MAX_CASES_PER_SUITE = 56
PATIENCE = 2
LEGACY_INPUT_MANIFEST = '00ec789ae9fc1ac6d80f97361d5a8d4ed6354f182bd18aaa634054b4e45438f1'
LEGACY_INPUT_ARCHIVE = 'ac8445078aaf743f15b35c6b019e13ef4df8b6e323a28eece3ca9c1e60067065'
LEGACY_INPUT_CODE = {
    'specialized_tutor_run.py': 'fba651891b3e9b198cd2281ec4c60baf35f7dc16e7a9f224a44c664033a4651d',
    'specialized_dataset.py': '51dc8619564608bab2c8b587a8794a3232b083d4cce9593768d9ece439f7a991',
}


def training_plan(run_id, train_rows):
    args = SimpleNamespace(run_id=run_id, dataset_zip=ZIP_NAME, epochs=2, max_length=1024,
                           data_mode=AUTO_CURATED_PILOT, full=True, sample=False)
    plan = read_plan(PROJECT / 'model-config.json', args)
    batch = plan['micro_batch_size'] * plan['gradient_accumulation_steps']
    epoch_steps = train_rows // batch
    if epoch_steps < 3:
        raise ValueError('Cần ít nhất ba bước optimizer mỗi epoch để theo dõi chất lượng.')
    interval = min(8, max(2, math.ceil(epoch_steps / 2)))
    rounds = min(MAX_QUALITY_CHECKS, min(MAX_UPDATES, epoch_steps * 2) // interval)
    return {**plan, 'workflow_version': 'tutor-specialized-v1', 'lora_rank': 8, 'lora_alpha': 16,
            'learning_rate': 2e-5, 'scheduler': 'cosine', 'warmup_ratio': 0.03,
            'max_steps': rounds * interval, 'save_steps': interval, 'eval_steps': interval,
            'evaluation': 'specialized-validation-quality', 'quality_patience': PATIENCE}


def require_scope(run_id, dataset):
    match = DATASET_PATTERN.fullmatch(dataset)
    if not re.fullmatch(re.escape(RUN_PREFIX) + '[a-z0-9][a-z0-9-]{0,34}', run_id):
        raise ValueError(f'RUN_ID cần bắt đầu bằng {RUN_PREFIX} và có tag riêng.')
    if not match or not match[2].startswith(STORE_PREFIX) or len(match[2]) <= len(STORE_PREFIX):
        raise ValueError(f'Dùng Private Dataset riêng với slug {STORE_PREFIX}<tag>.')


def read_json(directory, name):
    return json.loads(required_file(directory, name, 32 * 1024 * 1024).read_bytes())


def resume_identity(stored, current):
    """Keep a verified older run's checkpoint identity when only its intake format changed."""
    if stored == current:
        return current
    if current['dataset_fingerprint'] == LEGACY_INPUT_MANIFEST:
        environment = current['environment']
        sources = {name: sha for name, sha in environment['source_sha256'].items() if name != 'specialized_input.py'}
        previous = {
            **current, 'dataset_fingerprint': LEGACY_INPUT_ARCHIVE,
            'environment': {**environment, 'source_sha256': {**sources, **LEGACY_INPUT_CODE}},
        }
        if stored == previous:
            return stored
    raise ValueError('RESUME cần đúng checkpoint, suite, cấu hình và bộ dữ liệu đã xác minh.')


def quality_state(history, plan):
    """Select by scored validation only, with bounded patience even when none qualify."""
    from specialized_tutor_eval import selection_rank

    expected = list(range(plan['eval_steps'], plan['max_steps'] + 1, plan['eval_steps']))
    if [entry['step'] for entry in history] != expected[:len(history)]:
        raise ValueError('Lịch checkpoint chất lượng đã lưu không khớp kế hoạch.')
    best = None
    best_rank = None
    last_improvement = 0
    for index, entry in enumerate(history):
        if index >= PATIENCE + 1 and index - 1 - last_improvement >= PATIENCE:
            raise ValueError('Lịch sử có checkpoint sau khi điều kiện dừng sớm đã đạt.')
        report = entry['validation']
        if report['stage'] != 'validation' or report['suite_sha256'] != plan['validation_sha256']:
            raise ValueError('Checkpoint cần đúng suite validation đã ghim.')
        if report['qualified']:
            rank = selection_rank(report)
            if best_rank is None or rank > best_rank:
                best, best_rank = entry['step'], rank
                last_improvement = index
    stop = len(history) >= PATIENCE + 1 and len(history) - 1 - last_improvement >= PATIENCE
    return best, stop


def validate_report(report, identity, step):
    if report['identity'] != identity or report['global_step'] != step:
        raise ValueError('Báo cáo chất lượng, danh tính hoặc bước checkpoint không khớp.')
    plan = identity['training']
    best, early = quality_state(report['quality_history'], plan)
    if (step not in {1, *range(plan['eval_steps'], plan['max_steps'] + 1, plan['eval_steps'])}
            or len(report['quality_history']) != step // plan['eval_steps']
            or report['selected_checkpoint'] != best or report['early_stopped'] != early
            or report['status'] != ('completed' if early or step == plan['max_steps'] else 'training')):
        raise ValueError('Trạng thái chọn checkpoint không khớp kết quả validation đã lưu.')


def measure(model, tokenizer, cases, variant):
    from specialized_tutor_eval import GENERATION_MAX_NEW_TOKENS, prompt_cases

    arm = 'fine_tuned' if variant == 'fine_tuned' else 'base'
    rows = generate_runs(model, tokenizer, prompt_cases(cases, variant), variant=arm,
                         max_new_tokens=GENERATION_MAX_NEW_TOKENS)
    return [{**row, 'variant': variant} for row in rows]


def evaluation_base(torch, options):
    from peft import prepare_model_for_kbit_training

    # Match the non-quantized parameter dtypes of the training model used for validation.
    return prepare_model_for_kbit_training(quantized_base(torch, options), use_gradient_checkpointing=False)


def base_arms(torch, options, tokenizer, cases):
    model = evaluation_base(torch, options)
    if getattr(model, 'peft_config', None):
        raise ValueError('Base phải sạch adapter tại cả hai phép đo.')
    try:
        return {name: measure(model, tokenizer, cases, name) for name in ('base', 'base_tutor')}
    finally:
        del model
        gc.collect()
        torch.cuda.empty_cache()


def saved_scores(report_directory, identity, cases, torch, options, tokenizer):
    from specialized_tutor_eval import suite_sha256

    path = report_directory / BASELINES
    fingerprint = suite_sha256(cases)
    if path.is_file():
        stored = read_json(report_directory, BASELINES)
        if stored['identity'] != identity or stored['suite_sha256'] != fingerprint:
            raise ValueError('Baseline không khớp danh tính hoặc suite validation.')
        return stored['runs']
    runs = base_arms(torch, options, tokenizer, cases)
    json_file(path, {'identity': identity, 'suite_sha256': fingerprint, 'runs': runs})
    return runs


def checked_adapter(path, scratch, identity, step):
    target = Path(scratch)
    manifest = load_adapter(path, target)
    if manifest['identity'] != identity or manifest['global_step'] != step:
        raise ValueError('Adapter không khớp checkpoint được chọn và manifest đã ghim.')
    return manifest


def finish_fit(run, scratch, identity, step):
    selected = run / 'validation-adapters' / f'checkpoint-{step}'
    output = run / 'adapter'
    with tempfile.TemporaryDirectory(prefix='specialized-selected-', dir=scratch) as temporary:
        local = Path(temporary)
        candidate = checked_adapter(selected, local, identity, step)
        needs_export = not output.exists()
        if needs_export:
            publish_adapter(local, output, identity, step)
        if checked_adapter(output, local, identity, step) != candidate:
            raise ValueError('Adapter xuất bản khác manifest của ứng viên validation.')
    return needs_export


def fit(mode, run, scratch, identity, torch, tokenizer, options, encoded, cases, store):
    from specialized_tutor_eval import score_experiment
    from transformers import TrainerCallback, set_seed

    reports = scoped_directory(run / 'reports', run)
    checkpoints = scoped_directory(run / 'checkpoints', run)
    candidates = scoped_directory(run / 'validation-adapters', run)
    plan = identity['training']
    with tempfile.TemporaryDirectory(prefix='specialized-train-', dir=scratch) as temporary:
        work = Path(temporary)
        restore = state = None
        history = []
        last_step = 0
        if mode == 'RESUME':
            if read_json(reports, START) != identity:
                raise ValueError('RESUME chỉ chấp nhận đúng mô hình, dataset và runtime đã xác minh.')
            restore = restore_checkpoint(checkpoints, work / 'restore', identity, min_free_bytes=GIB)
            state = checked_checkpoint_step(checkpoints, restore / 'trainer_state.json')
            progress = read_json(reports, PROGRESS)
            last_step = state['global_step']
            validate_report(progress, identity, last_step)
            history = progress['quality_history']
            if progress['status'] == 'completed':
                selected = progress['selected_checkpoint']
                if selected is not None and finish_fit(run, scratch, identity, selected):
                    store.publish(run)
                return progress

        baselines = saved_scores(reports, identity, cases, torch, options, tokenizer)
        set_seed(plan['seed'])
        model = training_model(torch, options, plan)
        if list(model.active_adapters) != ['default']:
            raise ValueError('Huấn luyện chỉ dùng một adapter LoRA mới của đúng lượt.')
        best, stop = quality_state(history, plan)
        progress = None

        def save_checkpoint(directory, _validation_loss):
            nonlocal best, stop, progress
            full = publish_checkpoint(directory, checkpoints, identity, keep=2, min_free_bytes=GIB)
            step = verify_checkpoint(full, identity)['step']
            saved = read_json(directory, 'trainer_state.json')
            if step % plan['eval_steps'] == 0:
                training = model.training
                try:
                    # Generation resets torch's seed. Preserve the exact training RNG stream.
                    with torch.random.fork_rng(devices=[0]):
                        rows = measure(model, tokenizer, cases, 'fine_tuned')
                finally:
                    model.train(training)
                evaluation = score_experiment(cases, {**baselines, 'fine_tuned': rows}, stage='validation',
                                              expected_suite_sha256=plan['validation_sha256'])
                loss = next(item['eval_loss'] for item in reversed(saved['log_history']) if item.get('step') == step
                            and 'eval_loss' in item)
                if not math.isfinite(loss):
                    raise ValueError('Validation loss không hữu hạn.')
                history.append({'step': step, 'validation_loss': loss, 'validation': evaluation})
                best, stop = quality_state(history, plan)
                if best == step:
                    publish_adapter(directory, candidates / f'checkpoint-{step}', identity, step)
            progress = {'identity': identity, 'global_step': step, 'quality_history': history,
                        'selected_checkpoint': best, 'early_stopped': stop, 'resume_proof': resume_proof,
                        'status': 'completed' if stop or step == plan['max_steps'] else 'training'}
            json_file(reports / PROGRESS, progress)
            store.publish(run)

        trainer, resume_proof = construct_trainer(torch, model, tokenizer, plan, work / 'trainer', *encoded, state,
                                                 save_checkpoint)

        class QualityControl(TrainerCallback):
            def on_step_end(self, args, state, control, **kwargs):
                if trainer.accelerator.optimizer_step_was_skipped:
                    raise RuntimeError('FP16 bỏ qua optimizer step. Dừng để không ghi sai lịch checkpoint.')
                if state.global_step == 1:
                    control.should_save = True
                return control

            def on_save(self, args, state, control, **kwargs):
                if stop:
                    control.should_training_stop = True
                return control

        trainer.add_callback(QualityControl())
        if mode == 'NEW_RUN':
            json_file(reports / START, identity)
            store.publish(run)
        result = trainer.train(resume_from_checkpoint=str(restore) if restore else None)
        if (progress is None or progress['status'] != 'completed' or result.global_step <= last_step
                or result.global_step != progress['global_step'] or not math.isfinite(float(result.training_loss))):
            raise RuntimeError('Lượt train chưa có checkpoint cuối hữu hạn đã xác minh.')
        trainer = model = None
        gc.collect()
        torch.cuda.empty_cache()
        if best is not None:
            finish_fit(run, scratch, identity, best)
            store.publish(run)
        return progress


def final_acceptance(run, scratch, identity, progress, cases, torch, tokenizer, options, store):
    from specialized_tutor_eval import score_experiment

    reports = run / 'reports'
    step = progress['selected_checkpoint']
    common = {'identity': identity, 'validation_selected_step': step, 'fallback': 'base_tutor'}
    if (reports / ACCEPTANCE).is_file():
        stored = read_json(reports, ACCEPTANCE)
        if any(stored.get(key) != value for key, value in common.items()):
            raise ValueError('Kết quả nghiệm thu đã lưu không khớp manifest của lượt này.')
        return stored
    if step is None:
        verdict = {**common, 'status': 'EXPERIMENT_NOT_MET', 'reason': 'no_qualified_validation_checkpoint',
                   'holdout_evaluated': False}
    else:
        from peft import PeftModel

        runs = base_arms(torch, options, tokenizer, cases)
        with tempfile.TemporaryDirectory(prefix='specialized-eval-', dir=scratch) as temporary:
            verified = Path(temporary)
            adapter = checked_adapter(run / 'adapter', verified, identity, step)
            base = evaluation_base(torch, options)
            model = PeftModel.from_pretrained(base, str(verified), is_trainable=False, local_files_only=True)
            if list(model.active_adapters) != ['default']:
                raise ValueError('Cần đúng một adapter đã chọn trên Base sạch.')
            runs['fine_tuned'] = measure(model, tokenizer, cases, 'fine_tuned')
            del model, base
            gc.collect()
            torch.cuda.empty_cache()
        result = score_experiment(cases, runs, stage='holdout',
                                  expected_suite_sha256=identity['training']['holdout_sha256'])
        verdict = {**common, 'status': 'EXPERIMENT_MET' if result['qualified'] else 'EXPERIMENT_NOT_MET',
                   'holdout_evaluated': True, 'adapter_files': adapter['files'], 'holdout_report': result}
    json_file(reports / ACCEPTANCE, verdict)
    store.publish(run)
    return verdict


def preflight(source, expected_zip_sha256, expected_manifest_sha256, *, cache):
    from huggingface_hub import hf_hub_download
    from specialized_dataset import validate_package
    from specialized_input import read_input
    from specialized_tutor_eval import (
        GENERATION_MAX_NEW_TOKENS,
        prompt_cases,
        suite_coverage,
        suite_sha256,
    )

    manifest, payload, proof = read_input(source, expected_zip_sha256=expected_zip_sha256,
                                          expected_manifest_sha256=expected_manifest_sha256)
    manifest, splits, validation, holdout = validate_package(manifest, payload, require_ready=True)
    if any(not 0 < len(suite) <= MAX_CASES_PER_SUITE for suite in (validation, holdout)):
        raise ValueError('Suite đánh giá vượt ngân sách đã đặt.')
    for stage, suite in (('validation', validation), ('holdout', holdout)):
        if suite_coverage(suite, stage)['blockers']:
            raise ValueError(f'Suite {stage} chưa đạt độ phủ. Dừng trước GPU.')
    tokenizer, options = load_tokenizer(cache)
    actual = Path(hf_hub_download(MODEL_ID, 'tokenizer.json', revision=MODEL_REVISION, cache_dir=str(cache), token=False))
    if (digest_file(actual) != manifest['tokenizer_sha256']
            or tokenizer.pad_token_id != QWEN_SPECIAL_TOKENS['pad_token_id']
            or tokenizer.eos_token_id != QWEN_SPECIAL_TOKENS['eos_token_id'][0]):
        raise ValueError('Tokenizer, EOS hoặc padding không khớp cấu hình đã ghim.')
    records = {split: [Record(i, j, row) for j, row in enumerate(splits.get(split, ()), 1)]
               for i, split in enumerate(SPLITS, 1)}
    data = PreparedData(records, records['train'], records['validation'], manifest)
    train, valid, audit = preflight_tokens(tokenizer, data, 1024)
    for suite in (validation, holdout):
        for variant in ('base', 'base_tutor'):
            for case in prompt_cases(suite, variant).values():
                length = len(tokenizer.apply_chat_template(case['messages'], tokenize=True, add_generation_prompt=True))
                if not 0 < length <= 2048:
                    raise ValueError(f'{case["id"]}: prompt đánh giá vượt giới hạn 2048 token.')
    fingerprint = {'validation_sha256': suite_sha256(validation), 'holdout_sha256': suite_sha256(holdout),
                   'generation_cap': GENERATION_MAX_NEW_TOKENS}
    return tokenizer, options, (train, valid), validation, holdout, audit, fingerprint, proof


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment-input', '--experiment-zip', dest='experiment_input', type=Path, required=True)
    parser.add_argument('--expected-zip-sha256', required=True)
    parser.add_argument('--expected-manifest-sha256', required=True)
    parser.add_argument('--checkpoint-dataset', default='')
    parser.add_argument('--run-id', default='')
    parser.add_argument('--mode', choices=('NEW_RUN', 'RESUME'), default='NEW_RUN')
    parser.add_argument('--confirm-experiment', action='store_true')
    parser.add_argument('--preflight-only', action='store_true')
    args = parser.parse_args(argv)
    os.environ['CUDA_VISIBLE_DEVICES'] = '' if args.preflight_only else '0'
    if not args.preflight_only:
        if not args.confirm_experiment:
            raise ValueError('Cần chủ động xác nhận lần huấn luyện nghiên cứu.')
        require_scope(args.run_id, args.checkpoint_dataset)
    path = args.experiment_input
    source = kaggle_attachment(path) if path.is_dir() else required_file(
        kaggle_attachment(path.parent), path.name, 32 * 1024**2,
    )
    scratch = scoped_directory(KAGGLE_ROOT / 'temp' / 'qwen-specialized', KAGGLE_ROOT)
    cache = scoped_directory(scratch / 'hf-cache', scratch)
    tokenizer, options, encoded, validation, holdout, audit, fingerprint, proof = preflight(
        source, args.expected_zip_sha256, args.expected_manifest_sha256, cache=cache,
    )
    import torch as cpu_torch

    gradient = detached_cpu_gradient_probe(cpu_torch, tokenizer, encoded[0])
    plan = {**training_plan(args.run_id or RUN_PREFIX + 'preflight', len(encoded[0])), **fingerprint}
    budget = {'max_optimizer_steps': plan['max_steps'], 'validation_interval': plan['eval_steps'],
              'max_generation_calls': (2 + plan['max_steps'] // plan['eval_steps']) * len(validation) + 3 * len(holdout),
              'max_new_tokens_per_response': plan['generation_cap']}
    print(json.dumps({'status': 'READY_FOR_EXPERIMENT', 'tokenization': audit, 'gpu_budget': budget,
                      'gradient_probe': gradient, 'input_verification': proof}), flush=True)
    if args.preflight_only:
        return
    work = scoped_directory(KAGGLE_ROOT / 'working' / 'qwen-specialized', KAGGLE_ROOT / 'working')
    run = work / args.run_id
    store = KaggleRunStore.from_secret(args.checkpoint_dataset, scratch)
    store.prepare(run, mode=args.mode)
    if args.mode == 'RESUME' and not (run / 'checkpoints').is_dir():
        raise ValueError('Lượt đã ghi dấu bắt đầu nhưng chưa có checkpoint đầy đủ để RESUME.')
    torch, stats = runtime(scratch, training=not (run / 'adapter').is_dir(), provider='kaggle')
    env = run_environment(PROJECT, tokenizer, stats)
    for name in ('specialized_tutor_run.py', 'specialized_dataset.py', 'specialized_input.py', 'specialized_cases.py',
                 'specialized_tutor_eval.py', 'evaluate.py', 'benchmark_v2.py', 'final_sft.py',
                 'training_repair_eval.py', 'kaggle_storage.py', 'model-config.json'):
        env['source_sha256'][name] = digest_file(PROJECT / name)
    identity = {'model_id': MODEL_ID, 'model_revision': MODEL_REVISION, 'training': plan, 'environment': env,
                'dataset_fingerprint': proof['dataset_fingerprint']}
    if args.mode == 'RESUME':
        identity = resume_identity(read_json(run / 'reports', START), identity)
    progress = fit(args.mode, run, scratch, identity, torch, tokenizer, options, encoded, validation, store)
    verdict = final_acceptance(run, scratch, identity, progress, holdout, torch, tokenizer, options, store)
    print(json.dumps({'status': verdict['status'], 'validation_selected_step': verdict['validation_selected_step'],
                      'report': str(run / 'reports' / ACCEPTANCE)}), flush=True)


if __name__ == '__main__':
    main()
