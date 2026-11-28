"""Tạo lại qwen-sft-vi-kaggle.ipynb, nhúng mã nguồn hiện tại kèm SHA-256.

Chạy lại mỗi khi sửa một tệp trong RUNTIME_FILES (test_vi_kaggle_notebook.py sẽ báo nếu quên):
python -B -X utf8 ai-training/build_vi_kaggle_notebook.py
"""

import base64
import gzip
import hashlib
import io
import json
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOTEBOOK = ROOT / 'qwen-sft-vi-kaggle.ipynb'
RUNTIME_FILES = (
    'benchmark.py', 'benchmark.vi.jsonl', 'benchmark_v2.py', 'checkpoint.py', 'dataset.py', 'evaluate.py',
    'kaggle_storage.py', 'model-config.json', 'train_sft.py', 'vi_runtime_eval.py', 'vi_tutor_synth.py',
)

GUIDE = """# Qwen Tutor tiếng Việt · train trên Kaggle (dữ liệu đã duyệt)

Notebook này train adapter QLoRA cho `Qwen/Qwen3-4B-Instruct-2507` bằng dữ liệu tạo từ `vi_tutor_synth.py pipeline`,
rồi **tự đánh giá Base và adapter theo đúng định dạng prompt mà ứng dụng dùng lúc chạy**.

**Chuẩn bị một lần**
1. Kaggle → *Datasets → New Dataset* → kéo thả **thư mục `kaggle-upload`** do `pipeline --finalize` tạo, chọn *Private*.
2. Kaggle → *Settings → API → Create New Token*, rồi trong notebook: *Add-ons → Secrets → Add* tên `KAGGLE_API_TOKEN`
   với giá trị token. Notebook dùng token này để lưu checkpoint vào một Private Dataset riêng, tạo tự động.
3. Notebook: *Settings → Accelerator → GPU T4 x2*, *Internet → On*, *Add Input* → chọn Dataset ở bước 1.

**Chạy** — đổi `MODE` trong ô cấu hình rồi *Run All* (hoặc *Save Version → Save & Run All* để chạy nền):
- `PREFLIGHT`: kiểm tra dữ liệu, đếm token bằng tokenizer thật. Vài phút.
- `SMOKE`: train 2 bước để thử lưu/khôi phục checkpoint. Dùng RUN_ID riêng.
- `FULL`: train thật, xong **tự chạy đánh giá** và in bảng kết luận "NÊN DÙNG / KHÔNG dùng adapter".
- `RESUME`: tiếp tục lượt FULL bị ngắt. Điền `RUN_ID` được in lúc khởi chạy, đặt `CONFIRM_OWN_CHECKPOINT = True`.
- `EVALUATE`: chỉ đánh giá một adapter có sẵn (điền `ADAPTER_DIR`).

Kết quả: `/kaggle/working/ai-study-qwen/sft/<RUN_ID>/adapter` và `/kaggle/working/ai-study-qwen/eval-vi/<RUN_ID>/REPORT.md`
(tải ở tab *Output*). Không đưa adapter hay checkpoint vào Git."""

SETTINGS = """MODE = "PREFLIGHT"          # PREFLIGHT | SMOKE | FULL | RESUME | EVALUATE
RUN_ID = ""                  # Bỏ trống để tạo mã mới. RESUME/EVALUATE: dùng mã đã in lúc chạy trước
DATASET_FOLDER = "split-vi-v1"
INPUT_DATASET_DIR = ""       # Chỉ điền nếu gắn nhiều Dataset có cùng thư mục DATASET_FOLDER
CHECKPOINT_DATASET = "auto"  # "auto" tạo Private Dataset riêng cho lượt; hoặc owner/slug có sẵn
EPOCHS = 2                   # 2 hoặc 3
CONFIRM_OWN_CHECKPOINT = False
RESUME_STEP = None
ADAPTER_DIR = ""             # Chỉ dùng với EVALUATE: thư mục adapter (có adapter_config.json)
EVAL_LIMIT = None            # None = toàn bộ tập test; đặt số nhỏ để thử nhanh
EVAL_MAX_NEW_TOKENS = 512"""

