"""Run the pinned AI Study Assistant QLoRA experiment on a single cloud CUDA device."""

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import random
import re
import shutil
import stat
import sys
import tempfile
import uuid
import zipfile
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from dataset import (
    SPLITS,
    dataset_issues,
    invalid_constant,
    normalize,
    pending_license,
    pending_metadata,
    read_records,
    split_records,
    unique_object,
)

MODEL_ID = 'Qwen/Qwen3-4B-Instruct-2507'
MODEL_REVISION = 'cdbee75f17c01a7cc42f958dc650907174af0554'
PINS = {'transformers': '4.57.6', 'accelerate': '1.12.0', 'bitsandbytes': '0.48.2', 'peft': '0.18.1'}
COLAB_ROOT = Path('/content/ai-study-qwen-sft')
DRIVE_ROOT = Path('/content/drive/MyDrive/AI Study Assistant/ai-training/sft')
KAGGLE_ROOT = Path('/kaggle')
KAGGLE_V2_ZIP = 'qwen_tutor_auto_curated_v2.zip'
KAGGLE_V2_MANIFEST_SHA256 = 'deeebee423792315d8c68b25738158bf34f21eec4cb37be8a43a69b0feb38478'
KAGGLE_V21_ZIP = 'qwen_tutor_auto_curated_v21.zip'
KAGGLE_V21_MANIFEST_SHA256 = 'eb47c9f489fd33aa0e38565ef298fc728bd9cb20286597753d09c2662d5e0c77'
V21_DATASET_TAG = 'qwen-tutor-v2.1'
KAGGLE_VI_PREFIX = 'kaggle-vi-'
KAGGLE_EVAL_SYNC_INTERVAL = 64
GIB = 2**30
SMOKE_STEPS = 2
SMOKE_TRAIN_LIMIT = 16
SMOKE_EVAL_LIMIT = 4
METADATA_VERSION = 1
WORKFLOW_VERSION = 2
V2_WORKFLOW_VERSION = 3
V21_WORKFLOW_VERSION = 4
V21_EPOCH_CHOICES = (2, 3, 4, 5)
CONTINUATION_PREFIX = 'kaggle-v21-continued-'
CONTINUATION_SOURCE_RUN = 'kaggle-v21-20261126T142511Z-c83066cd'
CONTINUATION_SOURCE_STEP = 400
CONTINUATION_LOSS_LIMIT = 0.469063
CONTINUATION_SOURCE_TRAINER_SHA256 = '6f34497866d8a83e3f0c6d6dd941e9f40171cb820daf02f5d115fcb8491ec538'
CONTINUATION_SOURCE_FILE = 'reports/continuation-source.json'
CONTINUATION_REPORT = 'continuation-completed.json'
V1_TRAINER_SHA256 = '206e8096070eb90a7a0d70ed4ba5fcff4cf20404ab1050504686da0914ae7cfd'
KAGGLE_PRE_FINALIZE_TRAINER_SHA256 = '9b8989271269655875bbe22d8c49e91fef5006450308e4e7849111900252a101'
V1_RUN_ID = 'sft-20261126T075535Z-f360d06c'
SEED = 42
UPLOAD_LIMIT = 128 * 1024 * 1024
IGNORE_INDEX = -100
SAMPLE = 'SAMPLE'
HUMAN_APPROVED = 'HUMAN_APPROVED'
AUTO_CURATED_PILOT = 'AUTO_CURATED_PILOT'
DATA_MODES = (SAMPLE, HUMAN_APPROVED, AUTO_CURATED_PILOT)
SOURCE_NAMES = {SAMPLE: 'sample', HUMAN_APPROVED: 'reviewed', AUTO_CURATED_PILOT: 'auto-curated-pilot'}
SPLIT_NAMES = frozenset(name + '.jsonl' for name in SPLITS)
PILOT_REQUIRED = SPLIT_NAMES | {'manifest.json', 'ATTRIBUTION.txt', 'LICENSE-APACHE-2.0.txt'}
PILOT_CC_NAMES = {'LICENSE-CC-BY-SA-3.0.txt', 'LICENSE-CC-BY-SA-3.0.html'}
V2_EVALUATION = 'evaluation.jsonl'
V2_LICENSE_NAMES = {
    'LICENSE-MIT-GSM8K.txt', 'LICENSE-CC-BY-4.0.html', 'LICENSE-CC-BY-SA-4.0.html',
}
PILOT_METADATA_LIMIT = 512 * 1024
V2_MANIFEST_LIMIT = 4 * 1024 * 1024
V2_EVALUATION_LIMIT = 2 * 1024 * 1024


@dataclass(frozen=True)
class PreparedData:
    splits: dict
    train: list
    validation: list
    manifest: dict


def digest_bytes(value):
    return hashlib.sha256(value).hexdigest()


def digest_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()


def json_file(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix='.write-', dir=path.parent, delete=False) as pending:
        temp = Path(pending.name)
        try:
            pending.write(json_bytes(value) + b'\n')
            pending.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def scoped_directory(path, parent):
    if not path.resolve().is_relative_to(parent.resolve()):
        raise ValueError('Thư mục nằm ngoài phạm vi của lượt chạy.')
    if path.is_symlink():
        raise ValueError('Không dùng liên kết tượng trưng cho thư mục lượt chạy.')
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def required_file(directory, name, maximum=UPLOAD_LIMIT):
    path = directory / name
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
        raise ValueError(f'Thiếu {name}, tệp rỗng hoặc kích thước không được hỗ trợ.')
    return path


def data_mode(args):
    return args.data_mode or (SAMPLE if args.sample else HUMAN_APPROVED)


def validate_data_options(args):
    mode = data_mode(args)
    if args.mode == 'EVALUATE_ONLY':
        if any((args.dataset_folder, args.data_mode, args.sample, args.reviewed, args.full, args.pause_at_step,
                args.confirm_auto_curated_full, args.tokenizer_preflight, args.preflight)):
            raise ValueError('EVALUATE_ONLY chỉ nhận ZIP đánh giá và mã hai adapter.')
        if bool(args.dataset_zip) != bool(args.v1_run_id) or args.v1_run_id == args.run_id:
            raise ValueError('So sánh ba mô hình cần ZIP V2 và hai mã lượt riêng.')
        return
    if args.v1_run_id or args.v2_run_id:
        raise ValueError('Mã lượt đối chứng dành cho EVALUATE_ONLY.')
    if args.pause_at_step is not None and (not args.full or args.preflight or args.pause_at_step < 1):
        raise ValueError('--pause-at-step cần bước nguyên dương và chế độ FULL.')
    if args.tokenizer_preflight and not args.preflight:
        raise ValueError('--tokenizer-preflight cần đi kèm --preflight.')
    if args.sample and mode != SAMPLE:
        raise ValueError('--sample không dùng cùng chế độ dữ liệu khác.')
    if mode == SAMPLE:
        if any((args.full, args.dataset_folder, args.dataset_zip, args.reviewed, args.confirm_auto_curated_full)):
            raise ValueError('Mẫu tĩnh chỉ dành cho smoke và dùng lượt riêng.')
    elif mode == HUMAN_APPROVED:
        if not args.dataset_folder or not args.reviewed or args.dataset_zip or args.confirm_auto_curated_full:
            raise ValueError('HUMAN_APPROVED cần thư mục split đã duyệt và xác nhận --reviewed.')
    elif not args.dataset_zip or args.dataset_folder or args.reviewed or (args.full and not args.preflight and not args.confirm_auto_curated_full):
        raise ValueError('AUTO_CURATED_PILOT cần ZIP riêng. Chạy full cần --confirm-auto-curated-full.')


def validate_runtime_options(args):
    if args.continue_best and (
        args.runtime != 'kaggle' or args.dataset_zip != KAGGLE_V21_ZIP or args.mode == 'EVALUATE_ONLY'
        or not args.run_id.startswith(CONTINUATION_PREFIX) or args.run_id == CONTINUATION_PREFIX
        or args.epochs != 2 or args.max_length != 1024
        or args.preflight or args.finalize_only
    ):
        raise ValueError('Lượt bổ sung cần Kaggle V2.1, mã riêng và lịch FULL 2 epoch / 1024 token.')
    if args.source_checkpoint_dataset and not args.continue_best:
        raise ValueError('Chỉ chỉ định kho nguồn cho lượt bổ sung.')
    if args.continue_best:
        from kaggle_storage import DATASET_PATTERN

        for reference in (args.checkpoint_dataset, args.source_checkpoint_dataset or 'auto'):
            if reference != 'auto' and not DATASET_PATTERN.fullmatch(reference):
                raise ValueError('Cần định danh owner/slug của Private Dataset nguồn và đích.')
    if args.mode != 'EVALUATE_ONLY' and args.run_id.startswith(CONTINUATION_PREFIX) != args.continue_best:
        raise ValueError('Tiền tố lượt bổ sung cần đi cùng --continue-best.')
    if args.finalize_only and (
        args.runtime != 'kaggle' or args.mode != 'RESUME' or args.resume_step is None
        or args.pause_at_step is not None or args.preflight
    ):
        raise ValueError('FINALIZE_ONLY cần Kaggle RESUME và một bước checkpoint cụ thể, không có bước tạm dừng.')
    kaggle_flags = (args.input_root, args.checkpoint_dataset, args.v1_adapter_root, args.v2_adapter_root, args.v2_run_id)
    if args.runtime == 'colab':
        if any(kaggle_flags) or args.dataset_zip == KAGGLE_V21_ZIP:
            raise ValueError('Cấu hình Dataset Kaggle chỉ dùng với --runtime kaggle.')
        return
    if not args.input_root or not args.checkpoint_dataset:
        raise ValueError('Kaggle cần thư mục Dataset đầu vào và định danh Dataset checkpoint riêng tư.')
    if args.mode != 'EVALUATE_ONLY' and data_mode(args) == HUMAN_APPROVED:
        # Dữ liệu tiếng Việt đã duyệt (vi_tutor_synth.py): thư mục split riêng, mã lượt kaggle-vi-, không dùng ZIP pilot.
        if not args.run_id.startswith(KAGGLE_VI_PREFIX) or len(args.run_id) == len(KAGGLE_VI_PREFIX):
            raise ValueError(f'Mã lượt Kaggle cho dữ liệu đã duyệt cần tiền tố {KAGGLE_VI_PREFIX} và phần định danh riêng.')
        if args.continue_best or any((args.v1_adapter_root, args.v2_adapter_root, args.v2_run_id)):
            raise ValueError('Lượt Kaggle dữ liệu đã duyệt không dùng adapter đối chứng hoặc lượt bổ sung.')
        return
    if args.dataset_zip not in {KAGGLE_V2_ZIP, KAGGLE_V21_ZIP}:
        raise ValueError('Kaggle chỉ dùng gói V2 hoặc V2.1 đã phát hành.')
    v21 = args.dataset_zip == KAGGLE_V21_ZIP
    prefix = 'kaggle-v21-' if v21 else 'kaggle-v2-'
    if not args.run_id.startswith(prefix) or len(args.run_id) == len(prefix):
        raise ValueError(f'Mã lượt Kaggle cần tiền tố {prefix} và phần định danh riêng.')
    if args.checkpoint_dataset == 'auto' and not v21:
        raise ValueError('Tạo kho checkpoint tự động chỉ dùng với V2.1.')
    if not (v21 and args.mode == 'EVALUATE_ONLY') and (args.v2_run_id or args.v2_adapter_root):
        raise ValueError('Adapter đối chứng V2 chỉ dùng để đánh giá V2.1.')
    if args.mode == 'EVALUATE_ONLY':
        if not args.v1_adapter_root or not args.v1_run_id:
            raise ValueError('So sánh Base/V1/V2 trên Kaggle cần thư mục adapter V1 đã gắn.')
        if v21 and (not args.v2_adapter_root or not args.v2_run_id
                     or args.v2_run_id in {args.run_id, args.v1_run_id}):
            raise ValueError('Đánh giá V2.1 cần adapter V2 và mã lượt đối chứng riêng.')
    elif (args.v1_adapter_root or not args.full or args.epochs not in (V21_EPOCH_CHOICES if v21 else (2,))
          or data_mode(args) != AUTO_CURATED_PILOT):
        raise ValueError('Huấn luyện Kaggle dùng FULL V2 hoặc V2.1, AUTO_CURATED_PILOT và số epoch đúng phiên bản.')


