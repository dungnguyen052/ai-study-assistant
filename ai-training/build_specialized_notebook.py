"""Embed the tested training runtime in a reproducible Kaggle notebook."""

import argparse
import ast
import base64
import gzip
import hashlib
import json
import zipfile
from pathlib import Path
from textwrap import wrap

PROJECT = Path(__file__).resolve().parent
ROOT_MODULE = 'specialized_tutor_run'
INPUT_MODULE = 'specialized_input'
NAME = 'qwen-tutor-specialized-kaggle.ipynb'
DATASET = 'qwen_tutor_specialized.zip'
STATIC_FILES = ('benchmark.vi.jsonl', 'model-config.json')

INTRO = '''# AI Study Assistant · Thí nghiệm AI Tutor chuyên biệt

Thí nghiệm kiểm tra gợi ý vừa đủ và sửa lỗi của người học trên cùng câu hỏi. So sánh A (Qwen Base), B (Base với Tutor Prompt) và C (fine-tuned với đúng Tutor Prompt của B). Notebook dùng revision Qwen3-4B-Instruct-2507 `cdbee75f17c01a7cc42f958dc650907174af0554` và QLoRA NF4 trên một T4. Dataset đã ghim có ngân sách tối đa hai epoch, tám bước cập nhật và bốn lần kiểm tra validation. Early stopping theo kết quả gia sư trên validation.

1. Gắn Private Dataset qua **Add Input**. Notebook nhận cả `qwen_tutor_specialized.zip` và thư mục Kaggle đã giải nén có `manifest.json`. Nếu Kaggle đã gắn thư mục, dùng ngay dữ liệu đó. Khi có nhiều bản gắn, đặt `INPUT_DATASET_DIR` thành đường dẫn đến đúng thư mục hoặc tệp ZIP.
2. Bật **Internet**, giữ `MODE = "PREFLIGHT"`, chọn **Accelerator: None** và chạy tất cả các ô. CPU xác minh dữ liệu và tokenizer. Trạng thái `DATA_NOT_READY` chặn khởi chạy huấn luyện.
3. Khi preflight đạt, tạo một **Private Dataset** mới. Version 1 chỉ chứa tệp `qwen-kaggle-store.txt` của repo. Điền `CHECKPOINT_DATASET = "owner/ai-study-tutor-specialized-pilot-01"` với tên tài khoản và hậu tố của kho đã tạo. Cấp cho notebook quyền đọc `KAGGLE_API_TOKEN` từ Kaggle Secrets.
4. Chọn **GPU T4 x2**, giữ **Internet** bật, đặt `MODE = "NEW_RUN"`, đặt `CONFIRM_EXPERIMENT = True` rồi bấm **Run All**. Notebook chỉ nhìn thấy card đầu tiên.

## Tiếp tục sau khi bị ngắt

Chọn `MODE = "RESUME"` cùng `RUN_ID` và Private Dataset lưu checkpoint. Có thể dùng ZIP hoặc thư mục đã giải nén nếu chúng cùng khớp manifest và checksum thành phần đã ghim. Với thư mục, nhật ký xác nhận SHA-256 của manifest và các tệp dữ liệu. Ghi nhớ version checkpoint gần nhất đã xác nhận trên Kaggle. Nếu phiên dừng trước khi lưu checkpoint đầy đủ đầu tiên, chương trình báo thiếu bằng chứng khôi phục.

Checkpoint được xem xét theo validation năng lực gia sư và mức bảo toàn toán/Code. Holdout độc lập mới dành cho bước nghiệm thu sau khi đã chốt checkpoint. So với B, C cần tăng ít nhất 10 điểm phần trăm trên chỉ số gia sư tổng hợp, với từng kỹ năng gợi ý và sửa lỗi không suy giảm. Mức suy giảm tối đa là 5 điểm phần trăm cho kiến thức nền tổng hợp và 10 điểm phần trăm cho từng nhóm toán hoặc Code. Cổng chất lượng chặn lỗi nghiêm trọng mới và mọi ca lộ đáp số khi chỉ xin gợi ý. Khoảng tin cậy bootstrap theo họ bài ở mức 95% được báo cáo để mô tả độ bất định với mẫu nhỏ.

`READY_FOR_EXPERIMENT` là trạng thái đủ điều kiện chạy nghiên cứu. Provenance phân biệt oracle và kiểm duyệt nội dung AI. Trạng thái triển khai được quản lý riêng.

Đọc kết quả ở `/kaggle/working/qwen-specialized/<RUN_ID>/reports/acceptance.json`. Adapter, manifest và báo cáo được lưu vào Private Dataset đã chọn.
'''

CONFIG = '''MODE = "PREFLIGHT"  # PREFLIGHT | NEW_RUN | RESUME
RUN_ID = "kaggle-v2-tutor-specialized-pilot-01"
CHECKPOINT_DATASET = ""  # owner/ai-study-tutor-specialized-pilot-01
INPUT_DATASET_DIR = ""  # Đường dẫn thư mục hoặc ZIP nếu có nhiều đầu vào
CONFIRM_EXPERIMENT = False  # Chỉ bật khi chủ động bắt đầu hoặc tiếp tục GPU
'''

