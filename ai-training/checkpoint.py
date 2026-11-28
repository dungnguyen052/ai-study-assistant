"""Integrity checks for trusted, single-writer Hugging Face LoRA checkpoints.

The caller must finish writing the local checkpoint before publishing it and
must trust its owner. Hashes catch corruption, not a malicious checkpoint author.
"""

import errno
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from functools import wraps
from pathlib import Path

REQUIRED_FILES = frozenset({
    'adapter_model.safetensors', 'adapter_config.json', 'optimizer.pt', 'scheduler.pt',
    'trainer_state.json', 'rng_state.pth', 'scaler.pt',
})
MANIFEST = 'manifest.json'
COMPLETE = 'COMPLETE'
SCHEMA_VERSION = 1
IDENTITY_KEYS = {'model_id', 'model_revision', 'dataset_fingerprint', 'training', 'environment'}
MAX_FILES = 256
MAX_METADATA_BYTES = 1024 * 1024
MAX_STATE_BYTES = 32 * MAX_METADATA_BYTES
COPY_BUFFER_BYTES = MAX_METADATA_BYTES
STEP_NAME = re.compile(r'checkpoint-([1-9][0-9]{0,8})\Z')
SHA256 = re.compile(r'[0-9a-f]{64}\Z')
ARTIFACT_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')
WINDOWS_DEVICES = {'AUX', 'CON', 'NUL', 'PRN', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}


class CheckpointError(RuntimeError):
    """A checkpoint could not be safely used or committed."""