def kaggle_attachment(path):
    root = KAGGLE_ROOT / 'input'
    if not path.is_absolute() or path.is_symlink() or not path.is_dir():
        raise ValueError('Thư mục Kaggle Input không hợp lệ.')
    absolute = path.resolve()
    if absolute == root.resolve() or not absolute.is_relative_to(root.resolve()):
        raise ValueError('Thư mục gắn phải nằm trong /kaggle/input.')
    return absolute


def runtime_paths(args):
    if platform.system() != 'Linux':
        raise RuntimeError('Lệnh này chỉ chạy trong notebook Linux Colab hoặc Kaggle.')
    if args.runtime == 'kaggle':
        datasets = kaggle_attachment(Path(args.input_root))
        scratch_parent = scoped_directory(KAGGLE_ROOT / 'temp', KAGGLE_ROOT)
        scratch = scoped_directory(scratch_parent / 'ai-study-qwen', scratch_parent)
        working = KAGGLE_ROOT / 'working'
        if not working.is_dir():
            raise RuntimeError('Không tìm thấy /kaggle/working.')
        root = scoped_directory(working / 'ai-study-qwen', working)
        return scratch, scoped_directory(root / 'sft', root), datasets
    if not COLAB_ROOT.parent.is_dir():
        raise RuntimeError('Lệnh này cần runtime Colab.')
    mydrive = Path('/content/drive/MyDrive')
    if not mydrive.parent.is_mount() or not mydrive.is_dir():
        raise ValueError('Chưa gắn Google Drive cá nhân.')
    scratch = scoped_directory(COLAB_ROOT, COLAB_ROOT.parent)
    runs = scoped_directory(DRIVE_ROOT, mydrive)
    return scratch, runs, scoped_directory(DRIVE_ROOT.parent / 'datasets', mydrive)


def read_plan(config_path, args):
    config = json.loads(config_path.read_text(encoding='utf-8'))
    model = config['model']
    if (model['id'], model['revision'], model['license']) != (MODEL_ID, MODEL_REVISION, 'Apache-2.0'):
        raise ValueError('Cấu hình không khớp revision Qwen chính thức.')
    proposal = config['sft_qlora_proposal']
    expected = {
        'load_in_4bit': True, 'quant_type': 'nf4', 'double_quant': True, 'compute_dtype': 'float16',
        'fp16': True, 'bf16': False, 'lora_rank': 16, 'lora_alpha': 32, 'target_modules': 'all-linear',
        'micro_batch_size': 1, 'gradient_accumulation_steps': 8, 'gradient_checkpointing': True,
        'packing': False, 'optimizer': 'paged_adamw_8bit',
    }
    if any(proposal[key] != value or type(proposal[key]) is not type(value) for key, value in expected.items()):
        raise ValueError('Cấu hình LoRA hoặc NF4 không khớp kế hoạch T4.')
    lengths = [proposal['max_sequence_length'], *proposal['sequence_length_fallbacks']]
    if lengths != [2048, 1536, 1024] or args.max_length not in lengths:
        raise ValueError('Chọn chiều dài 2048, 1536 hoặc 1024 token.')
    epoch_choices = V21_EPOCH_CHOICES if args.dataset_zip == KAGGLE_V21_ZIP else (2, 3)
    if proposal['epoch_candidates'] != [2, 3] or args.epochs not in epoch_choices:
        raise ValueError(f'Số epoch hợp lệ: {", ".join(map(str, epoch_choices))}.')
    if proposal['learning_rate'] != 0.0001:
        raise ValueError('Kế hoạch này sử dụng learning rate 1e-4.')
    mode = data_mode(args)
    return {
        **expected,
        'scope': 'full' if args.full else 'smoke',
        'source': SOURCE_NAMES[mode],
        'data_mode': mode,
        'run_id': args.run_id,
        'max_length': args.max_length,
        'epochs': args.epochs,
        'max_steps': -1 if args.full else SMOKE_STEPS,
        'seed': SEED,
        'learning_rate': proposal['learning_rate'],
        'scheduler': 'linear',
        'warmup_steps': 0,
        'lora_dropout': 0.05,
        'initial_loss_scale': 1024.0,
        'max_grad_norm': 1.0,
        'save_steps': 25 if args.full else 1,
        'evaluation': 'epoch' if args.full else 'final-validation',
        'assistant_labeling': 'qwen-verified-all-splits-fast-offset-span-v2',
        'workflow_version': WORKFLOW_VERSION,
    }


def v2_plan(plan, data, *, continue_best=False):
    package = data.manifest.get('pilot_package', {})
    if package.get('schema_version') != 2:
        return plan
    if package.get('dataset') == V21_DATASET_TAG:
        if plan['scope'] != 'full' or not plan['run_id'].startswith('kaggle-v21-'):
            raise ValueError('V2.1 cần chế độ FULL và mã lượt Kaggle mới.')
        # One T4 with the pinned split: 1600 rows / 8 microbatches per update = 200 updates per epoch.
        rows_per_update = plan['micro_batch_size'] * plan['gradient_accumulation_steps']
        updates, remainder = divmod(len(data.train), rows_per_update)
        if not updates or remainder or updates % 2:
            raise ValueError('Tập train V2.1 phải chia được thành hai nửa epoch bằng nhau theo bước optimizer.')
        half_epoch = updates // 2
        return {
            **plan,
            'workflow_version': V21_WORKFLOW_VERSION,
            'pilot_manifest_sha256': package['manifest_sha256'],
            'evaluation': 'epoch-validation-best',
            'learning_rate': 1e-5 if continue_best else 5e-5,
            'scheduler': 'cosine',
            'warmup_ratio': 0.03,
            'max_steps': plan['epochs'] * updates,
            'eval_steps': half_epoch,
            'save_steps': half_epoch,
            'early_stopping_patience': 3,
            'early_stopping_threshold': 0.001,
        }
    return {
        **plan,
        'workflow_version': V2_WORKFLOW_VERSION,
        'pilot_manifest_sha256': package['manifest_sha256'],
        'evaluation': 'epoch-validation-best' if plan['scope'] == 'full' else plan['evaluation'],
    }


def validate_pilot_manifest(raw, names):
    try:
        manifest = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        raise ValueError('Manifest pilot không hợp lệ.') from None
    if (type(manifest) is not dict or manifest.get('data_mode') != AUTO_CURATED_PILOT
            or type(manifest.get('seed')) is not int or manifest['seed'] != SEED):
        raise ValueError('Manifest cần AUTO_CURATED_PILOT và seed 42.')
    version = manifest.get('schema_version', 1)
    if type(version) is not int or version not in (1, 2) or (V2_EVALUATION in names) != (version == 2):
        raise ValueError('ZIP V2 cần manifest schema_version 2 và evaluation.jsonl riêng.')
    if version == 2:
        case_count = manifest.get('evaluation_cases')
        if type(case_count) is not int or not 0 < case_count <= 1000:
            raise ValueError('Manifest V2 cần số ca evaluation_cases hợp lệ.')
    elif names & V2_LICENSE_NAMES:
        raise ValueError('Tệp giấy phép V2 cần ZIP schema_version 2.')
    hashes = manifest.get('sha256')
    counts = manifest.get('splits')
    if (type(hashes) is not dict or set(hashes) != names - {'manifest.json'}
            or not all(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) for value in hashes.values())):
        raise ValueError('Manifest cần SHA-256 cho mọi split, giấy phép và bản ghi công.')
    if type(counts) is not dict or set(counts) != set(SPLITS) or not all(type(count) is int and count > 0 for count in counts.values()):
        raise ValueError('Manifest cần số dòng của ba split không rỗng.')
    return manifest