BOOTSTRAP = '''import base64
import gzip
import hashlib
import importlib.metadata
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

INPUT = Path("/kaggle/input")
WORKSPACE = Path("/kaggle/working")
DATASET_NAME = "qwen_tutor_specialized.zip"
TOKENIZER_PINS = ("transformers==4.57.6", "Jinja2==3.1.6")
FULL_PINS = (
    *TOKENIZER_PINS, "accelerate==1.12.0", "bitsandbytes==0.48.2",
    "peft==0.18.1", "kaggle==2.2.5", "kagglesdk==0.1.38",
)


def inspect_input(project, root, override):
    probe = "\\n".join((
        "import json, sys",
        "from pathlib import Path",
        "from specialized_input import discover_input, read_input",
        "root, override, archive_name, expected_zip, expected_manifest = sys.argv[1:]",
        "path = discover_input(Path(root), override, archive_name=archive_name, "
        "expected_manifest_sha256=expected_manifest)",
        "manifest, _, proof = read_input(path, expected_zip_sha256=expected_zip, "
        "expected_manifest_sha256=expected_manifest)",
        "print(json.dumps({'path': str(path), 'status': manifest['status'], 'proof': proof}))",
    ))
    observed = subprocess.run(
        [sys.executable, "-B", "-c", probe, str(root), override, DATASET_NAME,
         EXPECTED_DATASET_SHA256, EXPECTED_MANIFEST_SHA256],
        cwd=project, stdout=subprocess.PIPE, encoding="utf-8", check=True,
    )
    result = json.loads(observed.stdout)
    return Path(result["path"]), result["status"], result["proof"]


def prepare_flags(dataset, status):
    flags = ["--experiment-input", str(dataset), "--expected-zip-sha256", EXPECTED_DATASET_SHA256,
             "--expected-manifest-sha256", EXPECTED_MANIFEST_SHA256]
    if MODE == "PREFLIGHT":
        return [*flags, "--preflight-only"]
    if MODE not in {"NEW_RUN", "RESUME"}:
        raise ValueError("Chọn PREFLIGHT, NEW_RUN hoặc RESUME.")
    if CONFIRM_EXPERIMENT is not True or status != "READY_FOR_EXPERIMENT":
        raise ValueError("GPU cần CONFIRM_EXPERIMENT=True và dataset READY_FOR_EXPERIMENT.")
    if re.fullmatch(r"kaggle-v2-tutor-specialized-[a-z0-9][a-z0-9-]{0,34}", RUN_ID) is None:
        raise ValueError("RUN_ID cần bắt đầu bằng kaggle-v2-tutor-specialized- và có hậu tố riêng.")
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}/ai-study-tutor-specialized-[a-z0-9-]+", CHECKPOINT_DATASET) is None:
        raise ValueError("Điền owner/ai-study-tutor-specialized-<tag> của Private Dataset đã tạo.")
    return [*flags, "--mode", MODE, "--run-id", RUN_ID,
            "--checkpoint-dataset", CHECKPOINT_DATASET, "--confirm-experiment"]


def stage_runtime(directory):
    bundle = base64.b64decode(EMBEDDED_RUNTIME_B64, validate=True)
    if hashlib.sha256(bundle).hexdigest() != EMBEDDED_RUNTIME_SHA256:
        raise ValueError("SHA-256 mã nhúng không khớp.")
    with gzip.GzipFile(fileobj=io.BytesIO(bundle)) as compressed:
        envelope = compressed.read(8 * 1024**2 + 1)
    if len(envelope) > 8 * 1024**2:
        raise ValueError("Gói mã nhúng vượt giới hạn.")
    sources = json.loads(envelope)
    if set(sources) != set(EMBEDDED_RUNTIME_FILE_SHA256):
        raise ValueError("Danh sách mã nhúng thiếu tệp.")
    for filename, encoded in sorted(sources.items()):
        if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", filename) is None:
            raise ValueError("Tên tệp mã nhúng không hợp lệ.")
        content = base64.b64decode(encoded, validate=True)
        if not 0 < len(content) <= 512 * 1024 or hashlib.sha256(content).hexdigest() != EMBEDDED_RUNTIME_FILE_SHA256[filename]:
            raise ValueError(f"SHA-256 không khớp cho {filename}.")
        with (directory / filename).open("xb") as target:
            target.write(content)


def install_dependencies(directory, preflight):
    command = [sys.executable, "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
               "--only-binary=:all:", "--index-url", "https://pypi.org/simple", "--no-cache-dir"]
    if preflight:
        subprocess.run([*command, *TOKENIZER_PINS], check=True)
        return
    torch_version = importlib.metadata.version("torch")
    pin = directory / "torch-constraint.txt"
    pin.write_text(f"torch=={torch_version}\\n", encoding="ascii")
    subprocess.run([*command, "--constraint", str(pin), *FULL_PINS], check=True)
    if importlib.metadata.version("torch") != torch_version:
        raise RuntimeError("Torch của Kaggle đã thay đổi. Hãy mở phiên mới.")
'''

