"""Find and verify the pinned specialized dataset on a Kaggle Input mount."""

import io
import json
import os
import re
import stat
import zipfile
from pathlib import Path

from dataset import invalid_constant, unique_object
from train_sft import digest_bytes
from training_repair_data import emit

MANIFEST = 'manifest.json'
DATA_FILES = frozenset(('train.jsonl', 'validation.jsonl', 'validation_cases.jsonl', 'holdout.jsonl'))
MAX_ARCHIVE_BYTES = 32 * 1024**2
MAX_CONTENT_BYTES = 16 * 1024**2
MAX_MANIFEST_BYTES = 4 * 1024**2
MAX_DISCOVERY_DEPTH = 5
SHA256 = re.compile(r'[a-f0-9]{64}\Z')
MEMBER = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}\Z')


def _linked(path):
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _read_file(path, maximum):
    if _linked(path) or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError(f'{path.name}: thiếu tệp hoặc dung lượng hay kiểu tệp không hợp lệ.')
    with path.open('rb') as stream:
        data = stream.read(maximum + 1)
    if not data or len(data) > maximum:
        raise ValueError(f'{path.name}: tệp rỗng hoặc vượt giới hạn.')
    return data


def _alias(name):
    return name.removesuffix('l')


def _has_data_file(name, files):
    return name in files or _alias(name) in files


def _find_candidate(directory, files, archive_name):
    if archive_name in files:
        return directory / archive_name
    if MANIFEST in files and all(_has_data_file(name, files) for name in DATA_FILES):
        return directory
    return None


def discover_input(root, override, *, archive_name, expected_manifest_sha256):
    """Return one explicitly selected or unambiguously discovered dataset path."""
    root = Path(root).resolve(strict=True)
    if override:
        selected = Path(override)
        if not selected.is_absolute() or not selected.is_relative_to(root):
            raise ValueError('Chọn tệp ZIP hoặc thư mục bên dưới /kaggle/input.')
        parts = selected.relative_to(root).parts
        if not parts or '..' in parts:
            raise ValueError('Chọn một Kaggle Input cụ thể bên dưới /kaggle/input.')
        for index in range(1, len(parts) + 1):
            if _linked(root.joinpath(*parts[:index])):
                raise ValueError('Không dùng liên kết cho đường dẫn Kaggle Input.')
        if selected.is_file() and selected.name == archive_name:
            return selected
        if selected.is_dir():
            candidate = _find_candidate(selected, {item.name for item in selected.iterdir() if item.is_file()},
                                        archive_name)
            if candidate is not None and not _linked(candidate):
                return candidate
        raise ValueError('INPUT_DATASET_DIR không chứa ZIP hoặc cấu trúc dataset chuyên biệt.')

    candidates = []
    for current, directories, files in os.walk(root, followlinks=False):
        folder = Path(current)
        if len(folder.relative_to(root).parts) >= MAX_DISCOVERY_DEPTH:
            directories.clear()
        else:
            directories[:] = [name for name in directories if not _linked(folder / name)]
        if folder == root:
            continue
        candidate = _find_candidate(folder, files, archive_name)
        if candidate is None or _linked(candidate):
            continue
        if candidate == folder:
            try:
                if digest_bytes(_read_file(folder / MANIFEST, MAX_MANIFEST_BYTES)) != expected_manifest_sha256:
                    continue
            except (OSError, ValueError):
                continue
        candidates.append(candidate)
    if len(candidates) != 1:
        raise ValueError('Gắn đúng một ZIP hoặc dataset đã giải nén phù hợp, hoặc chọn INPUT_DATASET_DIR.')
    return candidates[0]