def extract_pilot_zip(archive_path, local_directory, *, include_evaluation=False, expected_manifest_sha256=None):
    """Verify the flat Drive ZIP and extract only its bounded payload to empty local scratch."""
    if not local_directory.is_dir() or local_directory.is_symlink() or any(local_directory.iterdir()):
        raise ValueError('ZIP pilot cần thư mục tạm cục bộ rỗng.')
    required_file(archive_path.parent, archive_path.name)
    created = []
    complete = False
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            names = {item.filename for item in members}
            optional = PILOT_CC_NAMES | V2_LICENSE_NAMES | {V2_EVALUATION}
            if (len(members) != len(names) or not PILOT_REQUIRED <= names or names - PILOT_REQUIRED - optional
                    or len(names & PILOT_CC_NAMES) > 1):
                raise ValueError('ZIP pilot có tệp thiếu, lặp, đường dẫn lồng hoặc mục ngoài danh sách cho phép.')
            if sum(item.file_size for item in members) > UPLOAD_LIMIT:
                raise ValueError('ZIP pilot vượt quá dung lượng giải nén cho phép.')
            limits = dict.fromkeys(SPLIT_NAMES, UPLOAD_LIMIT)
            if V2_EVALUATION in names:
                limits.update({'manifest.json': V2_MANIFEST_LIMIT, V2_EVALUATION: V2_EVALUATION_LIMIT})
            for item in members:
                maximum = limits.get(item.filename, PILOT_METADATA_LIMIT)
                if (item.orig_filename != item.filename or item.is_dir() or not 0 < item.file_size <= maximum
                        or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                        or item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError('ZIP pilot chứa mục không an toàn hoặc quá giới hạn kích thước.')
            raw_manifest = archive.read('manifest.json')
            if expected_manifest_sha256 and digest_bytes(raw_manifest) != expected_manifest_sha256:
                raise ValueError('SHA-256 manifest không khớp gói V2 đã phát hành.')
            manifest = validate_pilot_manifest(raw_manifest, names)
            for item in members:
                path = local_directory / item.filename
                sha256 = hashlib.sha256()
                size = 0
                is_evaluation = item.filename == V2_EVALUATION
                persist = not is_evaluation or include_evaluation
                line_count = 0
                final_byte = b''
                with archive.open(item) as source, (path.open('xb') if persist else nullcontext()) as output:
                    if output is not None:
                        created.append(path)
                    for block in iter(lambda: source.read(64 * 1024), b''):
                        size += len(block)
                        if size > item.file_size:
                            raise ValueError('Kích thước tệp trong ZIP không khớp.')
                        sha256.update(block)
                        if output is not None:
                            output.write(block)
                        if is_evaluation:
                            line_count += block.count(b'\n')
                            final_byte = block[-1:]
                expected = digest_bytes(raw_manifest) if item.filename == 'manifest.json' else manifest['sha256'][item.filename]
                if size != item.file_size or sha256.hexdigest() != expected:
                    raise ValueError(f'SHA-256 hoặc kích thước {item.filename} không khớp ZIP pilot.')
                if is_evaluation and line_count + (final_byte != b'\n') != manifest['evaluation_cases']:
                    raise ValueError('Số ca đánh giá không khớp manifest V2.')
        complete = True
        return manifest
    except (zipfile.BadZipFile, NotImplementedError) as error:
        raise ValueError('ZIP pilot bị lỗi hoặc không hỗ trợ.') from error
    finally:
        if not complete:
            for path in created:
                path.unlink(missing_ok=True)


@contextmanager
def pilot_archive(args, datasets, scratch):
    path = datasets / args.dataset_zip
    if args.runtime != 'kaggle' or path.exists() or path.is_symlink():
        yield required_file(datasets, args.dataset_zip)
        return
    # Kaggle Dataset uploads may expose the extracted members instead of the uploaded ZIP.
    raw_manifest = required_file(datasets, 'manifest.json', V2_MANIFEST_LIMIT).read_bytes()
    if digest_bytes(raw_manifest) != kaggle_manifest_sha(args):
        raise ValueError('SHA-256 manifest không khớp gói Kaggle đã phát hành.')
    names = frozenset(json.loads(raw_manifest)['sha256']) | {'manifest.json'}
    validate_pilot_manifest(raw_manifest, names)
    limits = dict.fromkeys(SPLIT_NAMES, UPLOAD_LIMIT)
    limits.update({'manifest.json': V2_MANIFEST_LIMIT, V2_EVALUATION: V2_EVALUATION_LIMIT})
    files = [required_file(datasets, name, limits.get(name, PILOT_METADATA_LIMIT)) for name in sorted(names)]
    if sum(file.stat().st_size for file in files) > UPLOAD_LIMIT:
        raise ValueError('Dataset V2 đã giải nén vượt giới hạn kích thước.')
    with tempfile.TemporaryDirectory(prefix='kaggle-input-', dir=scratch) as work:
        restored_zip = Path(work) / args.dataset_zip
        with zipfile.ZipFile(restored_zip, 'x', compression=zipfile.ZIP_DEFLATED) as restored:
            for file in files:
                restored.write(file, file.name)
        yield restored_zip


def kaggle_manifest_sha(args):
    if args.runtime != 'kaggle':
        return None
    if args.dataset_zip == KAGGLE_V21_ZIP:
        if not KAGGLE_V21_MANIFEST_SHA256:
            raise ValueError('Chưa cấu hình SHA-256 chính thức cho gói V2.1.')
        return KAGGLE_V21_MANIFEST_SHA256
    return KAGGLE_V2_MANIFEST_SHA256


def pilot_input_manifest(args, datasets, scratch, destination, *, evaluation=False):
    expected = kaggle_manifest_sha(args)
    with pilot_archive(args, datasets, scratch) as archive:
        manifest = extract_pilot_zip(archive, destination, include_evaluation=evaluation, expected_manifest_sha256=expected)
    if (args.dataset_zip == KAGGLE_V21_ZIP) != (manifest.get('dataset') == V21_DATASET_TAG):
        raise ValueError('Nhãn phiên bản dữ liệu trong manifest không khớp ZIP đã chọn.')
    return manifest


def validate_split_permissions(records, mode, pilot_manifest):
    for record in records:
        permission = normalize(record.data['source_permission'])
        license_name = record.data['license']
        if pending_metadata(permission) or pending_license(license_name):
            raise ValueError(f'{record.location}: dữ liệu nháp hoặc giấy phép chưa xác định không dùng cho huấn luyện.')
        auto = bool(re.match(r'^auto_curated_pilot(?:\s*\||$)', permission))
        if mode == AUTO_CURATED_PILOT:
            if not re.match(r'^auto_curated_pilot\s*\|\s*\S', permission):
                raise ValueError(f'{record.location}: mục pilot cần nhãn AUTO_CURATED_PILOT riêng.')
            license_key = re.sub(r'[^a-z0-9]+', '', normalize(license_name))
            if (license_key.startswith('ccbysa30') or 'attributionsharealike30' in license_key) and not (
                pilot_manifest['sha256'].keys() & PILOT_CC_NAMES
            ):
                raise ValueError(f'{record.location}: ZIP thiếu giấy phép CC BY-SA 3.0.')
            if pilot_manifest.get('schema_version') == 2:
                required = {
                    'apache20': {'LICENSE-APACHE-2.0.txt'},
                    'ccbysa30': PILOT_CC_NAMES,
                    'ccby40': {'LICENSE-CC-BY-4.0.html'},
                    'ccbysa40': {'LICENSE-CC-BY-SA-4.0.html'},
                    'mit': {'LICENSE-MIT-GSM8K.txt'},
                    'projectoriginal': {'ATTRIBUTION.txt'},
                }.get(license_key)
                if required is None or not required & pilot_manifest['sha256'].keys():
                    raise ValueError(f'{record.location}: thiếu giấy phép tương ứng trong ZIP V2.')
        elif auto:
            raise ValueError(f'{record.location}: dữ liệu pilot không thuộc chế độ HUMAN_APPROVED.')
        elif not re.match(r'^approved\s*\|\s*\S', permission):
            raise ValueError(f'{record.location}: HUMAN_APPROVED cần provenance APPROVED từ bước xuất sau kiểm duyệt.')


def load_splits(project, data_directory, plan, reviewed=False, *, pilot_manifest=None):
    mode = plan.get('data_mode', SAMPLE if plan.get('source') == 'sample' else HUMAN_APPROVED)
    data = {'source': SOURCE_NAMES[mode], 'data_mode': mode}
    if mode == SAMPLE:
        if plan['scope'] == 'full' or data_directory or pilot_manifest is not None:
            raise ValueError('Mẫu tĩnh chỉ dành cho smoke và dùng lượt riêng.')
        sample = required_file(project, 'dataset.sample.jsonl', 512 * 1024)
        records, issues = read_records([sample])
        issues.extend(dataset_issues(records))
        if issues:
            raise ValueError('Mẫu không hợp lệ. ' + ' '.join(issues[:10]))
        splits = split_records(records, (0.8, 0.1, 0.1), plan['seed'])
        original_hashes = {'sample': digest_file(sample)}
    else:
        if data_directory is None or (mode == HUMAN_APPROVED and (not reviewed or pilot_manifest is not None)):
            raise ValueError('HUMAN_APPROVED cần train/validation/test đã rà soát quyền, dữ liệu cá nhân và trùng lặp.')
        if mode == AUTO_CURATED_PILOT and (reviewed or pilot_manifest is None):
            raise ValueError('AUTO_CURATED_PILOT cần ZIP đã xác minh, với nhãn pilot riêng.')
        paths = [required_file(data_directory, name + '.jsonl') for name in SPLITS]
        records, issues = read_records(paths)
        issues.extend(dataset_issues(records, cross_splits=True))
        if issues:
            raise ValueError('Dữ liệu không hợp lệ. ' + ' '.join(issues[:10]))
        validate_split_permissions(records, mode, pilot_manifest)
        splits = [[record for record in records if record.file_number == index] for index in range(1, 4)]
        original_hashes = {name: digest_file(path) for name, path in zip(SPLITS, paths)}
    counts = dict(zip(SPLITS, (len(rows) for rows in splits)))
    if any(rows == 0 for rows in counts.values()):
        raise ValueError('Cả ba tập phải có dữ liệu.')
    if mode == AUTO_CURATED_PILOT:
        if counts != pilot_manifest['splits'] or any(original_hashes[name] != pilot_manifest['sha256'][name + '.jsonl'] for name in SPLITS):
            raise ValueError('Số dòng hoặc SHA-256 của split pilot không khớp manifest.')
        data['pilot_package'] = {'manifest_sha256': digest_file(data_directory / 'manifest.json'), 'sha256': pilot_manifest['sha256']}
        if pilot_manifest.get('schema_version') == 2:
            data['pilot_package']['schema_version'] = 2
            if pilot_manifest.get('dataset') == V21_DATASET_TAG:
                data['pilot_package']['dataset'] = V21_DATASET_TAG
    train, validation, _ = splits
    if plan['scope'] == 'smoke':
        train, validation = train[:SMOKE_TRAIN_LIMIT], validation[:SMOKE_EVAL_LIMIT]
    if not train or not validation:
        raise ValueError('Không còn dữ liệu train hoặc validation.')
    data.update({
        'full_split_counts': counts,
        'source_hashes': original_hashes,
        'selected_counts': {'train': len(train), 'validation': len(validation)},
        'selected_train_sha256': digest_bytes(json_bytes([record.data for record in train])),
        'selected_validation_sha256': digest_bytes(json_bytes([record.data for record in validation])),
    })
    return PreparedData(dict(zip(SPLITS, splits)), train, validation, data)


def load_training_data(args, project, scratch, datasets, plan):
    if plan['data_mode'] == SAMPLE:
        return load_splits(project, None, plan)
    if plan['data_mode'] == AUTO_CURATED_PILOT:
        with tempfile.TemporaryDirectory(prefix='pilot-data-', dir=scratch) as temporary:
            data_root = Path(temporary)
            pilot_manifest = pilot_input_manifest(args, datasets, scratch, data_root)
            return load_splits(project, data_root, plan, pilot_manifest=pilot_manifest)
    data_root = datasets / args.dataset_folder
    if data_root.is_symlink() or not data_root.is_dir() or not data_root.resolve().is_relative_to(datasets):
        raise ValueError('Không tìm thấy thư mục bộ dữ liệu đã rà soát.')
    return load_splits(project, data_root, plan, args.reviewed)


def encode_example(tokenizer, record, maximum):
    messages = record.data['messages']
    location = record.location
    controls = [token for token in tokenizer.all_special_tokens if token]
    if any(token in message['content'] for message in messages for token in controls):
        raise ValueError(f'{location}: không cho phép token điều khiển trong nội dung tin nhắn.')
    if not tokenizer.is_fast or not tokenizer.eos_token:
        raise ValueError('Cần tokenizer Qwen nhanh cùng token kết thúc chính thức.')
    rendered = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
    spans = []
    for index in range(2, len(messages), 2):
        prefix = tokenizer.apply_chat_template(messages[:index], tokenize=False, add_generation_prompt=True)
        closed = tokenizer.apply_chat_template(messages[:index + 1], tokenize=False, add_generation_prompt=False)
        completion = prefix + messages[index]['content'] + tokenizer.eos_token
        if closed != completion + '\n' or not rendered.startswith(closed):
            raise ValueError(f'{location}: không xác minh được ranh giới assistant trong chat template.')
        spans.append((len(prefix), len(completion)))

    encoded = tokenizer(rendered, add_special_tokens=False, return_offsets_mapping=True)
    input_ids = encoded['input_ids']
    offsets = encoded['offset_mapping']
    canonical = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=False)
    if input_ids != canonical or len(offsets) != len(input_ids) or not input_ids:
        raise ValueError(f'{location}: token hoặc vị trí không khớp chat template.')
    if len(input_ids) > maximum:
        raise ValueError(f'{location} vượt {maximum} token. Rà soát độ dài dữ liệu trước khi chạy lại.')

    labels = [IGNORE_INDEX] * len(input_ids)
    span_number = 0
    matched = [[] for _ in spans]
    for token_index, (begin, end) in enumerate(offsets):
        if end <= begin:
            continue
        while span_number < len(spans) and begin >= spans[span_number][1]:
            span_number += 1
        if span_number == len(spans):
            break
        left, right = spans[span_number]
        if end <= left:
            continue
        if begin < left or end > right:
            raise ValueError(f'{location}: một token cắt qua ranh giới assistant.')
        labels[token_index] = input_ids[token_index]
        matched[span_number].append(token_index)
    for positions in matched:
        if len(positions) < 2 or input_ids[positions[-1]] != tokenizer.eos_token_id:
            raise ValueError(f'{location}: một lượt assistant thiếu nội dung hoặc EOS được giám sát.')
    return {'input_ids': input_ids, 'labels': labels}


def preflight_tokens(tokenizer, prepared, maximum):
    """Check all splits without truncation, retaining only the examples requested for training and validation."""
    limits = {'train': len(prepared.train), 'validation': len(prepared.validation)}
    used = {'train': [], 'validation': []}
    summary = {'maximum': maximum, 'splits': {}}
    for name in SPLITS:
        rows = prepared.splits[name]
        stats = {'rows': len(rows), 'max_tokens': 0, 'assistant_tokens': 0, 'masked_tokens': 0}
        for index, record in enumerate(rows):
            encoded = encode_example(tokenizer, record, maximum)
            length = len(encoded['input_ids'])
            masked = encoded['labels'].count(IGNORE_INDEX)
            stats['max_tokens'] = max(stats['max_tokens'], length)
            stats['assistant_tokens'] += length - masked
            stats['masked_tokens'] += masked
            if name in used and index < limits[name]:
                used[name].append(encoded)
        summary['splits'][name] = stats
    return used['train'], used['validation'], summary


def check_kaggle_nf4(torch):
    try:
        from bitsandbytes.functional import dequantize_4bit, quantize_4bit

        source = torch.linspace(-1, 1, 64, dtype=torch.float16, device='cuda:0')
        packed, state = quantize_4bit(source, quant_type='nf4')
        restored = dequantize_4bit(packed, state).reshape(source.shape)
        if restored.dtype != source.dtype or not bool(torch.isfinite(restored).all()):
            raise RuntimeError('Kết quả kiểm tra NF4 không hợp lệ.')
        torch.cuda.synchronize(0)
    except (ImportError, OSError, RuntimeError, ValueError):
        raise RuntimeError('Kernel CUDA NF4 của bitsandbytes không chạy được trên T4 Kaggle hiện tại.') from None