def checkpoint_io(operation):
    @wraps(operation)
    def checked(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except OSError:
            # Filesystem exceptions may include external paths or account names.
            raise CheckpointError('Không thể truy cập hoặc ghi dữ liệu checkpoint.') from None
    return checked


def _stat(path):
    metadata = path.lstat()
    reparse_point = getattr(metadata, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)
    if stat.S_ISLNK(metadata.st_mode) or reparse_point:
        raise CheckpointError('Checkpoint không chấp nhận liên kết hoặc junction.')
    return metadata


def _exists(path):
    try:
        _stat(path)
    except FileNotFoundError:
        return False
    return True


def _directory(path, *, create=False):
    path = Path(os.path.abspath(path))
    for part in (*reversed(path.parents), path):
        if not _exists(part):
            if not create:
                raise CheckpointError('Không tìm thấy thư mục checkpoint.')
            part.mkdir(exist_ok=True)
        if not stat.S_ISDIR(_stat(part).st_mode):
            raise CheckpointError('Đường dẫn checkpoint phải là thư mục.')
    return path


def _file(path):
    metadata = _stat(path)
    if not stat.S_ISREG(metadata.st_mode):
        raise CheckpointError('Checkpoint chỉ chấp nhận tệp thông thường.')
    return metadata


def _step(name):
    match = STEP_NAME.fullmatch(name)
    return int(match[1]) if match else None


def _step_name(step):
    if type(step) is not int or not 1 <= step <= 999_999_999:
        raise CheckpointError('Bước checkpoint phải là số nguyên dương hợp lệ.')
    return f'checkpoint-{step}'


def _filename(name):
    return (isinstance(name, str) and bool(ARTIFACT_NAME.fullmatch(name)) and not name.endswith('.')
            and name.casefold() not in {MANIFEST.casefold(), COMPLETE.casefold()}
            and name.partition('.')[0].upper() not in WINDOWS_DEVICES)


def _json_bytes(data):
    try:
        return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode() + b'\n'
    except (TypeError, ValueError, RecursionError):
        raise CheckpointError('Metadata checkpoint không phải JSON hợp lệ.') from None


def _json_value(value, depth=0):
    if depth > 20:
        return False
    if type(value) is dict:
        return all(type(key) is str and _json_value(item, depth + 1) for key, item in value.items())
    if type(value) is list:
        return all(_json_value(item, depth + 1) for item in value)
    return type(value) in (type(None), bool, int, float, str)


def _identity(identity):
    if (type(identity) is not dict or set(identity) != IDENTITY_KEYS or not _json_value(identity)
            or any(type(identity[key]) is not str or not identity[key].strip() for key in (
                'model_id', 'model_revision', 'dataset_fingerprint',
            ))
            or not SHA256.fullmatch(identity['dataset_fingerprint'])
            or any(type(identity[key]) is not dict or not identity[key] for key in ('training', 'environment'))):
        raise CheckpointError('Danh tính model, dataset, huấn luyện và môi trường phải đầy đủ.')
    encoded = _json_bytes(identity)
    if len(encoded) > MAX_METADATA_BYTES // 2:
        raise CheckpointError('Danh tính checkpoint quá lớn.')
    return encoded


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError


def _parse_json(payload):
    try:
        return json.loads(payload.decode('utf-8'), object_pairs_hook=_unique_json, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise CheckpointError('Metadata checkpoint không phải JSON hợp lệ.') from None


def _read(path, limit):
    if _file(path).st_size > limit:
        raise CheckpointError('Metadata checkpoint quá lớn.')
    with path.open('rb') as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise CheckpointError('Metadata checkpoint quá lớn.')
    return payload


def _hash(path):
    size = _file(path).st_size
    digest = hashlib.sha256()
    read = 0
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(COPY_BUFFER_BYTES), b''):
            read += len(block)
            digest.update(block)
    if read != size or _file(path).st_size != size:
        raise CheckpointError('Tệp checkpoint thay đổi trong lúc đọc.')
    return {'size': size, 'sha256': digest.hexdigest()}


def _names(directory, sidecars=()):
    names = set()
    folded = set()
    for path in directory.iterdir():
        name = path.name
        _file(path)
        if name in sidecars:
            continue
        if not _filename(name) or name.casefold() in folded:
            raise CheckpointError('Tên tệp checkpoint không hợp lệ hoặc bị trùng.')
        names.add(name)
        folded.add(name.casefold())
        if len(names) > MAX_FILES:
            raise CheckpointError('Checkpoint có quá nhiều tệp.')
    if not REQUIRED_FILES <= names:
        raise CheckpointError('Checkpoint thiếu adapter, optimizer, scheduler, Trainer state, RNG hoặc FP16 scaler.')
    return names


def _validate_trainer_files(directory, step):
    state = _parse_json(_read(directory / 'trainer_state.json', MAX_STATE_BYTES))
    if not isinstance(state, dict) or type(state.get('global_step')) is not int or state['global_step'] != step:
        raise CheckpointError('global_step trong Trainer state không khớp bước checkpoint.')
    adapter = _parse_json(_read(directory / 'adapter_config.json', MAX_METADATA_BYTES))
    if not isinstance(adapter, dict) or not adapter:
        raise CheckpointError('Cấu hình adapter không hợp lệ.')


def _manifest(directory, step, identity):
    names = sorted(_names(directory))
    _validate_trainer_files(directory, step)
    files = {name: _hash(directory / name) for name in names}
    if any(not files[name]['size'] for name in REQUIRED_FILES):
        raise CheckpointError('Một tệp trạng thái bắt buộc của checkpoint bị trống.')
    return {'schema_version': SCHEMA_VERSION, 'step': step, 'identity': identity, 'files': files}


def _verify_files(directory, manifest, sidecars=()):
    if _names(directory, sidecars) != set(manifest['files']):
        raise CheckpointError('Danh sách tệp thực tế không khớp manifest.')
    for name, expected in manifest['files'].items():
        if _file(directory / name).st_size != expected['size'] or _hash(directory / name) != expected:
            raise CheckpointError('Kích thước hoặc SHA256 của checkpoint không khớp.')
    _validate_trainer_files(directory, manifest['step'])


def _marker(payload):
    return hashlib.sha256(payload).hexdigest().encode('ascii') + b'\n'


def _verify(directory, step, identity, *, complete):
    payload = _read(directory / MANIFEST, MAX_METADATA_BYTES)
    if complete and _read(directory / COMPLETE, 65) != _marker(payload):
        raise CheckpointError('Dấu hoàn tất không khớp manifest checkpoint.')
    manifest = _parse_json(payload)
    if (type(manifest) is not dict or set(manifest) != {'schema_version', 'step', 'identity', 'files'}
            or type(manifest['schema_version']) is not int or manifest['schema_version'] != SCHEMA_VERSION
            or type(manifest['step']) is not int or manifest['step'] != step):
        raise CheckpointError('Phiên bản hoặc bước trong manifest không hợp lệ.')
    if _identity(manifest['identity']) != _identity(identity):
        raise CheckpointError('Checkpoint không tương thích với model, dataset, huấn luyện hoặc môi trường.')
    files = manifest['files']
    if (type(files) is not dict or len(files) > MAX_FILES or not REQUIRED_FILES <= set(files)
            or any(not _filename(name) for name in files) or len({name.casefold() for name in files}) != len(files)):
        raise CheckpointError('Danh sách tệp trong manifest không hợp lệ.')
    for name, metadata in files.items():
        if (type(metadata) is not dict or set(metadata) != {'size', 'sha256'} or type(metadata['size']) is not int
                or metadata['size'] < (1 if name in REQUIRED_FILES else 0)
                or type(metadata['sha256']) is not str or not SHA256.fullmatch(metadata['sha256'])):
            raise CheckpointError('Kích thước hoặc SHA256 trong manifest không hợp lệ.')
    _verify_files(directory, manifest, (MANIFEST, COMPLETE) if complete else (MANIFEST,))
    return manifest, payload


def _completed(root):
    candidates = []
    for child in root.iterdir():
        step = _step(child.name)
        if step is not None and stat.S_ISDIR(_stat(child).st_mode) and _exists(child / COMPLETE):
            candidates.append((step, child))
    return sorted(candidates, reverse=True)


def _space(root, artifact_bytes, min_free_bytes):
    if type(min_free_bytes) is not int or min_free_bytes < 0:
        raise CheckpointError('Dung lượng dự phòng phải là số byte không âm.')
    # A mounted Drive filesystem may not expose remote quota through disk_usage.
    if shutil.disk_usage(root).free < artifact_bytes + min_free_bytes:
        raise CheckpointError('Không đủ dung lượng trống để sao chép checkpoint.')


def _sync_directory(path):
    if not hasattr(os, 'O_DIRECTORY'):
        return
    handle = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            os.fsync(handle)
        except OSError as error:
            # Some FUSE mounts do not implement directory fsync.
            if error.errno not in {errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP}:
                raise
    finally:
        os.close(handle)


def _write(path, payload):
    with path.open('xb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def _copy_files(source, destination, names):
    for name in sorted(names):
        _file(source / name)
        with (source / name).open('rb') as reader, (destination / name).open('xb') as writer:
            shutil.copyfileobj(reader, writer, COPY_BUFFER_BYTES)
            writer.flush()
            os.fsync(writer.fileno())


def _delete_owned(root, path):
    if path.parent != root or _directory(path).resolve(strict=True).parent != root:
        raise CheckpointError('Từ chối xóa ngoài thư mục checkpoint đã chọn.')
    shutil.rmtree(path)


def _write_complete(root, directory, payload):
    stage = Path(tempfile.mkdtemp(prefix='.commit-', dir=root))
    try:
        marker = stage / COMPLETE
        _write(marker, _marker(payload))
        if _exists(directory / COMPLETE):
            raise CheckpointError('Dấu hoàn tất vừa xuất hiện ở thư mục checkpoint.')
        marker.rename(directory / COMPLETE)
    finally:
        _delete_owned(root, stage)


def _prune(root, identity, keep):
    retained = 0
    for step, path in _completed(root):
        try:
            _verify(path, step, identity, complete=True)
        except (CheckpointError, OSError):
            continue  # Leave corrupt or unrelated checkpoints for manual inspection.
        if retained < keep:
            retained += 1
        else:
            _delete_owned(root, path)


@checkpoint_io
def verify_checkpoint(checkpoint, identity):
    """Return the verified manifest for a committed Drive checkpoint."""
    directory = _directory(checkpoint)
    step = _step(directory.name)
    if step is None or not _exists(directory / COMPLETE):
        raise CheckpointError('Checkpoint chưa có dấu hoàn tất hợp lệ.')
    return _verify(directory, step, identity, complete=True)[0]


@checkpoint_io
def publish_checkpoint(local_checkpoint, drive_root, identity, *, keep=2, min_free_bytes=0):
    """Stage a finished local checkpoint, verify it, commit it, then prune old copies."""
    identity = _parse_json(_identity(identity))
    if type(keep) is not int or keep < 2:
        raise CheckpointError('Giữ ít nhất checkpoint mới nhất và một bản dự phòng.')
    local = _directory(local_checkpoint)
    step = _step(local.name)
    if step is None:
        raise CheckpointError('Thư mục cục bộ phải có dạng checkpoint-N.')
    manifest = _manifest(local, step, identity)
    payload = _json_bytes(manifest)
    if len(payload) > MAX_METADATA_BYTES:
        raise CheckpointError('Manifest checkpoint quá lớn.')
    root = _directory(drive_root, create=True)
    final = root / _step_name(step)
    if root == local or root.is_relative_to(local) or final == local:
        raise CheckpointError('Checkpoint nguồn và thư mục đích phải tách riêng.')
    if _exists(final):
        _directory(final)
        complete = _exists(final / COMPLETE)
        existing, existing_payload = _verify(final, step, identity, complete=complete)
        if existing != manifest:
            raise CheckpointError('Checkpoint cùng bước đã tồn tại với nội dung khác.')
        if complete:
            return final
        # An interruption after the final rename can be completed only for identical files.
        _space(root, len(_marker(existing_payload)), min_free_bytes)
        _write_complete(root, final, existing_payload)
    else:
        if any(number > step for number, _ in _completed(root)):
            raise CheckpointError('Đã có checkpoint mới hơn trong thư mục đích.')
        _space(root, sum(item['size'] for item in manifest['files'].values()) + len(payload) + 65, min_free_bytes)
        stage = Path(tempfile.mkdtemp(prefix='.staging-', dir=root))
        try:
            _copy_files(local, stage, manifest['files'])
            _write(stage / MANIFEST, payload)
            _verify(stage, step, identity, complete=False)
            _sync_directory(stage)
            if _exists(final):
                raise CheckpointError('Checkpoint cùng bước vừa xuất hiện ở thư mục đích.')
            stage.rename(final)
            _verify(final, step, identity, complete=False)
            _write_complete(root, final, payload)
        finally:
            if _exists(stage):
                _delete_owned(root, stage)
    _sync_directory(final)
    _sync_directory(root)
    _verify(final, step, identity, complete=True)
    _prune(root, identity, keep)
    return final


@checkpoint_io
def restore_checkpoint(drive_root, local_root, identity, *, step=None, min_free_bytes=0):
    """Copy and verify an explicit checkpoint or the latest committed step before loading it."""
    identity = _parse_json(_identity(identity))
    source_root = _directory(drive_root)
    if step is None:
        candidates = _completed(source_root)
        if not candidates:
            raise CheckpointError('Không tìm thấy checkpoint hoàn tất để tiếp tục.')
        step, source = candidates[0]
    else:
        source = _directory(source_root / _step_name(step))
    manifest = verify_checkpoint(source, identity)
    destination_root = _directory(local_root, create=True)
    if destination_root == source_root or destination_root.is_relative_to(source_root):
        raise CheckpointError('Khôi phục cần thư mục cục bộ tách khỏi checkpoint trên Drive.')
    final = destination_root / _step_name(step)
    if _exists(final):
        _verify_files(_directory(final), manifest)
        return final

    _space(destination_root, sum(item['size'] for item in manifest['files'].values()), min_free_bytes)
    stage = Path(tempfile.mkdtemp(prefix='.restore-', dir=destination_root))
    try:
        _copy_files(source, stage, manifest['files'])
        _verify_files(stage, manifest)
        _sync_directory(stage)
        if _exists(final):
            raise CheckpointError('Thư mục khôi phục cùng bước vừa xuất hiện.')
        stage.rename(final)
        _sync_directory(destination_root)
        _verify_files(final, manifest)
    finally:
        if _exists(stage):
            _delete_owned(destination_root, stage)
    return final