RUN = '''if sys.platform != "linux" or sys.version_info < (3, 11) or not INPUT.is_dir() or not WORKSPACE.is_dir():
    raise RuntimeError("Mở notebook trên Kaggle với Python từ 3.11.")

preflight = MODE == "PREFLIGHT"
with tempfile.TemporaryDirectory(prefix="qwen-tutor-specialized-code-", dir=WORKSPACE) as temporary:
    project = Path(temporary)
    stage_runtime(project)
    dataset, status, proof = inspect_input(project, INPUT, INPUT_DATASET_DIR)
    flags = prepare_flags(dataset, status)
    print(f"{MODE} | {dataset.name} | {status} | {proof['input_kind']}", flush=True)
    print(f"Manifest SHA-256: {proof['manifest_sha256']}", flush=True)
    if proof["zip_sha256"] is not None:
        print(f"ZIP SHA-256: {proof['zip_sha256']}", flush=True)
    install_dependencies(project, preflight)
    environment = {**os.environ, "CUDA_VISIBLE_DEVICES": "" if preflight else "0",
                   "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1", "PYTHONUNBUFFERED": "1"}
    subprocess.run([sys.executable, "-B", str(project / "specialized_tutor_run.py"), *flags],
                   cwd=project, env=environment, check=True)
'''


def imports(module):
    names = set()
    for node in ast.walk(ast.parse(module)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split('.')[0])
    return names


def collect_runtime(project):
    files = {name: (project / name).read_bytes() for name in STATIC_FILES}
    pending = {ROOT_MODULE, INPUT_MODULE}
    while pending:
        module = pending.pop()
        name = module + '.py'
        if name in files:
            continue
        content = (project / name).read_bytes()
        files[name] = content
        pending.update(d for d in imports(content) if d + '.py' not in files and (project / (d + '.py')).is_file())
    return dict(sorted(files.items()))


def notebook_cell(name, kind, source):
    content = {'id': name, 'cell_type': kind, 'metadata': {}, 'source': source.splitlines(keepends=True)}
    if kind == 'code':
        content.update(execution_count=None, outputs=[])
    return content


def notebook_bytes(archive_sha256, manifest_sha256, files):
    encoded_sources = {name: base64.b64encode(blob).decode('ascii') for name, blob in files.items()}
    envelope = json.dumps(encoded_sources, sort_keys=True, separators=(',', ':')).encode('ascii')
    bundle = gzip.compress(envelope, mtime=0)
    digests = {name: hashlib.sha256(blob).hexdigest() for name, blob in files.items()}
    encoded = base64.b64encode(bundle).decode('ascii')
    lines = '\n'.join('    "' + line + '"' for line in wrap(encoded, 104))
    embedded = (
        f'EXPECTED_DATASET_SHA256 = "{archive_sha256}"\n'
        f'EXPECTED_MANIFEST_SHA256 = "{manifest_sha256}"\n'
        f'EMBEDDED_RUNTIME_SHA256 = "{hashlib.sha256(bundle).hexdigest()}"\n'
        f'EMBEDDED_RUNTIME_FILE_SHA256 = {json.dumps(digests, indent=4, sort_keys=True)}\n'
        f'EMBEDDED_RUNTIME_B64 = (\n{lines}\n)\n'
    )
    notebook = {
        'nbformat': 4, 'nbformat_minor': 5,
        'metadata': {
            'kernelspec': {'name': 'python3', 'display_name': 'Python 3', 'language': 'python'},
            'language_info': {'name': 'python', 'file_extension': '.py', 'mimetype': 'text/x-python'},
        },
        'cells': [notebook_cell(name, kind, source) for name, kind, source in (
            ('guide', 'markdown', INTRO), ('settings', 'code', CONFIG), ('seal', 'code', embedded),
            ('bootstrap', 'code', BOOTSTRAP), ('launch', 'code', RUN),
        )],
    }
    return (json.dumps(notebook, ensure_ascii=False, indent=1) + '\n').encode('utf-8')


def dataset_pins(path):
    with path.open('rb') as stream:
        archive_sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()
        with zipfile.ZipFile(stream) as package:
            manifests = [info for info in package.infolist() if info.filename == 'manifest.json']
            if len(manifests) != 1 or not 0 < manifests[0].file_size <= 4 * 1024**2:
                raise ValueError('ZIP nguồn cần đúng một manifest hợp lệ để ghim SHA-256.')
            manifest_sha256 = hashlib.sha256(package.read(manifests[0])).hexdigest()
    return archive_sha256, manifest_sha256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('notebook', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    if args.dataset.name != DATASET or args.notebook.name != NAME:
        parser.error(f'Chọn dataset {DATASET} và notebook {NAME}.')
    data = notebook_bytes(*dataset_pins(args.dataset), collect_runtime(PROJECT))
    if args.verify:
        if args.notebook.read_bytes() != data:
            parser.error('Notebook không khớp dataset hoặc mã runtime hiện hành.')
    else:
        with args.notebook.open('xb') as output:
            output.write(data)
    print(f'{args.notebook.name} {hashlib.sha256(data).hexdigest()}')


if __name__ == '__main__':
    main()