def runtime(local_root, *, training, provider='colab'):
    cloud_root = COLAB_ROOT.parent if provider == 'colab' else KAGGLE_ROOT
    if platform.system() != 'Linux' or sys.version_info < (3, 11) or not cloud_root.is_dir():
        raise RuntimeError('Dùng runtime Colab hoặc Kaggle T4 với Python từ 3.11.')
    import torch

    version = tuple(int(part) for part in torch.__version__.split('.')[:2])
    if version < (2, 6) or not torch.cuda.is_available() or not torch.version.cuda:
        raise RuntimeError('Cần NVIDIA CUDA với PyTorch từ 2.6 để lưu và khôi phục an toàn.')
    cuda = tuple(int(part) for part in torch.version.cuda.split('.')[:2])
    if not ((11, 8) <= cuda <= (12, 6) or cuda in {(12, 8), (12, 9), (13, 0)}):
        raise RuntimeError('CUDA không khớp wheel bitsandbytes 0.48.2.')
    gpu = torch.cuda.get_device_properties(0)
    if (gpu.major, gpu.minor) != (7, 5) or 'T4' not in gpu.name or torch.cuda.device_count() != 1:
        raise RuntimeError('Chọn một GPU Tesla T4 cho cấu hình thực nghiệm này.')
    free, total = torch.cuda.mem_get_info(0)
    mem = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, value = line.split(':', 1)
        if key in {'MemTotal', 'MemAvailable'}:
            mem[key] = int(value.split()[0]) * 1024
    disk = shutil.disk_usage(local_root)
    stats = {
        'gpu': gpu.name, 'compute_capability': f'{gpu.major}.{gpu.minor}', 'cuda': torch.version.cuda,
        'vram_free_gib': round(free / GIB, 2), 'vram_total_gib': round(total / GIB, 2),
        'ram_available_gib': round(mem['MemAvailable'] / GIB, 2), 'ram_total_gib': round(mem['MemTotal'] / GIB, 2),
        'disk_free_gib': round(disk.free / GIB, 2),
    }
    print(json.dumps(stats, ensure_ascii=False), flush=True)
    if free < (10 if training else 6) * GIB or mem['MemAvailable'] < 6 * GIB or disk.free < 18 * GIB:
        raise RuntimeError('Thiếu VRAM, RAM hoặc đĩa trống. Hãy dùng một phiên T4 sạch.')
    if provider == 'kaggle':
        check_kaggle_nf4(torch)
        stats['provider'] = provider
    return torch, stats


def load_tokenizer(cache):
    os.environ['HF_ENDPOINT'] = 'https://huggingface.co'
    os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
    from huggingface_hub.constants import ENDPOINT
    from transformers import AutoTokenizer

    if ENDPOINT != 'https://huggingface.co':
        raise RuntimeError('Runtime đã nạp Hugging Face endpoint khác. Hãy khởi động lại.')
    options = {'revision': MODEL_REVISION, 'trust_remote_code': False, 'token': False, 'cache_dir': str(cache)}
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, use_fast=True, **options)
    if not isinstance(tokenizer.chat_template, str) or not tokenizer.chat_template or tokenizer.pad_token_id is None:
        raise RuntimeError('Tokenizer chính thức thiếu chat template hoặc pad token.')
    return tokenizer, options


def run_environment(project, tokenizer, stats):
    packages = {
        name: importlib.metadata.version(name)
        for name in ('torch', 'numpy', 'transformers', 'accelerate', 'bitsandbytes', 'peft',
                     'tokenizers', 'huggingface-hub', 'safetensors')
    }
    if any(packages[name] != expected for name, expected in PINS.items()):
        raise ValueError('Các phụ thuộc runtime không khớp phiên bản đã ghim.')
    environment = {
        'packages': packages,
        'python': platform.python_version(),
        'gpu': stats['gpu'],
        'compute_capability': stats['compute_capability'],
        'cuda': stats['cuda'],
        'chat_template_sha256': digest_bytes(tokenizer.chat_template.encode()),
        'source_sha256': {name: digest_file(project / name) for name in ('train_sft.py', 'dataset.py', 'checkpoint.py')},
    }
    if stats.get('provider') == 'kaggle':
        environment['provider'] = 'kaggle'
    return environment


def quantized_base(torch, options):
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig

    quant = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID, **options, dtype=torch.float16, quantization_config=quant,
        use_safetensors=True, device_map={'': 0}, attn_implementation='sdpa',
    )
    actual_revision = getattr(model.config, '_commit_hash', None)
    if actual_revision is not None and actual_revision != MODEL_REVISION:
        raise RuntimeError('Revision mô hình đã nạp không khớp.')
    return model


def training_model(torch, options, plan, *, initial_adapter=None):
    from peft import (
        LoraConfig,
        PeftModel,
        TaskType,
        get_peft_model,
        get_peft_model_state_dict,
        prepare_model_for_kbit_training,
    )

    base = quantized_base(torch, options)
    base.config.use_cache = False
    base = prepare_model_for_kbit_training(
        base, use_gradient_checkpointing=True, gradient_checkpointing_kwargs={'use_reentrant': False},
    )
    if initial_adapter is None:
        model = get_peft_model(
            base,
            LoraConfig(
                r=plan['lora_rank'], lora_alpha=plan['lora_alpha'], lora_dropout=plan['lora_dropout'],
                target_modules=plan['target_modules'], task_type=TaskType.CAUSAL_LM, bias='none',
            ),
            revision=MODEL_REVISION,
        )
    else:
        from safetensors.torch import load_file

        model = PeftModel.from_pretrained(base, str(initial_adapter), is_trainable=True, local_files_only=True)
        config = model.peft_config['default']
        if (config.r, config.lora_alpha, config.lora_dropout, config.bias, config.task_type) != (
            plan['lora_rank'], plan['lora_alpha'], plan['lora_dropout'], 'none', TaskType.CAUSAL_LM,
        ):
            raise ValueError('Cấu hình LoRA của adapter bổ sung không khớp kế hoạch.')
        expected = load_file(str(initial_adapter / 'adapter_model.safetensors'), device='cpu')
        loaded = get_peft_model_state_dict(model)
        if not expected or expected.keys() != loaded.keys() or any(
            not torch.equal(weight, loaded[key].detach().cpu().to(weight.dtype)) for key, weight in expected.items()
        ):
            raise ValueError('PEFT không nạp đúng toàn bộ trọng số adapter đã xác minh.')
    trainable = [name for name, parameter in model.named_parameters() if parameter.requires_grad]
    if not trainable or any('.lora_' not in name for name in trainable):
        raise RuntimeError('Tham số huấn luyện không giới hạn trong LoRA.')
    return model