BOOTSTRAP = r'''import base64
import gzip
import hashlib
import importlib.metadata
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

INPUT = Path("/kaggle/input")
WORKSPACE = Path("/kaggle/working")
PREFIX = "kaggle-vi-"
SPLITS = ("train.jsonl", "validation.jsonl", "test.jsonl")

def inside(value, root):
    path = Path(value).resolve(strict=True)
    if not path.is_dir() or path == root or not path.is_relative_to(root):
        raise ValueError(f"Chọn thư mục nằm trong {root}.")
    return path

def locate_input():
    if INPUT_DATASET_DIR:
        root = inside(INPUT_DATASET_DIR, INPUT)
        if not all((root / DATASET_FOLDER / name).is_file() for name in SPLITS):
            raise ValueError(f"{root} không chứa {DATASET_FOLDER}/train|validation|test.jsonl.")
        return root
    matches = set()
    for name, dirs, files in os.walk(INPUT, followlinks=False):
        folder = Path(name)
        if len(folder.relative_to(INPUT).parts) >= 6:
            dirs.clear()
        if folder.name == DATASET_FOLDER and all(split in files for split in SPLITS) and folder.parent != INPUT:
            matches.add(folder.parent)
    if len(matches) != 1:
        raise ValueError(f"Gắn đúng một Dataset chứa thư mục {DATASET_FOLDER}, hoặc điền INPUT_DATASET_DIR.")
    return inside(matches.pop(), INPUT)

def stage_runtime(destination):
    packed = base64.b64decode("".join(EMBEDDED_RUNTIME_B64), validate=True)
    if hashlib.sha256(packed).hexdigest() != EMBEDDED_RUNTIME_SHA256:
        raise ValueError("Kiểm tra SHA-256 của mã nhúng thất bại.")
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as archive:
        envelope = archive.read(16 * 1024**2 + 1)
    if len(envelope) > 16 * 1024**2:
        raise ValueError("Gói mã nhúng vượt giới hạn.")
    sources = json.loads(envelope)
    if set(sources) != set(EMBEDDED_RUNTIME_FILE_SHA256):
        raise ValueError("Danh sách mã nhúng sai.")
    for name, encoded in sorted(sources.items()):
        blob = base64.b64decode(encoded, validate=True)
        if not 0 < len(blob) <= 1024**2 or hashlib.sha256(blob).hexdigest() != EMBEDDED_RUNTIME_FILE_SHA256[name]:
            raise ValueError(f"Không xác minh được {name}.")
        with (destination / name).open("xb") as target:
            target.write(blob)

def require_t4():
    if shutil.which("nvidia-smi") is None:
        raise RuntimeError("Chọn GPU T4 x2 trong Settings rồi mở phiên Kaggle mới.")
    result = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], check=False,
                            capture_output=True, text=True, timeout=30)
    devices = result.stdout.splitlines()
    if result.returncode or not devices or "T4" not in devices[0]:
        raise RuntimeError("GPU đầu tiên phải là NVIDIA T4. Kiểm tra Accelerator của notebook.")

def install_dependencies(directory):
    pins = ("transformers==4.57.6", "accelerate==1.12.0", "bitsandbytes==0.48.2", "peft==0.18.1",
            "kaggle==2.2.5", "kagglesdk==0.1.38")
    torch_package = importlib.metadata.version("torch")
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", dir=directory) as constraint:
        constraint.write(f"torch=={torch_package}\n")
        constraint.flush()
        subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                        "--only-binary=:all:", "--index-url", "https://pypi.org/simple", "--no-cache-dir",
                        "--constraint", constraint.name, *pins], check=True)
    if importlib.metadata.version("torch") != torch_package:
        raise RuntimeError("Torch đi kèm Kaggle đã thay đổi. Mở một phiên sạch.")

def prepare_launch():
    if sys.platform != "linux" or sys.version_info < (3, 11) or not INPUT.is_dir() or not WORKSPACE.is_dir():
        raise RuntimeError("Mở notebook trên Kaggle với Python từ 3.11.")
    if MODE not in {"PREFLIGHT", "SMOKE", "FULL", "RESUME", "EVALUATE"}:
        raise ValueError("MODE phải là PREFLIGHT, SMOKE, FULL, RESUME hoặc EVALUATE.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", DATASET_FOLDER):
        raise ValueError("DATASET_FOLDER chỉ gồm chữ, số, gạch ngang hoặc gạch dưới.")
    if CHECKPOINT_DATASET != "auto" and not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}/[a-z0-9][a-z0-9-]{0,79}", CHECKPOINT_DATASET):
        raise ValueError('CHECKPOINT_DATASET là "auto" hoặc owner/slug.')
    if EPOCHS not in (2, 3):
        raise ValueError("EPOCHS là 2 hoặc 3.")
    run_id = RUN_ID
    if not run_id:
        if MODE in {"RESUME", "EVALUATE"}:
            raise ValueError("RESUME và EVALUATE cần RUN_ID của lượt trước.")
        label = {"PREFLIGHT": "check", "SMOKE": "smoke", "FULL": "full"}[MODE]
        run_id = f"{PREFIX}{label}-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    if not re.fullmatch(r"kaggle-vi-[A-Za-z0-9][A-Za-z0-9_-]{0,60}", run_id):
        raise ValueError("RUN_ID cần dạng kaggle-vi-... như mã đã in lúc chạy trước.")
    input_root = locate_input()
    if MODE == "EVALUATE":
        adapter = Path(ADAPTER_DIR) if ADAPTER_DIR else WORKSPACE / "ai-study-qwen" / "sft" / run_id / "adapter"
        if not (adapter / "adapter_config.json").is_file():
            raise ValueError("Không thấy adapter. Điền ADAPTER_DIR là thư mục có adapter_config.json.")
        return run_id, input_root, None, adapter
    flags = ["RESUME" if MODE == "RESUME" else "NEW_RUN", "--runtime", "kaggle", "--run-id", run_id,
             "--input-root", str(input_root), "--checkpoint-dataset", CHECKPOINT_DATASET,
             "--data-mode", "HUMAN_APPROVED", "--dataset-folder", DATASET_FOLDER, "--reviewed",
             "--max-length", "1024", "--epochs", str(EPOCHS)]
    if MODE in {"PREFLIGHT", "FULL", "RESUME"}:
        flags.append("--full")
    if MODE == "PREFLIGHT":
        flags += ["--preflight", "--tokenizer-preflight"]
    if MODE == "RESUME":
        if CONFIRM_OWN_CHECKPOINT is not True:
            raise ValueError("Đặt CONFIRM_OWN_CHECKPOINT = True khi khôi phục checkpoint của bạn.")
        flags.append("--own-checkpoint")
        if RESUME_STEP is not None:
            if type(RESUME_STEP) is not int or RESUME_STEP <= 0:
                raise ValueError("RESUME_STEP là số nguyên dương.")
            flags += ["--resume-step", str(RESUME_STEP)]
    adapter = WORKSPACE / "ai-study-qwen" / "sft" / run_id / "adapter" if MODE in {"FULL", "RESUME"} else None
    return run_id, input_root, flags, adapter

def evaluation_command(project, run_id, input_root, adapter):
    output = WORKSPACE / "ai-study-qwen" / "eval-vi" / run_id
    if output.exists() and any(output.iterdir()):
        output = output.with_name(f"{run_id}-{uuid.uuid4().hex[:6]}")
    command = [sys.executable, "-B", str(project / "vi_runtime_eval.py"), "--split-dir", str(input_root / DATASET_FOLDER),
               "--adapter-dir", str(adapter), "--output-dir", str(output), "--max-new-tokens", str(EVAL_MAX_NEW_TOKENS),
               "--cache-dir", "/kaggle/temp/ai-study-qwen/hf-cache"]
    if EVAL_LIMIT:
        command += ["--limit", str(int(EVAL_LIMIT))]
    return command, output'''