def _manifest(raw, expected):
    if not isinstance(expected, str) or not SHA256.fullmatch(expected) or digest_bytes(raw) != expected:
        raise ValueError('SHA-256 manifest dataset khác bản đã ghim trong notebook.')
    manifest = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    checksums = manifest.get('sha256') if isinstance(manifest, dict) else None
    if (not isinstance(checksums, dict) or not DATA_FILES <= checksums.keys() or MANIFEST in checksums
            or any(not MEMBER.fullmatch(name) or not isinstance(value, str) or not SHA256.fullmatch(value)
                   for name, value in checksums.items())):
        raise ValueError('Manifest dataset thiếu thành phần hoặc checksum hợp lệ.')
    return manifest


def _zip_contents(path, expected_zip, expected_manifest):
    data = _read_file(path, MAX_ARCHIVE_BYTES)
    zip_hash = digest_bytes(data)
    if not isinstance(expected_zip, str) or not SHA256.fullmatch(expected_zip) or zip_hash != expected_zip:
        raise ValueError('SHA-256 ZIP đầu vào khác bản đã ghim trong notebook.')
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        entries = package.infolist()
        if (len(entries) != len({entry.filename for entry in entries})
                or sum(entry.file_size for entry in entries) > MAX_CONTENT_BYTES
                or any(entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16) for entry in entries)):
            raise ValueError('ZIP dataset có thành phần trùng, không hợp lệ hoặc vượt giới hạn.')
        if MANIFEST not in package.namelist() or package.getinfo(MANIFEST).file_size > MAX_MANIFEST_BYTES:
            raise ValueError('ZIP dataset thiếu manifest hợp lệ.')
        manifest = _manifest(package.read(MANIFEST), expected_manifest)
        if set(package.namelist()) != {*manifest['sha256'], MANIFEST}:
            raise ValueError('Thành phần trong ZIP không khớp manifest dataset.')
        return manifest, {name: package.read(name) for name in manifest['sha256']}, zip_hash


def _directory_contents(path, expected_manifest):
    raw_manifest = _read_file(path / MANIFEST, MAX_MANIFEST_BYTES)
    manifest = _manifest(raw_manifest, expected_manifest)
    files = {item.name for item in path.iterdir()}
    remaining = MAX_CONTENT_BYTES - len(raw_manifest)
    payload = {}
    for name, checksum in manifest['sha256'].items():
        alias = _alias(name) if name in DATA_FILES else None
        if name in files and alias in files:
            raise ValueError(f'{name}: tồn tại đồng thời hai tên thành phần dataset.')
        use_alias = alias in files
        blob = _read_file(path / (alias if use_alias else name), remaining)
        remaining -= len(blob)
        if use_alias and digest_bytes(blob) != checksum:
            # Accept alternate JSON array serialization only when it reconstructs the exact pinned JSONL.
            try:
                rows = json.loads(blob.decode('utf-8-sig'), object_pairs_hook=unique_object,
                                  parse_constant=invalid_constant)
                if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                    raise ValueError
                blob = emit(rows)
            except (UnicodeError, RecursionError, ValueError):
                raise ValueError(f'{alias}: nội dung không khớp checksum hoặc mảng JSON hợp lệ.') from None
        payload[name] = blob
    return manifest, payload


def read_input(path, *, expected_zip_sha256, expected_manifest_sha256):
    """Return canonical component bytes and evidence for the input representation actually used."""
    path = Path(path)
    if _linked(path):
        raise ValueError('Không dùng liên kết cho dataset.')
    if path.is_dir():
        manifest, payload = _directory_contents(path, expected_manifest_sha256)
        input_kind, zip_hash = 'directory', None
    else:
        manifest, payload, zip_hash = _zip_contents(path, expected_zip_sha256, expected_manifest_sha256)
        input_kind = 'zip'
    for name, checksum in manifest['sha256'].items():
        if digest_bytes(payload[name]) != checksum:
            raise ValueError(f'{name}: SHA-256 thành phần không khớp manifest dataset.')
    proof = {'input_kind': input_kind, 'zip_sha256': zip_hash, 'manifest_sha256': expected_manifest_sha256,
             'dataset_fingerprint': expected_manifest_sha256, 'verified_components': len(payload)}
    return manifest, payload, proof