def collator(torch, pad):
    def batch(features):
        length = ((max(len(item['input_ids']) for item in features) + 7) // 8) * 8
        rows = {'input_ids': [], 'labels': [], 'attention_mask': []}
        for feature in features:
            tokens = feature['input_ids']
            blanks = length - len(tokens)
            rows['input_ids'].append(tokens + [pad] * blanks)
            rows['labels'].append(feature['labels'] + [IGNORE_INDEX] * blanks)
            rows['attention_mask'].append([1] * len(tokens) + [0] * blanks)
        return {key: torch.tensor(value, dtype=torch.long) for key, value in rows.items()}
    return batch


def epoch_boundary(state):
    return state.global_step >= state.max_steps or (
        state.epoch is not None and state.epoch >= 1 and math.isclose(state.epoch, round(state.epoch), abs_tol=1e-9)
    )


def early_stopping_step(log_history, plan):
    """Replay saved validations using the previous lowest loss as the reference."""
    patience = plan.get('early_stopping_patience')
    if patience is None:
        return None
    threshold = plan['early_stopping_threshold']
    best = plan.get('continuation_origin', {}).get('loss', math.inf)
    stalled = 0
    previous_step = 0
    for entry in log_history:
        if 'eval_loss' not in entry:
            continue
        loss, step = entry['eval_loss'], entry.get('step')
        if not math.isfinite(loss) or type(step) is not int or step <= previous_step:
            raise ValueError('Lịch sử validation không hợp lệ cho early stopping.')
        previous_step = step
        if loss < best - threshold:
            stalled = 0
        else:
            stalled += 1
            if stalled >= patience:
                return step
        best = min(best, loss)
    return None


def terminal_checkpoint(state, plan):
    if 'eval_steps' in plan and any(state.get(key) != plan[key] for key in ('max_steps', 'eval_steps', 'save_steps')):
        raise ValueError('Checkpoint không khớp lịch optimizer, validation và lưu của V2.1.')
    stopped = early_stopping_step(state.get('log_history', []), plan)
    step = state['global_step']
    if stopped is not None and stopped != step:
        raise ValueError('Checkpoint không khớp bước early stopping đã ghi.')
    return step == state['max_steps'] or stopped == step


def construct_trainer(torch, model, tokenizer, plan, work, train, validation, resume_state, on_checkpoint, *, pause_step=None):
    import numpy as np
    from transformers import Trainer, TrainerCallback, TrainingArguments
    from transformers.trainer import safe_globals

    resume_step = resume_state['global_step'] if resume_state else 0
    check_resume = resume_state is not None
    smoke = plan['scope'] == 'smoke'
    select_best = plan['evaluation'] == 'epoch-validation-best'
    eval_steps = plan.get('eval_steps')
    proof = {'restored_global_step': resume_step, 'verified_state': [], 'updates': []}

    def equivalent(expected, actual):
        if isinstance(expected, torch.Tensor):
            return isinstance(actual, torch.Tensor) and torch.equal(expected.cpu(), actual.detach().cpu())
        if isinstance(expected, np.ndarray):
            return isinstance(actual, np.ndarray) and np.array_equal(expected, actual)
        if isinstance(expected, dict):
            return (isinstance(actual, dict) and expected.keys() == actual.keys()
                    and all(equivalent(value, actual[key]) for key, value in expected.items()))
        if isinstance(expected, (list, tuple)):
            return (type(expected) is type(actual) and len(expected) == len(actual)
                    and all(equivalent(left, right) for left, right in zip(expected, actual)))
        return expected == actual

    def optimizer_step(optimizer):
        values = [state.get('step', 0) for state in optimizer.state_dict()['state'].values()]
        return max((int(item.item() if torch.is_tensor(item) else item) for item in values), default=0)

    def check_state(checkpoint, filename, actual, name):
        expected = torch.load(str(Path(checkpoint) / filename), map_location='cpu', weights_only=True)
        if not equivalent(expected, actual):
            raise RuntimeError(f'Trainer không khôi phục được {name} đúng với checkpoint.')
        if name not in proof['verified_state']:
            proof['verified_state'].append(name)

    class ResumeTrainer(Trainer):
        # These three hooks are exercised only by our pinned Transformers version.
        def _load_optimizer_and_scheduler(self, checkpoint):
            super()._load_optimizer_and_scheduler(checkpoint)
            if checkpoint is not None:
                if optimizer_step(self.optimizer) <= 0:
                    raise RuntimeError('Checkpoint không có bước optimizer thật.')
                check_state(checkpoint, 'optimizer.pt', self.optimizer.state_dict(), 'optimizer')
                check_state(checkpoint, 'scheduler.pt', self.lr_scheduler.state_dict(), 'scheduler')

        def _load_scaler(self, checkpoint):
            super()._load_scaler(checkpoint)
            if checkpoint is not None:
                check_state(checkpoint, 'scaler.pt', self.accelerator.scaler.state_dict(), 'scaler')

        def _load_rng_state(self, checkpoint):
            super()._load_rng_state(checkpoint)
            if checkpoint is not None:
                with safe_globals():
                    expected = torch.load(str(Path(checkpoint) / 'rng_state.pth'), map_location='cpu', weights_only=True)
                actual = {
                    'python': random.getstate(), 'numpy': np.random.get_state(),
                    'cpu': torch.random.get_rng_state(), 'cuda': torch.cuda.get_rng_state(),
                }
                if not equivalent(expected, actual):
                    raise RuntimeError('Trainer không khôi phục được RNG Python, NumPy, CPU và CUDA.')
                if 'rng' not in proof['verified_state']:
                    proof['verified_state'].append('rng')

    class CheckpointCallback(TrainerCallback):
        def __init__(self):
            self.before = None
            self.parameters = []

        def on_train_begin(self, args, state, control, **_):
            if check_resume and (state.global_step, state.max_steps) != (resume_step, resume_state['max_steps']):
                raise RuntimeError('Trainer đã đổi global_step hoặc số bước của lịch huấn luyện.')
            if eval_steps is not None and (state.max_steps, state.eval_steps, state.save_steps) != (
                plan['max_steps'], eval_steps, plan['save_steps'],
            ):
                raise RuntimeError('Trainer không khớp lịch optimizer, validation và lưu của V2.1.')

        def on_pre_optimizer_step(self, args, state, control, optimizer, lr_scheduler, **_):
            if check_resume and 'first_update_from_step' not in proof:
                if set(proof['verified_state']) != {'optimizer', 'scheduler', 'scaler', 'rng'}:
                    raise RuntimeError('Chưa xác minh đủ optimizer, scheduler, scaler và RNG trước bước cập nhật.')
                if state.global_step != resume_step:
                    raise RuntimeError('Lượt resume chuẩn bị cập nhật từ sai global_step.')
                proof['first_update_from_step'] = state.global_step
                proof['resumed_optimizer_step'] = optimizer_step(optimizer)
                proof['resumed_scheduler_step'] = lr_scheduler.last_epoch
            if smoke:
                self.before = optimizer_step(optimizer), lr_scheduler.last_epoch
                self.parameters = []
                for name, parameter in model.named_parameters():
                    if '.lora_B.' in name and parameter.grad is not None and bool(torch.count_nonzero(parameter.grad)):
                        self.parameters.append((parameter, parameter.detach().clone()))
                        if len(self.parameters) == 3:
                            break

        def on_step_end(self, args, state, control, optimizer, lr_scheduler, **_):
            if smoke:
                after = optimizer_step(optimizer), lr_scheduler.last_epoch
                if (
                    trainer.accelerator.optimizer_step_was_skipped or self.before is None
                    or after != tuple(value + 1 for value in self.before)
                    or not any(not torch.equal(parameter.detach(), prior) for parameter, prior in self.parameters)
                ):
                    raise RuntimeError('Smoke chưa cập nhật LoRA thật ở bước này. Kiểm tra overflow float16 và dữ liệu.')
                proof['updates'].append({
                    'global_step': state.global_step, 'optimizer_step': after[0], 'scheduler_step': after[1],
                })
                self.parameters = []
                if not check_resume and state.global_step == 1:
                    control.should_save = True
                    control.should_training_stop = True
            if select_best and eval_steps is None and epoch_boundary(state):
                control.should_evaluate = True
                control.should_save = True
            if pause_step == state.global_step and state.global_step < state.max_steps:
                control.should_save = True
                control.should_training_stop = True
            return control

        def on_evaluate(self, args, state, control, metrics, **_):
            if select_best and not math.isfinite(float(metrics['eval_loss'])):
                raise RuntimeError('Validation loss không hữu hạn.')
            if early_stopping_step(state.log_history, plan) == state.global_step:
                control.should_training_stop = True
                control.should_save = True
            return control

        def on_save(self, args, state, control, **_):
            candidate = state.best_metric if select_best and state.best_global_step == state.global_step else None
            on_checkpoint(Path(args.output_dir) / f'checkpoint-{state.global_step}', candidate)
            return control

    training_args = TrainingArguments(
        output_dir=str(work), max_steps=plan['max_steps'], num_train_epochs=plan['epochs'],
        per_device_train_batch_size=plan['micro_batch_size'], per_device_eval_batch_size=1,
        gradient_accumulation_steps=plan['gradient_accumulation_steps'],
        gradient_checkpointing=plan['gradient_checkpointing'],
        gradient_checkpointing_kwargs={'use_reentrant': False},
        learning_rate=plan['learning_rate'], lr_scheduler_type=plan['scheduler'],
        warmup_steps=plan['warmup_steps'], warmup_ratio=plan.get('warmup_ratio', 0.0),
        optim=plan['optimizer'], max_grad_norm=plan['max_grad_norm'],
        fp16=True, bf16=False, seed=plan['seed'], data_seed=plan['seed'],
        dataloader_num_workers=0, dataloader_drop_last=False, remove_unused_columns=False,
        save_strategy='steps', save_steps=plan['save_steps'], save_total_limit=2,
        save_safetensors=True, save_only_model=False, ignore_data_skip=False,
        eval_strategy='steps' if eval_steps is not None else ('no' if smoke or select_best else 'epoch'),
        eval_steps=eval_steps, prediction_loss_only=True,
        metric_for_best_model='eval_loss' if select_best else None, greater_is_better=False if select_best else None,
        logging_steps=1 if smoke else 10, logging_nan_inf_filter=False,
        push_to_hub=False, report_to=[], label_names=['labels'],
    )
    trainer = ResumeTrainer(
        model=model, args=training_args, data_collator=collator(torch, tokenizer.pad_token_id),
        train_dataset=train, eval_dataset=validation, processing_class=tokenizer, callbacks=[CheckpointCallback()],
    )
    if trainer.args.world_size != 1 or trainer.accelerator.scaler is None:
        raise RuntimeError('Cần một tiến trình và GradScaler float16.')
    scale = trainer.accelerator.scaler.state_dict()
    if not scale:
        raise RuntimeError('GradScaler float16 chưa được bật.')
    scale['scale'] = plan['initial_loss_scale']
    trainer.accelerator.scaler.load_state_dict(scale)
    return trainer, proof


def adapter_files(directory):
    allowed = {
        'adapter_config.json', 'adapter_model.safetensors', 'tokenizer.json', 'tokenizer_config.json',
        'special_tokens_map.json', 'vocab.json', 'merges.txt', 'chat_template.jinja', 'added_tokens.json',
    }
    names = {path.name for path in directory.iterdir() if path.name in allowed}
    if not {'adapter_model.safetensors', 'adapter_config.json', 'tokenizer_config.json', 'tokenizer.json'} <= names:
        raise RuntimeError('Thiếu adapter safetensors hoặc tokenizer đã lưu.')
    return {name: digest_file(required_file(directory, name, 512 * 1024 * 1024)) for name in sorted(names)}


def publish_adapter(local, destination, identity, step, *, validation_loss=None):
    if destination.exists() or destination.is_symlink():
        raise ValueError('Lượt này đã có adapter cuối. Hãy dùng thư mục lượt khác.')
    if local.is_symlink():
        raise ValueError('Thư mục adapter nguồn không hợp lệ.')
    files = adapter_files(local)
    with tempfile.TemporaryDirectory(prefix='.adapter-', dir=destination.parent) as staging:
        folder = Path(staging)
        for name, digest in files.items():
            shutil.copyfile(local / name, folder / name)
            if digest_file(folder / name) != digest:
                raise RuntimeError('Bản sao adapter không khớp SHA-256.')
        manifest = {'schema_version': METADATA_VERSION, 'identity': identity, 'global_step': step, 'files': files}
        if validation_loss is not None:
            manifest['selection'] = {'metric': 'eval_loss', 'value': validation_loss}
        json_file(folder / 'training-manifest.json', manifest)
        if destination.exists() or destination.is_symlink():
            raise ValueError('Đã có adapter cùng tên khi chuẩn bị lưu.')
        folder.rename(destination)


def export_adapter(model, tokenizer, destination, scratch, identity, step):
    with tempfile.TemporaryDirectory(prefix='adapter-', dir=scratch) as temporary:
        local = Path(temporary)
        model.save_pretrained(local, safe_serialization=True)
        tokenizer.save_pretrained(local)
        publish_adapter(local, destination, identity, step)
    print('Adapter LoRA:', destination, flush=True)


def load_adapter(directory, target):
    if directory.is_symlink():
        raise ValueError('Không dùng liên kết tượng trưng cho adapter.')
    source_manifest = required_file(directory, 'training-manifest.json', 128 * 1024)
    manifest = json.loads(source_manifest.read_text(encoding='utf-8'))
    identity = manifest['identity']
    if (manifest['schema_version'], identity['model_id'], identity['model_revision']) != (
        METADATA_VERSION, MODEL_ID, MODEL_REVISION,
    ):
        raise ValueError('Adapter không thuộc đúng mô hình và revision đã ghim.')
    if type(manifest['global_step']) is not int or manifest['global_step'] <= 0:
        raise ValueError('Adapter chưa hoàn thành lượt huấn luyện.')
    files = adapter_files(directory)
    if manifest['files'] != files:
        raise ValueError('SHA-256 adapter hoặc tokenizer không khớp manifest.')
    config = json.loads((directory / 'adapter_config.json').read_text(encoding='utf-8'))
    if (config['base_model_name_or_path'], config.get('revision'), config['peft_type']) != (
        MODEL_ID, MODEL_REVISION, 'LORA',
    ):
        raise ValueError('PEFT adapter không khớp base, revision hoặc loại LoRA.')
    for name, digest in files.items():
        shutil.copyfile(directory / name, target / name)
        if digest_file(target / name) != digest:
            raise RuntimeError('Bản sao adapter cục bộ không khớp SHA-256.')
    return manifest


def continuation_origin(value):
    loss = value.get('loss')
    if (value.get('run_id') != CONTINUATION_SOURCE_RUN or value.get('step') != CONTINUATION_SOURCE_STEP
            or type(loss) not in (int, float) or not math.isfinite(loss)
            or f'{loss:.6f}' != f'{CONTINUATION_LOSS_LIMIT:.6f}'
            or any(not re.fullmatch(r'[0-9a-f]{64}', str(value.get(name)))
                   for name in ('manifest_sha256', 'adapter_sha256'))):
        raise ValueError('Adapter nguồn phải là step 400, validation loss 0.469063 của đúng lượt V2.1 đã hoàn tất.')
    return value


def load_continuation_adapter(run, target, data_fingerprint, plan, environment):
    source = run / 'adapter'
    manifest = load_adapter(source, target)
    identity = manifest['identity']
    selection = manifest.get('selection', {})
    origin = continuation_origin({
        'run_id': identity['training']['run_id'], 'step': manifest['global_step'], 'loss': selection.get('value'),
        'manifest_sha256': digest_file(source / 'training-manifest.json'),
        'adapter_sha256': manifest['files']['adapter_model.safetensors'],
    })
    parent = identity['training']
    old_environment = identity['environment']
    settings = ('pilot_manifest_sha256', 'assistant_labeling', 'max_length', 'quant_type', 'double_quant',
                'compute_dtype', 'fp16', 'bf16', 'micro_batch_size', 'lora_rank', 'lora_alpha', 'lora_dropout')
    if (selection.get('metric') != 'eval_loss' or identity['dataset_fingerprint'] != data_fingerprint
            or parent['workflow_version'] != V21_WORKFLOW_VERSION or parent['scope'] != 'full'
            or any(parent.get(key) != plan[key] for key in settings)
            or old_environment.get('provider') != 'kaggle'
            or old_environment['chat_template_sha256'] != environment['chat_template_sha256']
            or old_environment['source_sha256']['train_sft.py'] != CONTINUATION_SOURCE_TRAINER_SHA256
            or old_environment['source_sha256']['dataset.py'] != environment['source_sha256']['dataset.py']
            or any(old_environment['packages'].get(name) != environment['packages'][name]
                   for name in (*PINS, 'tokenizers', 'torch'))):
        raise ValueError('Adapter nguồn có dataset, tokenizer hoặc cách tính validation loss khác lượt hiện tại.')
    for path in (run / 'reports').glob('*.json'):
        report = json.loads(required_file(path.parent, path.name, 512 * 1024).read_text(encoding='utf-8'))
        if (report.get('identity') == identity and report.get('status') == 'completed'
                and report.get('selected_adapter') == {'step': origin['step'], 'loss': origin['loss']}):
            return origin
    raise ValueError('Không tìm thấy báo cáo đã hoàn thành chọn adapter step 400 của lượt gốc.')


def restore_continuation_source(reference, scratch, target, data_fingerprint, plan, environment):
    from kaggle_storage import KaggleRunStore

    options = {'run_id': CONTINUATION_SOURCE_RUN} if reference == 'auto' else {}
    store = KaggleRunStore.from_secret(reference, scratch, **options)
    with tempfile.TemporaryDirectory(prefix='continuation-source-', dir=scratch) as temporary:
        source = Path(temporary) / CONTINUATION_SOURCE_RUN
        store.prepare(source, mode='EVALUATE_ONLY')
        return load_continuation_adapter(source, target, data_fingerprint, plan, environment)


def beats_continuation_source(loss, origin):
    return origin is None or loss < min(origin['loss'], CONTINUATION_LOSS_LIMIT)


def publish_best_candidate(local_checkpoint, drive_run, scratch, identity, validation_loss):
    step = int(local_checkpoint.name.split('-')[-1])
    snapshots = scoped_directory(drive_run / 'validation-adapters', drive_run)
    destination = snapshots / local_checkpoint.name
    if not destination.exists():
        publish_adapter(local_checkpoint, destination, identity, step, validation_loss=validation_loss)
        return
    # A runtime can end after publishing the candidate and before committing the rolling checkpoint.
    with tempfile.TemporaryDirectory(prefix='validation-replay-', dir=scratch) as temporary:
        saved = load_adapter(destination, Path(temporary))
        if (saved['identity'] != identity or saved['global_step'] != step
                or saved.get('selection') != {'metric': 'eval_loss', 'value': validation_loss}
                or saved['files'] != adapter_files(local_checkpoint)):
            raise ValueError('Adapter validation đã có nhưng không khớp khi chạy lại cùng bước.')


def promote_best_candidate(state, drive_run, scratch, identity, final_step):
    step = state.get('best_global_step')
    loss = state.get('best_metric')
    if type(step) is not int or not 0 < step <= final_step or type(loss) not in (float, int) or not math.isfinite(loss):
        raise ValueError('Checkpoint cuối thiếu kết quả validation dùng để chọn adapter.')
    source = drive_run / 'validation-adapters' / f'checkpoint-{step}'
    with tempfile.TemporaryDirectory(prefix='validation-promote-', dir=scratch) as temporary:
        local = Path(temporary)
        best = load_adapter(source, local)
        if (best['identity'], best['global_step'], best.get('selection')) != (
            identity, step, {'metric': 'eval_loss', 'value': loss},
        ):
            raise ValueError('Adapter đã chọn không khớp bước và loss validation trong checkpoint cuối.')
        publish_adapter(local, drive_run / 'adapter', identity, step, validation_loss=loss)
    return {'step': step, 'loss': loss}


def checked_checkpoint_step(checkpoints, state_path, requested=None):
    if requested is None and state_path is None:
        return
    if state_path is not None:
        state = json.loads(state_path.read_text(encoding='utf-8'))
        step = state.get('global_step')
        planned = state.get('max_steps')
        if type(step) is not int or type(planned) is not int or not 0 < step <= planned:
            raise ValueError('Checkpoint không có global_step và lịch huấn luyện hợp lệ.')
    else:
        step = requested
    if checkpoints.is_dir():
        for item in checkpoints.iterdir():
            match = re.fullmatch(r'checkpoint-([1-9]\d*)', item.name)
            if match and int(match[1]) > step:
                raise ValueError(
                    'Đã có thư mục checkpoint bước mới hơn. Hãy cất riêng thư mục xung đột trên Drive '
                    'hoặc chọn checkpoint mới nhất trước khi resume.'
                )
    return state if state_path is not None else None


def restore_training_checkpoint(checkpoints, target, identity, requested):
    from checkpoint import CheckpointError, restore_checkpoint

    try:
        return restore_checkpoint(checkpoints, target, identity, step=requested, min_free_bytes=GIB), identity
    except CheckpointError as error:
        if identity['training']['workflow_version'] != WORKFLOW_VERSION or str(error) != (
            'Checkpoint không tương thích với model, dataset, huấn luyện hoặc môi trường.'
        ):
            raise
    # Only the audited pre-V2 trainer hash may differ. Preserve the original run identity.
    environment = identity['environment']
    source_hashes = {**environment['source_sha256'], 'train_sft.py': V1_TRAINER_SHA256}
    legacy = {**identity, 'environment': {**environment, 'source_sha256': source_hashes}}
    return restore_checkpoint(checkpoints, target, legacy, step=requested, min_free_bytes=GIB), legacy


def validation_history(state):
    return [
        {'step': item['step'], 'epoch': item.get('epoch'), 'loss': item['eval_loss']}
        for item in state.get('log_history', []) if 'eval_loss' in item
    ]


def write_training_report(drive_run, report, store):
    directory = scoped_directory(drive_run / 'reports', drive_run)
    if report['status'] == 'completed' and 'continuation_origin' in report['identity']['training']:
        filename = CONTINUATION_REPORT
    else:
        filename = f"{report['mode'].lower()}-{report['global_step']}-{uuid.uuid4().hex[:8]}.json"
    json_file(directory / filename, report)
    if store is not None:
        store.publish(drive_run)
    print('Kết quả kỹ thuật:', directory / filename, flush=True)


def finalize_completed_kaggle(args, project, scratch, run, data, plan, store):
    """Promote the saved validation adapter without loading a model or a Trainer."""
    from checkpoint import MANIFEST, MAX_METADATA_BYTES, verify_checkpoint

    started = datetime.now(UTC)
    checkpoints = run / 'checkpoints'
    checked_checkpoint_step(checkpoints, None, args.resume_step)
    checkpoint = checkpoints / f'checkpoint-{args.resume_step}'
    manifest = required_file(checkpoint, MANIFEST, MAX_METADATA_BYTES)
    identity = json.loads(manifest.read_text(encoding='utf-8'))['identity']
    executing = {name: digest_file(project / name) for name in ('train_sft.py', 'dataset.py', 'checkpoint.py')}
    saved = identity['environment']['source_sha256']
    data_fingerprint = digest_bytes(json_bytes(data.manifest))
    allowed_trainer_hashes = {executing['train_sft.py']}
    if plan['workflow_version'] == V2_WORKFLOW_VERSION:
        allowed_trainer_hashes.add(KAGGLE_PRE_FINALIZE_TRAINER_SHA256)
    if (plan['workflow_version'] not in {V2_WORKFLOW_VERSION, V21_WORKFLOW_VERSION}
            or plan['evaluation'] != 'epoch-validation-best'
            or identity['model_id'] != MODEL_ID or identity['model_revision'] != MODEL_REVISION
            or identity['training'] != plan or identity['dataset_fingerprint'] != data_fingerprint
            or identity['environment'].get('provider') != 'kaggle'
            or saved.get('train_sft.py') not in allowed_trainer_hashes
            or any(saved.get(name) != executing[name] for name in ('dataset.py', 'checkpoint.py'))):
        raise ValueError('Checkpoint hoàn tất không khớp mã lượt, model, dataset, cấu hình hoặc mã nguồn đã xác minh.')

    verified = verify_checkpoint(checkpoint, identity)
    state = checked_checkpoint_step(checkpoints, checkpoint / 'trainer_state.json')
    step = state['global_step']
    if not step == verified['step'] == args.resume_step or not terminal_checkpoint(state, plan):
        raise ValueError('FINALIZE_ONLY chỉ nhận checkpoint ở bước cuối đã hoàn thành. Không bắt đầu huấn luyện.')

    history = validation_history(state)
    selection = promote_best_candidate(state, run, scratch, identity, step)
    losses = [item['train_loss'] for item in state.get('log_history', [])
              if 'train_loss' in item and item.get('step') == step
              and type(item['train_loss']) in (int, float) and math.isfinite(item['train_loss'])]
    report = {
        'schema_version': METADATA_VERSION, 'identity': identity, 'dataset': data.manifest, 'mode': args.mode,
        'status': 'completed', 'started_at_utc': started.isoformat(),
        'finished_at_utc': datetime.now(UTC).isoformat(), 'planned_steps': state['max_steps'], 'global_step': step,
        'training_loss': losses[-1] if losses else None, 'validation_loss': selection['loss'],
        'peak_vram_mib': None, 'saved_checkpoint_steps': [],
        'resume_proof': {'finalized_without_optimizer_update': True, 'updates': [], 'restored_global_step': step},
        'runtime': {'provider': 'kaggle', 'finalize_only': True}, 'token_preflight': None,
        'validation_history': history, 'selected_adapter': selection, 'executing_source_sha256': executing,
    }
    if step < state['max_steps']:
        report['stop_reason'] = 'early_stopping'
    write_training_report(run, report, store)


def fit(args, project, scratch, drive_run, data, plan, torch, stats, *, store=None):
    from checkpoint import publish_checkpoint, verify_checkpoint

    data_manifest = data.manifest
    select_best = plan['evaluation'] == 'epoch-validation-best'
    pause_step = args.pause_at_step
    require_v2_run_id(plan, args.run_id)
    if (args.continue_best and args.mode == 'RESUME'
            and (drive_run / 'reports' / CONTINUATION_REPORT).is_file()):
        print('Lượt bổ sung đã hoàn tất. Xem báo cáo để biết adapter có được giữ hay không.', flush=True)
        return
    if pause_step is not None:
        estimated_steps = plan['max_steps']
        if estimated_steps < 0:
            estimated_steps = math.ceil(len(data.train) / plan['gradient_accumulation_steps']) * plan['epochs']
        if not select_best or pause_step >= estimated_steps:
            raise ValueError('Bước tạm dừng phải nhỏ hơn bước cuối của lịch FULL V2.')
    cache = scoped_directory(scratch / 'hf-cache', scratch)
    tokenizer, hub_options = load_tokenizer(cache)
    from transformers import set_seed

    encoded_train, encoded_validation, token_audit = preflight_tokens(tokenizer, data, plan['max_length'])
    print(json.dumps({'data_mode': plan['data_mode'], 'token_preflight': token_audit}, ensure_ascii=False), flush=True)
    environment = run_environment(project, tokenizer, stats)
    session = Path(tempfile.mkdtemp(prefix=f'{args.run_id}-', dir=scoped_directory(scratch / 'sessions', scratch)))
    data_fingerprint = digest_bytes(json_bytes(data_manifest))
    origin = initial_adapter = None
    if args.continue_best:
        if args.mode == 'NEW_RUN':
            initial_adapter = scoped_directory(session / 'source-adapter', session)
            origin = restore_continuation_source(args.source_checkpoint_dataset or 'auto', scratch, initial_adapter,
                                                 data_fingerprint, plan, environment)
        else:
            raw = required_file(drive_run, CONTINUATION_SOURCE_FILE, 4096).read_text(encoding='utf-8')
            origin = continuation_origin(json.loads(raw))
        plan = {**plan, 'continuation_origin': origin}
    identity = {
        'model_id': MODEL_ID, 'model_revision': MODEL_REVISION, 'dataset_fingerprint': data_fingerprint,
        'training': plan, 'environment': environment,
    }
    checkpoints = drive_run / 'checkpoints'
    resume_path = None
    resume_state = None
    if args.mode == 'RESUME':
        if (drive_run / 'adapter').exists():
            raise ValueError('Lượt đã có adapter cuối. Dùng EVALUATE_ONLY hoặc tạo lượt mới.')
        checked_checkpoint_step(checkpoints, None, args.resume_step)
        resume_path, identity = restore_training_checkpoint(
            checkpoints, scoped_directory(session / 'restore', session), identity,
            args.resume_step,
        )
        resume_state = checked_checkpoint_step(checkpoints, resume_path / 'trainer_state.json')
        if pause_step is not None and not resume_state['global_step'] < pause_step < resume_state['max_steps']:
            raise ValueError('Chọn bước tạm dừng sau bước đã lưu và trước bước cuối.')
        if plan['scope'] == 'smoke' and (
            resume_state['max_steps'] != SMOKE_STEPS or resume_state['global_step'] not in (1, SMOKE_STEPS)
        ):
            raise ValueError('Resume smoke cần checkpoint bước 1 hoặc bước cuối của lịch hai bước.')
    finalizing = resume_state is not None and terminal_checkpoint(resume_state, plan)
    if origin is not None and resume_state is not None and not finalizing and store is not None:
        # Verify version writes with the already verified child snapshot before its next optimizer step.
        store.publish(drive_run)
    print(f"Dữ liệu {plan['source']}: train={len(encoded_train)}, validation={len(encoded_validation)}", flush=True)
    if args.mode == 'NEW_RUN':
        drive_run.mkdir(exist_ok=False)
        if origin is not None:
            json_file(drive_run / CONTINUATION_SOURCE_FILE, origin)
    checkpoints = scoped_directory(checkpoints, drive_run)

    saved_checkpoints = []

    def publish(directory, candidate_loss):
        if candidate_loss is not None and beats_continuation_source(candidate_loss, origin):
            publish_best_candidate(directory, drive_run, session, identity, candidate_loss)
        saved = publish_checkpoint(directory, checkpoints, identity, keep=2, min_free_bytes=GIB)
        manifest = verify_checkpoint(saved, identity)
        saved_checkpoints.append(manifest['step'])
        print('Checkpoint đã xác minh:', saved, flush=True)
        if store is not None:
            store.publish(drive_run)

    set_seed(plan['seed'])
    torch.cuda.reset_peak_memory_stats(0)
    started = datetime.now(UTC)
    try:
        if finalizing and origin is not None:
            trainer = None
            proof = {'restored_global_step': resume_state['global_step'], 'verified_state': [], 'updates': []}
        else:
            if origin is not None and resume_path is not None:
                initial_adapter = resume_path
            model = training_model(torch, hub_options, plan, initial_adapter=initial_adapter)
            trainer, proof = construct_trainer(
                torch, model, tokenizer, plan, session / 'trainer',
                encoded_train, encoded_validation, resume_state, publish, pause_step=pause_step,
            )
        smoke_pause = plan['scope'] == 'smoke' and args.mode == 'NEW_RUN'
        if finalizing:
            if trainer is not None:
                trainer._load_from_checkpoint(str(resume_path))
            global_step, planned_steps = resume_state['global_step'], resume_state['max_steps']
            stopped = early_stopping_step(resume_state.get('log_history', []), plan)
            training_loss = None
            proof['finalized_without_optimizer_update'] = True
        else:
            result = trainer.train(resume_from_checkpoint=str(resume_path) if resume_path else None)
            global_step, planned_steps, training_loss = result.global_step, trainer.state.max_steps, result.training_loss
            stopped = early_stopping_step(trainer.state.log_history, plan)
            expected_finish = 1 if smoke_pause else (stopped or pause_step or planned_steps)
            if (
                global_step != expected_finish or expected_finish <= 0
                or (plan['scope'] == 'smoke' and planned_steps != SMOKE_STEPS)
            ):
                raise RuntimeError('Lượt huấn luyện dừng ở sai bước so với lịch đã xác nhận.')
            if not math.isfinite(float(training_loss)):
                raise RuntimeError('Training loss không hữu hạn.')
            if expected_finish not in saved_checkpoints:
                raise RuntimeError('Trainer chưa lưu và xác minh checkpoint cuối của giai đoạn.')
            if plan['scope'] == 'smoke' and proof['updates'] != [{
                'global_step': expected_finish, 'optimizer_step': expected_finish, 'scheduler_step': expected_finish,
            }]:
                raise RuntimeError('Không xác minh được bước cập nhật thực tế của smoke.')
        pause = smoke_pause or (pause_step is not None and stopped is None)
        selection = None
        history = []
        validation_loss = None
        if select_best:
            completed_state = resume_state if finalizing else asdict(trainer.state)
            history = validation_history(completed_state)
            if not pause:
                validation_loss = completed_state.get('best_metric')
                if type(validation_loss) not in (float, int) or not math.isfinite(validation_loss):
                    raise ValueError('Checkpoint cuối thiếu validation loss tốt nhất hợp lệ.')
                if beats_continuation_source(validation_loss, origin):
                    selection = promote_best_candidate(completed_state, drive_run, session, identity, global_step)
                    print(f"Adapter LoRA chọn theo validation: bước {selection['step']}, loss={validation_loss:.6f}", flush=True)
                else:
                    print(f'Loss tốt nhất {validation_loss:.6f} chưa vượt adapter nguồn. Dùng tiếp adapter step 400.', flush=True)
        elif not pause:
            validation_loss = trainer.evaluate()['eval_loss']
            if not math.isfinite(float(validation_loss)):
                raise RuntimeError('Validation loss không hữu hạn.')
            export_adapter(model, tokenizer, drive_run / 'adapter', session, identity, global_step)
    except torch.cuda.OutOfMemoryError:
        raise RuntimeError(
            'CUDA thiếu VRAM. Dùng T4 sạch, kiểm tra checkpoint đã lưu hoặc tạo lượt mới với 1536/1024 token.'
        ) from None

    report = {
        'schema_version': METADATA_VERSION, 'identity': identity, 'dataset': data_manifest, 'mode': args.mode,
        'status': 'waiting_for_resume' if pause else 'completed',
        'started_at_utc': started.isoformat(),
        'finished_at_utc': datetime.now(UTC).isoformat(), 'planned_steps': planned_steps,
        'global_step': global_step, 'training_loss': training_loss,
        'validation_loss': validation_loss,
        'peak_vram_mib': round(torch.cuda.max_memory_allocated(0) / 2**20, 3),
        'saved_checkpoint_steps': saved_checkpoints, 'resume_proof': proof, 'runtime': stats, 'token_preflight': token_audit,
    }
    if select_best:
        report.update({'validation_history': history, 'selected_adapter': selection})
    if origin is not None and not pause:
        report['retained_adapter'] = selection is not None
    if stopped is not None and global_step < planned_steps:
        report['stop_reason'] = 'early_stopping'
    if identity['environment'] != environment:
        report['executing_source_sha256'] = environment['source_sha256']
    write_training_report(drive_run, report, store)


def require_v2_run_id(plan, run_id):
    if plan['workflow_version'] == V2_WORKFLOW_VERSION and run_id == V1_RUN_ID:
        raise ValueError('Mã lượt V1 chỉ dành cho adapter V1. Dùng mã mới khi tạo lượt V2.')
    if plan['workflow_version'] == V21_WORKFLOW_VERSION and not run_id.startswith('kaggle-v21-'):
        raise ValueError('V2.1 cần mã lượt Kaggle mới có tiền tố kaggle-v21-.')


def run_eval(args, project, scratch, drive_run, torch, stats):
    from benchmark import load_cases
    from evaluate import compare_runs, generate_runs

    if (drive_run / 'adapter').is_symlink() or not (drive_run / 'adapter').is_dir():
        raise ValueError('Không có adapter cuối của lượt được chọn.')
    eval_id = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    evaluation_dir = scoped_directory(drive_run / 'evaluation', drive_run) / eval_id
    cache = scoped_directory(scratch / 'hf-cache', scratch)
    tokenizer, hub_options = load_tokenizer(cache)
    from peft import PeftModel

    environment = run_environment(project, tokenizer, stats)
    case_path = required_file(project, 'benchmark.vi.jsonl', 512 * 1024)
    cases = load_cases(case_path)
    with tempfile.TemporaryDirectory(prefix='eval-adapter-', dir=scratch) as temporary:
        local_adapter = Path(temporary)
        manifest = load_adapter(drive_run / 'adapter', local_adapter)
        if manifest['identity']['training']['run_id'] != args.run_id:
            raise ValueError('Adapter thuộc mã lượt khác.')
        if manifest['identity']['environment']['chat_template_sha256'] != environment['chat_template_sha256']:
            raise ValueError('Chat template đánh giá khác lúc huấn luyện.')
        try:
            base = quantized_base(torch, hub_options)
            base.eval()
            model_fn = {'device': 'cuda:0', 'max_new_tokens': args.eval_max_new_tokens}
            base_rows = generate_runs(base, tokenizer, cases, variant='base', **model_fn)
            tuned = PeftModel.from_pretrained(base, local_adapter, is_trainable=False, token=False)
            tuned.eval()
            tuned_rows = generate_runs(tuned, tokenizer, cases, variant='fine_tuned', **model_fn)
            comparison = compare_runs(cases, base_rows, tuned_rows)
        except torch.cuda.OutOfMemoryError:
            raise RuntimeError('CUDA thiếu VRAM khi đánh giá. Dùng runtime T4 sạch hoặc chọn giới hạn 384 token cho cả hai.') from None

    evaluation_dir.mkdir(exist_ok=False)
    result_files = {}
    for name, rows in (('base.jsonl', base_rows), ('fine_tuned.jsonl', tuned_rows)):
        payload = b''.join(json_bytes(row) + b'\n' for row in rows)
        with (evaluation_dir / name).open('xb') as output:
            output.write(payload)
        result_files[name] = digest_bytes(payload)
    json_file(evaluation_dir / 'manifest.json', {
        'schema_version': METADATA_VERSION, 'evaluation_id': eval_id,
        'model_id': MODEL_ID, 'model_revision': MODEL_REVISION, 'adapter_identity': manifest['identity'],
        'adapter_files': manifest['files'], 'benchmark_sha256': digest_file(case_path),
        'run_files': result_files, 'environment': environment, 'comparison': comparison,
        'evaluation_source_sha256': {name: digest_file(project / name) for name in ('evaluate.py', 'benchmark.py')},
    })
    print('So sánh đánh giá:', evaluation_dir, flush=True)


def evaluation_pass(directory, cases, variant, path, model_options, *, model=None, tokenizer=None, on_record=None):
    from evaluate import benchmark_input_sha256, evaluation_config, generate_runs

    destination = directory / path
    rows = []
    if destination.exists() or destination.is_symlink():
        payload = required_file(directory, path, 4 * 1024 * 1024).read_text(encoding='utf-8')
        rows = [json.loads(line, object_pairs_hook=unique_object, parse_constant=invalid_constant)
                for line in payload.splitlines()]
    expected_config = evaluation_config(model_options['max_new_tokens'])
    case_hash = benchmark_input_sha256(cases)
    recorded = set()
    for row in rows:
        if type(row) is not dict:
            raise ValueError(f'File đánh giá {path} chứa dòng JSON không hợp lệ.')
        key = row.get('case_id')
        if (key not in cases or key in recorded or row.get('variant') != variant
                or row.get('generation_config') != expected_config or row.get('benchmark_input_sha256') != case_hash):
            raise ValueError(f'File đánh giá {path} chứa ca hoặc cấu hình không khớp.')
        recorded.add(key)
    remaining = [key for key in cases if key not in recorded]
    if model is None or not remaining:
        return rows, remaining

    def persist(row):
        rows.append(row)
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.eval-', delete=False) as pending:
            temp = Path(pending.name)
            try:
                for entry in rows:
                    pending.write(json_bytes(entry) + b'\n')
                pending.close()
                temp.replace(destination)
            finally:
                temp.unlink(missing_ok=True)
        if on_record is not None:
            on_record()

    generate_runs(model, tokenizer, cases, variant=variant, case_ids=remaining, on_row=persist, **model_options)
    return rows, []


def kaggle_evaluation_adapter(source, expected_run_id, work):
    """Use a mounted adapter directory or an adapter from a verified mounted run snapshot."""
    from kaggle_storage import BUNDLE, INDEX, INDEX_LIMIT, read_index, unpack_bundle

    attachment = kaggle_attachment(Path(source))
    if (attachment / 'adapter').exists():
        return kaggle_attachment(attachment / 'adapter')
    index_path = attachment / INDEX
    if not (index_path.exists() or index_path.is_symlink()):
        return attachment
    index = read_index(required_file(attachment, INDEX, INDEX_LIMIT).read_bytes(), expected_run_id)
    if index['state'] != 'complete' or 'adapter/training-manifest.json' not in index['files']:
        raise ValueError('Snapshot Kaggle chưa có adapter cuối đã xuất.')
    work.mkdir()
    unpack_bundle(required_file(attachment, BUNDLE, index['bundle']['size']), work, index)
    return work / 'adapter'


def run_v2_eval(args, project, scratch, drive_run, datasets, torch, stats, *, store=None):
    from benchmark import load_cases
    from evaluate import (
        V2_VARIANTS,
        V21_VARIANTS,
        compare_regression_runs,
        compare_v2_runs,
        compare_v21_runs,
        load_v2_cases,
    )
    from peft import PeftModel

    cache = scoped_directory(scratch / 'hf-cache', scratch)
    tokenizer, hub_options = load_tokenizer(cache)
    environment = run_environment(project, tokenizer, stats)
    with tempfile.TemporaryDirectory(prefix='paired-evaluation-', dir=scratch) as temporary:
        work = Path(temporary)
        data_root = work / 'dataset'
        data_root.mkdir()
        package = pilot_input_manifest(args, datasets, scratch, data_root, evaluation=True)
        if package.get('schema_version') != 2:
            raise ValueError('Đánh giá nhiều phiên bản cần ZIP pilot với evaluation.jsonl.')
        is_v21 = package.get('dataset') == V21_DATASET_TAG
        if is_v21 and args.runtime != 'kaggle':
            raise ValueError('Đánh giá V2.1 cần các adapter lịch sử được gắn trên Kaggle.')
        variants = V21_VARIANTS if is_v21 else V2_VARIANTS
        regression = required_file(project, 'benchmark.vi.jsonl', 512 * 1024)
        benchmark_files = {
            'independent': package['sha256'][V2_EVALUATION], 'regression-07a': digest_file(regression),
        }
        if is_v21 and benchmark_files != {
            'independent': '7176c367ac52490956d0e7777365e75d85b3c9745022583ac5e2a5583c13df40',
            'regression-07a': '9756a0d197aeecee1d65d17034a12e22c632bd3d21e50665f7e05678a843c74b',
        }:
            raise ValueError('V2.1 cần giữ nguyên bộ đánh giá độc lập và ca hồi quy 07A đã ghim.')
        suites = {
            'independent': load_v2_cases(data_root / V2_EVALUATION),
            'regression-07a': load_cases(regression),
        }
        if len(suites['independent']) != package['evaluation_cases']:
            raise ValueError('Bộ đánh giá độc lập không khớp manifest ZIP.')
        adapter_paths = {}
        manifests = {}
        if args.runtime == 'kaggle':
            v1_adapter = kaggle_evaluation_adapter(args.v1_adapter_root, args.v1_run_id, work / 'snapshot-v1')
        else:
            other = drive_run.parent / args.v1_run_id
            if other.is_symlink() or not other.is_dir():
                raise ValueError('Không tìm thấy lượt V1 trong thư mục SFT trên Drive.')
            v1_adapter = other / 'adapter'
        latest_manifest = digest_file(data_root / 'manifest.json')
        definitions = [('v1', v1_adapter, args.v1_run_id, WORKFLOW_VERSION, None)]
        if is_v21:
            v2_adapter = kaggle_evaluation_adapter(args.v2_adapter_root, args.v2_run_id, work / 'snapshot-v2')
            definitions.append(('v2', v2_adapter, args.v2_run_id, V2_WORKFLOW_VERSION, KAGGLE_V2_MANIFEST_SHA256))
            definitions.append(('v21', drive_run / 'adapter', args.run_id, V21_WORKFLOW_VERSION, latest_manifest))
        else:
            definitions.append(('v2', drive_run / 'adapter', args.run_id, V2_WORKFLOW_VERSION, latest_manifest))
        for variant, source, run_id, workflow, expected_manifest in definitions:
            adapter = work / variant
            adapter.mkdir()
            manifest = load_adapter(source, adapter)
            identity = manifest['identity']
            training = identity['training']
            if (training['run_id'] != run_id or training['workflow_version'] != workflow or training['scope'] != 'full'
                    or identity['environment']['chat_template_sha256'] != environment['chat_template_sha256']):
                raise ValueError(f'Adapter {variant} không khớp lượt, workflow, profile full hoặc chat template.')
            if expected_manifest is not None and training.get('pilot_manifest_sha256') != expected_manifest:
                raise ValueError(f'Adapter {variant} không khớp ZIP đã ghim khi huấn luyện.')
            adapter_paths[variant] = adapter
            manifests[variant] = manifest

        root = scoped_directory(drive_run / 'evaluation', drive_run)
        output = scoped_directory(root / args.eval_session, root)
        description = {
            'schema_version': 3 if is_v21 else 2, 'model_id': MODEL_ID, 'model_revision': MODEL_REVISION,
            'eval_max_new_tokens': args.eval_max_new_tokens, 'environment': environment,
            'dataset_manifest_sha256': latest_manifest,
            'benchmark_files': benchmark_files,
            'adapter_manifests': manifests,
            'evaluation_source_sha256': {name: digest_file(project / name)
                                         for name in ('evaluate.py', 'benchmark.py', 'benchmark_v2.py')},
        }
        progress = output / 'manifest.json'
        filenames = {f'{suite}-{variant}.jsonl' for suite in suites for variant in variants}
        was_complete = False
        if progress.exists() or progress.is_symlink():
            stored = json.loads(required_file(output, 'manifest.json', 4 * 1024 * 1024).read_text(encoding='utf-8'))
            if stored.get('session') != description:
                raise ValueError('Cấu hình hoặc nguồn đánh giá đã đổi. Hãy đặt EVAL_SESSION mới.')
            if stored.get('status') == 'completed':
                was_complete = True
                expected = stored.get('run_files')
                if type(expected) is not dict or set(expected) != filenames or any(
                    digest_file(required_file(output, name, 4 * 1024 * 1024)) != digest
                    for name, digest in expected.items()
                ):
                    raise ValueError('SHA-256 kết quả đánh giá đã hoàn thành không khớp.')
            elif stored.get('status') != 'in_progress':
                raise ValueError('Trạng thái phiên đánh giá không hợp lệ.')
        else:
            if any(output.iterdir()):
                raise ValueError('Thư mục đánh giá đã có file nhưng thiếu manifest. Hãy đặt EVAL_SESSION mới.')
            json_file(progress, {'session': description, 'status': 'in_progress'})

        model_options = {'device': 'cuda:0', 'max_new_tokens': args.eval_max_new_tokens}
        all_rows = {}
        base = None
        unsynced = 0

        def sync_progress(*, force=False):
            nonlocal unsynced
            if store is None:
                return
            if not force:
                unsynced += 1
            if unsynced and (force or unsynced >= KAGGLE_EVAL_SYNC_INTERVAL):
                store.publish(drive_run)
                unsynced = 0

        try:
            for variant in variants:
                evaluations = {}
                pending = False
                for suite, cases in suites.items():
                    filename = f'{suite}-{variant}.jsonl'
                    rows, remaining = evaluation_pass(output, cases, variant, filename, model_options)
                    evaluations[suite] = rows
                    pending |= bool(remaining)
                if pending:
                    if base is None:
                        base = quantized_base(torch, hub_options)
                    model = base if variant == 'base' else PeftModel.from_pretrained(
                        base, adapter_paths[variant], is_trainable=False, token=False,
                    )
                    for suite, cases in suites.items():
                        filename = f'{suite}-{variant}.jsonl'
                        evaluations[suite], _ = evaluation_pass(output, cases, variant, filename, model_options,
                                                                 model=model, tokenizer=tokenizer, on_record=sync_progress)
                    sync_progress(force=True)
                    if model is not base:
                        base = model.unload()
                    del model
                all_rows[variant] = evaluations
        except torch.cuda.OutOfMemoryError:
            raise RuntimeError('CUDA thiếu VRAM. Dùng T4 sạch để tiếp tục EVAL_SESSION, hoặc bắt đầu phiên 384 token mới.') from None
        compare_independent = compare_v21_runs if is_v21 else compare_v2_runs
        regression_extra = {'v21_rows': all_rows['v21']['regression-07a']} if is_v21 else {}
        comparison = {
            'independent': compare_independent(suites['independent'], *(all_rows[v]['independent'] for v in variants)),
            'regression-07a': compare_regression_runs(
                suites['regression-07a'], *(all_rows[v]['regression-07a'] for v in V2_VARIANTS), **regression_extra,
            ),
        }
        if not was_complete:
            json_file(progress, {
                'session': description, 'status': 'completed', 'comparison': comparison,
                'run_files': {name: digest_file(output / name) for name in sorted(filenames)},
            })
            if store is not None:
                store.publish(drive_run)
        print('So sánh Base/V1/V2/V2.1:' if is_v21 else 'So sánh Base/V1/V2:', progress, flush=True)


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['NEW_RUN', 'RESUME', 'EVALUATE_ONLY'])
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--runtime', choices=['colab', 'kaggle'], default='colab')
    parser.add_argument('--input-root', default='')
    parser.add_argument('--checkpoint-dataset', default='')
    parser.add_argument('--continue-best', action='store_true')
    parser.add_argument('--source-checkpoint-dataset', default='')
    parser.add_argument('--v1-adapter-root', default='')
    parser.add_argument('--v2-adapter-root', default='')
    parser.add_argument('--data-mode', choices=DATA_MODES)
    parser.add_argument('--dataset-folder', default='')
    parser.add_argument('--dataset-zip', default='')
    parser.add_argument('--sample', action='store_true')
    parser.add_argument('--reviewed', action='store_true')
    parser.add_argument('--confirm-auto-curated-full', action='store_true')
    parser.add_argument('--own-checkpoint', action='store_true')
    parser.add_argument('--resume-step', type=int)
    parser.add_argument('--pause-at-step', type=int)
    parser.add_argument('--v1-run-id', default='')
    parser.add_argument('--v2-run-id', default='')
    parser.add_argument('--eval-session', default='v2-comparison')
    parser.add_argument('--max-length', type=int, default=1024, choices=[1024, 1536, 2048])
    parser.add_argument('--epochs', type=int, default=2, choices=V21_EPOCH_CHOICES)
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--eval-max-new-tokens', type=int, default=512, choices=[384, 512])
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--tokenizer-preflight', action='store_true')
    parser.add_argument('--finalize-only', action='store_true')
    return parser.parse_args(argv)