LAUNCH = r'''run_id, input_root, flags, adapter = prepare_launch()
require_t4()
print(f"RUN_ID: {run_id} | {MODE} | dữ liệu: {input_root / DATASET_FOLDER}", flush=True)

with tempfile.TemporaryDirectory(prefix="qwen-vi-code-", dir=WORKSPACE) as temporary:
    project = Path(temporary)
    stage_runtime(project)
    install_dependencies(project)
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": "0", "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1", "PYTHONUNBUFFERED": "1"}
    if flags is not None:
        done = subprocess.run([sys.executable, "-B", str(project / "train_sft.py"), *flags], cwd=project, env=env, check=False)
        if done.returncode:
            raise RuntimeError(f"Lượt {run_id} dừng. Xem lỗi phía trên; dùng RESUME với RUN_ID này nếu đã có checkpoint.")
    if adapter is not None:
        if not (adapter / "adapter_config.json").is_file():
            raise RuntimeError(f"Không tìm thấy adapter cuối tại {adapter}.")
        command, output = evaluation_command(project, run_id, input_root, adapter)
        subprocess.run(command, cwd=project, env=env, check=True)
        print(f"Báo cáo: {output / 'REPORT.md'}", flush=True)
    print(f"Hoàn tất {MODE} cho {run_id}.", flush=True)'''


def embedded_cell():
    files = {name: (ROOT / name).read_bytes() for name in RUNTIME_FILES}
    wire = json.dumps({name: base64.b64encode(data).decode('ascii') for name, data in sorted(files.items())},
                      separators=(',', ':')).encode('utf-8')
    buffer = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=buffer, mtime=0) as archive:
        archive.write(wire)
    payload = buffer.getvalue()
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    lines = ['# Tạo bởi build_vi_kaggle_notebook.py. Không sửa tay.',
             f'EMBEDDED_RUNTIME_SHA256 = {hashlib.sha256(payload).hexdigest()!r}',
             'EMBEDDED_RUNTIME_FILE_SHA256 = ' + json.dumps(hashes, indent=4),
             'EMBEDDED_RUNTIME_B64 = (']
    lines.extend(f'    {chunk!r},' for chunk in textwrap.wrap(base64.b64encode(payload).decode('ascii'), 96))
    lines.append(')')
    return '\n'.join(lines)


def cell(kind, cell_id, source):
    base = {'cell_type': kind, 'id': cell_id, 'metadata': {}, 'source': source.splitlines(keepends=True)}
    return {**base, 'execution_count': None, 'outputs': []} if kind == 'code' else base


def build():
    notebook = {
        'cells': [cell('markdown', 'guide', GUIDE), cell('code', 'settings', SETTINGS),
                  cell('code', 'embedded-runtime', embedded_cell()), cell('code', 'kaggle-bootstrap', BOOTSTRAP),
                  cell('code', 'launch', LAUNCH)],
        'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'},
                     'language_info': {'name': 'python'}},
        'nbformat': 4, 'nbformat_minor': 5,
    }
    return json.dumps(notebook, indent=1, ensure_ascii=False) + '\n'


if __name__ == '__main__':
    NOTEBOOK.write_text(build(), encoding='utf-8', newline='\n')
    print(f'Đã ghi {NOTEBOOK.name}')