def require_run_ready(mode, run):
    if mode == 'NEW_RUN' and run.exists():
        raise ValueError('Mã lượt đã tồn tại. Dùng mã mới hoặc chọn RESUME.')
    if mode != 'NEW_RUN' and not run.is_dir():
        raise ValueError('Không tìm thấy thư mục lượt đã chọn.')


def prepare_kaggle_run(args, scratch, run):
    from kaggle_storage import KaggleRunStore, run_dataset_slug

    if args.checkpoint_dataset == 'auto':
        store = KaggleRunStore.from_secret(args.checkpoint_dataset, scratch, run_id=run.name)
    else:
        store = KaggleRunStore.from_secret(args.checkpoint_dataset, scratch)
    if args.continue_best:
        source = args.source_checkpoint_dataset or 'auto'
        if source == 'auto':
            source = f'{store.remote.owner}/{run_dataset_slug(CONTINUATION_SOURCE_RUN)}'
        if source.casefold() == store.remote.reference.casefold():
            raise ValueError('Private Dataset checkpoint đích phải khác kho nguồn của adapter step 400.')
        store.prepare(run, mode=args.mode, require_fresh=args.mode == 'NEW_RUN')
    else:
        store.prepare(run, mode=args.mode)
    require_run_ready(args.mode, run)
    return store


def main(argv=None):
    from checkpoint import CheckpointError

    args = cli(argv)
    try:
        safe_name = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}')
        if (not safe_name.fullmatch(args.run_id) or not safe_name.fullmatch(args.eval_session)
                or any(name and not safe_name.fullmatch(name) for name in (args.dataset_folder, args.v1_run_id, args.v2_run_id))):
            raise ValueError('Tên lượt và thư mục dữ liệu chỉ dùng chữ ASCII, số, dấu gạch ngang/gạch dưới.')
        if args.dataset_zip and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.zip', args.dataset_zip):
            raise ValueError('Chỉ nhập tên tệp ZIP pilot, không dùng đường dẫn.')
        validate_data_options(args)
        validate_runtime_options(args)
        if args.mode == 'RESUME' and not args.own_checkpoint:
            raise ValueError('Resume cần xác nhận checkpoint do chính workflow này tạo.')
        if args.resume_step is not None and (args.mode != 'RESUME' or args.resume_step <= 0):
            raise ValueError('Chỉ RESUME mới nhận step dương.')
        project = Path(__file__).resolve().parent
        scratch, drive_root, datasets = runtime_paths(args)
        drive_run = drive_root / args.run_id
        if drive_run.is_symlink() or not drive_run.resolve().is_relative_to(drive_root):
            raise ValueError('Đường dẫn lượt không hợp lệ.')
        if args.runtime == 'colab':
            require_run_ready(args.mode, drive_run)
        config_path = required_file(project, 'model-config.json', 64 * 1024)
        plan = read_plan(config_path, args)

        training = args.mode != 'EVALUATE_ONLY'
        data = load_training_data(args, project, scratch, datasets, plan) if training else None
        if training:
            plan = v2_plan(plan, data, continue_best=args.continue_best)
            require_v2_run_id(plan, args.run_id)
        if args.finalize_only:
            store = prepare_kaggle_run(args, scratch, drive_run)
            finalize_completed_kaggle(args, project, scratch, drive_run, data, plan, store)
            return 0
        if args.runtime == 'kaggle':
            os.environ['CUDA_VISIBLE_DEVICES'] = '0'
        torch, stats = runtime(scratch, training=training, provider=args.runtime)
        if args.preflight:
            if args.tokenizer_preflight:
                cache = scoped_directory(scratch / 'hf-cache', scratch)
                tokenizer, _ = load_tokenizer(cache)
                _, _, audit = preflight_tokens(tokenizer, data, plan['max_length'])
                print(json.dumps({'data_mode': plan['data_mode'], 'token_preflight': audit}, ensure_ascii=False), flush=True)
            print('Kiểm tra dữ liệu và tài nguyên hoàn tất.', flush=True)
        else:
            store = prepare_kaggle_run(args, scratch, drive_run) if args.runtime == 'kaggle' else None
            if training:
                fit(args, project, scratch, drive_run, data, plan, torch, stats, store=store)
            elif args.v1_run_id:
                run_v2_eval(args, project, scratch, drive_run, datasets, torch, stats, store=store)
            else:
                run_eval(args, project, scratch, drive_run, torch, stats)
        return 0
    except (CheckpointError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        print(f'Dừng: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
