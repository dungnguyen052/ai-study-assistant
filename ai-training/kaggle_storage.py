"""Durable, versioned checkpoint storage for one private Kaggle run."""

import hashlib
import io
import json
import re
import shutil
import stat
import tempfile
import time
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path, PurePosixPath

from dataset import unique_object

MARKER = 'qwen-kaggle-store.txt'
MARKER_TEXT = b'AI Study Assistant Kaggle V2 checkpoint store'
INDEX = 'run-state.json'
BUNDLE = 'run-state.bin'
LIMIT = 4 * 1024**3
INDEX_LIMIT = 512 * 1024
SUBDIRECTORIES = {'checkpoints', 'validation-adapters', 'adapter', 'reports', 'evaluation'}
RUN_PATTERN = re.compile(r'kaggle-v(?:2|21|i)-[A-Za-z0-9][A-Za-z0-9_-]{0,60}\Z')
AUTO_RUN_PREFIXES = ('kaggle-v21-', 'kaggle-vi-')
DATASET_PATTERN = re.compile(r'([A-Za-z0-9][A-Za-z0-9_-]{0,79})/([a-z0-9][a-z0-9-]{0,79})\Z')
HEX = re.compile(r'[a-f0-9]{64}\Z')


class KaggleRetry(RuntimeError):
    """A bounded poll can retry visibility of a newly uploaded version."""


class KaggleMissing(KaggleRetry):
    """Kaggle did not find this Dataset."""


def file_sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def valid_member(name):
    chunks = PurePosixPath(name).parts
    return (len(chunks) >= 2 and chunks[0] in SUBDIRECTORIES and '/'.join(chunks) == name
            and all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', part) for part in chunks))


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Thư mục lượt Kaggle không hợp lệ.')
    items = {}
    total = 0
    for path in sorted(root.rglob('*')):
        name = path.relative_to(root).as_posix()
        if path.is_symlink() or (path.is_dir() and name.split('/')[0] not in SUBDIRECTORIES):
            raise ValueError('Run chứa đường dẫn ngoài phạm vi lưu checkpoint.')
        if path.is_dir():
            continue
        if not valid_member(name) or not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
            raise ValueError('Run chứa tệp không hợp lệ để lưu checkpoint.')
        size = path.stat().st_size
        total += size
        if total > LIMIT:
            raise ValueError('Run vượt giới hạn dung lượng lưu checkpoint.')
        items[name] = {'size': size, 'sha256': file_sha(path)}
    return items


def read_index(raw, run_id):
    if len(raw) > INDEX_LIMIT:
        raise ValueError('Index checkpoint quá lớn.')
    value = json.loads(raw, object_pairs_hook=unique_object)
    if (not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 1
            or value.get('run_id') != run_id or value.get('state') not in {'initialized', 'complete'}):
        raise ValueError('Dataset checkpoint thuộc lượt khác hoặc không có index hợp lệ.')
    if value['state'] == 'initialized':
        if set(value) != {'version', 'run_id', 'state'}:
            raise ValueError('Index khởi tạo không hợp lệ.')
        return value
    files = value.get('files')
    if (set(value) != {'version', 'run_id', 'state', 'bundle', 'files'}
            or not isinstance(files, dict) or not files
            or any(not valid_member(name) or not valid_file_entry(entry) for name, entry in files.items())
            or sum(entry['size'] for entry in files.values()) > LIMIT
            or not valid_file_entry(value['bundle'])):
        raise ValueError('Index checkpoint hoặc fingerprint không hợp lệ.')
    return value


def valid_file_entry(entry):
    return (isinstance(entry, dict) and set(entry) == {'size', 'sha256'}
            and type(entry['size']) is int and 0 < entry['size'] <= LIMIT
            and isinstance(entry['sha256'], str) and HEX.fullmatch(entry['sha256']) is not None)


def unpack_bundle(bundle, destination, index):
    if bundle.stat().st_size != index['bundle']['size'] or file_sha(bundle) != index['bundle']['sha256']:
        raise ValueError('Checksum bundle trên Kaggle không khớp index.')
    if shutil.disk_usage(destination).free < sum(x['size'] for x in index['files'].values()):
        raise RuntimeError('Ổ làm việc Kaggle không đủ chỗ khôi phục checkpoint.')
    with zipfile.ZipFile(bundle) as archive:
        entries = archive.infolist()
        if len(entries) != len(index['files']) or {item.filename for item in entries} != set(index['files']):
            raise ValueError('Bundle checkpoint chứa tệp lặp hoặc ngoài index.')
        for item in entries:
            expected = index['files'][item.filename]
            if (item.is_dir() or item.file_size != expected['size']
                    or stat.S_IFMT(item.external_attr >> 16) not in {0, stat.S_IFREG}):
                raise ValueError('Bundle checkpoint chứa tệp hoặc kích thước không hợp lệ.')
            target = destination.joinpath(*PurePosixPath(item.filename).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as incoming, target.open('xb') as output:
                shutil.copyfileobj(incoming, output, length=1024**2)
            if target.stat().st_size != expected['size'] or file_sha(target) != expected['sha256']:
                raise ValueError('SHA-256 của tệp checkpoint không khớp.')
    if inventory(destination) != index['files']:
        raise ValueError('Bản checkpoint đã khôi phục không khớp index.')


def run_dataset_slug(run_id):
    prefix = 'qwen-vi-' if run_id.startswith('kaggle-vi-') else 'qwen-v21-'
    return prefix + hashlib.sha256(run_id.encode()).hexdigest()[:20]


def remote_call(operation, *, action='gọi API'):
    # The SDK can include signed URLs or credentials in error text and logs.
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return operation()
    except Exception as error:  # noqa: BLE001 - Sanitize the SDK boundary, including signed-URL errors.
        status = getattr(getattr(error, 'response', None), 'status_code', None)
        if status is None:
            status = getattr(error, 'status_code', getattr(error, 'status', None))
        code = f'HTTP {status}' if type(status) is int and 100 <= status <= 599 else 'SDK không cung cấp mã HTTP'
        message = f'Kaggle {action} ({code})'
        if status == 404:
            raise KaggleMissing(f'{message}. Dataset hoặc version không tồn tại hoặc không truy cập được.') from None
        if status in (409, 425, 429, 500, 502, 503, 504):
            raise KaggleRetry(f'{message}. Xung đột, giới hạn API hoặc lỗi tạm thời.') from None
        if status in (401, 403):
            raise RuntimeError(f'{message}. Kiểm tra Secret, quyền của tài khoản và quyền cho thao tác này.') from None
        raise RuntimeError(f'{message} thất bại. Kiểm tra cấu hình Dataset, Secret và Internet.') from None


def sdk_error_message(action, error):
    # Payload-only SDK errors carry no HTTP status. Emit only fixed descriptions.
    text = str(error).casefold()
    for terms, reason in (
        (('permission denied', 'access denied', 'forbidden', 'unauthorized'), 'API từ chối quyền'),
        (('quota', 'rate limit', 'too many requests', 'storage limit'), 'đạt giới hạn API hoặc dung lượng'),
        (('already in use', 'already exists'), 'slug đã được sử dụng'),
        (('not found', 'does not exist'), 'không tìm thấy Dataset hoặc version'),
    ):
        if any(term in text for term in terms):
            return f'Kaggle {action}: {reason} (SDK không cung cấp mã HTTP).'
    return f'Kaggle {action}: phản hồi báo lỗi (SDK không cung cấp mã HTTP).'


class KaggleDataset:
    def __init__(self, reference, owner, slug, api):
        self.reference = reference
        self.owner = owner
        self.slug = slug
        self.api = api

    def head(self):
        from kagglesdk.datasets.types.dataset_api_service import ApiGetDatasetRequest

        def get():
            request = ApiGetDatasetRequest()
            request.owner_slug, request.dataset_slug = self.owner, self.slug
            with self.api.build_kaggle_client() as client:
                return client.datasets.dataset_api_client.get_dataset(request)

        response = remote_call(get, action='kiểm tra Dataset và chủ sở hữu')
        if response.is_private is not True or response.ref.casefold() != self.reference.casefold():
            raise ValueError('Chỉ sử dụng Dataset checkpoint riêng tư của tài khoản đã xác thực.')
        version = response.current_version_number
        if type(version) is not int or version < 1:
            raise KaggleRetry('Kaggle chưa cung cấp version Dataset hoàn chỉnh.')
        return version

    def files(self, version):
        action = f'liệt kê tệp version {version}'
        result = remote_call(lambda: self.api.dataset_list_files(f'{self.reference}/{version}'), action=action)
        if result.error_message:
            raise KaggleRetry(sdk_error_message(action, result.error_message))
        if result.next_page_token:
            raise ValueError('Dataset checkpoint chứa tệp ngoài quy trình lưu.')
        return {item.name: item.total_bytes for item in result.dataset_files}

    def download(self, version, name, folder, limit):
        remote_call(lambda: self.api.dataset_download_file(
            f'{self.reference}/{version}', name, path=str(folder), force=True, quiet=True, unzip=False,
        ), action=f'tải tệp checkpoint version {version}')
        target = folder / name
        if not target.exists():
            # Kaggle can wrap a single large download into a ZIP even for a binary Dataset file.
            wrapped = folder / (name + '.zip')
            if not wrapped.is_file() or wrapped.stat().st_size > limit + 1024**2:
                raise KaggleRetry('Tệp version Kaggle chưa tải được.')
            with zipfile.ZipFile(wrapped) as archive:
                entries = archive.infolist()
                if len(entries) != 1 or entries[0].filename != name or entries[0].file_size > limit:
                    raise ValueError('Kaggle trả về gói tệp không đúng yêu cầu.')
                with archive.open(entries[0]) as incoming, target.open('xb') as output:
                    shutil.copyfileobj(incoming, output, length=1024**2)
            wrapped.unlink()
        if target.is_symlink() or not target.is_file() or not 0 < target.stat().st_size <= limit:
            raise ValueError('Tệp version Kaggle rỗng hoặc vượt giới hạn.')
        return target

    def upload(self, folder, run_id):
        (folder / 'dataset-metadata.json').write_bytes(json_bytes({'id': self.reference}))
        release = 'V2.1' if run_id.startswith('kaggle-v21-') else 'VI' if run_id.startswith('kaggle-vi-') else 'V2'
        action = 'tạo version kho checkpoint'
        result = remote_call(lambda: self.api.dataset_create_version(
            str(folder), f'Qwen Tutor {release} {run_id}', quiet=True, convert_to_csv=False,
            delete_old_versions=False, dir_mode='skip',
        ), action=action)
        if result is None or result.error or (getattr(result, 'status', '') or '').casefold() not in ('', 'ok'):
            raise RuntimeError(sdk_error_message(action, getattr(result, 'error', None)))

    def create_private(self, folder):
        (folder / MARKER).write_bytes(MARKER_TEXT + b'\n')
        (folder / 'dataset-metadata.json').write_bytes(json_bytes({
            'id': self.reference,
            'title': 'Qwen Tutor V2.1 private checkpoints',
            'description': 'Private run artifacts. Existing rights apply. No new license is granted.',
            'licenses': [{'name': 'other'}],
        }))
        action = 'tạo Private Dataset'
        result = remote_call(lambda: self.api.dataset_create_new(
            str(folder), public=False, quiet=True, convert_to_csv=False, dir_mode='skip',
        ), action=action)
        if result is None or result.error or (getattr(result, 'status', '') or '').casefold() not in ('', 'ok'):
            raise RuntimeError(sdk_error_message(action, getattr(result, 'error', None)))


class KaggleRunStore:
    def __init__(self, remote, scratch, *, auto_create=False):
        self.remote = remote
        self.scratch = scratch
        self.auto_create = auto_create
        self.version = None
        self.run_id = None

    @classmethod
    def from_secret(cls, reference, scratch, *, run_id=None):
        reference = reference.strip()
        automatic = reference == 'auto'
        match = DATASET_PATTERN.fullmatch(reference)
        if automatic and (not run_id or not RUN_PATTERN.fullmatch(run_id) or not run_id.startswith(AUTO_RUN_PREFIXES)):
            raise ValueError('Tạo Dataset checkpoint tự động chỉ dành cho RUN_ID Kaggle V2.1 hoặc kaggle-vi-.')
        if not automatic and not match:
            raise ValueError('Dataset checkpoint cần định danh owner/slug.')

        def connect():
            from kaggle.api.kaggle_api_extended import KaggleApi
            from kaggle_secrets import UserSecretsClient
            from kagglesdk import KaggleClient
            from kagglesdk.security.types.oauth_service import IntrospectTokenRequest

            secret = UserSecretsClient().get_secret('KAGGLE_API_TOKEN')
            if not secret or not secret.strip():
                raise ValueError('Empty Kaggle Secret.')
            request = IntrospectTokenRequest()
            request.token = secret
            with KaggleClient(api_token=secret) as client:
                identity = client.security.oauth_client.introspect_token(request)
            if not identity.active or not identity.username or (match and identity.username.casefold() != match[1].casefold()):
                return None
            api = KaggleApi()
            api.config_values = {api.CONFIG_NAME_USER: identity.username, api.CONFIG_NAME_TOKEN: secret}
            return api, identity.username

        resolved = remote_call(connect, action='xác thực Secret KAGGLE_API_TOKEN')
        if resolved is None:
            raise ValueError('Kaggle Secret cần thuộc chủ sở hữu của Dataset checkpoint.')
        api, username = resolved
        if automatic:
            slug = run_dataset_slug(run_id)
            reference = f'{username}/{slug}'
            match = DATASET_PATTERN.fullmatch(reference)
            if not match:
                raise ValueError('Định danh Dataset tự động không hợp lệ.')
        else:
            reference = f'{username}/{match[2]}'
        return cls(KaggleDataset(reference, username, match[2], api), scratch, auto_create=automatic)

    def prepare_version(self, mode):
        try:
            return self.remote.head()
        except KaggleMissing:
            if not self.auto_create or mode != 'NEW_RUN':
                raise
        with tempfile.TemporaryDirectory(prefix='kaggle-create-', dir=self.scratch) as temporary:
            self.remote.create_private(Path(temporary))
        deadline = time.monotonic() + 600
        last_error = None
        while time.monotonic() < deadline:
            try:
                version = self.remote.head()
                if version != 1:
                    raise ValueError('Dataset mới có version ngoài dự kiến.')
                if set(self.remote.files(version)) == {MARKER}:
                    return version
            except KaggleRetry as error:
                last_error = error
            time.sleep(8)
        raise RuntimeError(f'Kaggle chưa xác nhận Dataset checkpoint mới. {last_error or ""}'.strip())

    def read_remote_index(self, version, run_id, files, folder):
        raw = self.remote.download(version, INDEX, folder, INDEX_LIMIT).read_bytes()
        value = read_index(raw, run_id)
        expected = {INDEX: len(raw)}
        if value['state'] == 'complete':
            expected[BUNDLE] = value['bundle']['size']
        if expected != files:
            raise KaggleRetry('Kích thước hoặc danh sách tệp remote chưa khớp index.')
        return value

    def prepare(self, run, *, mode, require_fresh=False):
        if not RUN_PATTERN.fullmatch(run.name):
            raise ValueError('Chỉ tiếp nhận RUN_ID Kaggle V2 hoặc V2.1.')
        if mode == 'NEW_RUN' and (run.exists() or run.is_symlink()):
            raise ValueError('RUN_ID đã có trong phiên. Chọn RESUME hoặc mở một phiên mới.')
        self.run_id = run.name
        self.version = self.prepare_version(mode)
        if self.auto_create:
            print(f'Private checkpoint Dataset: {self.remote.reference}', flush=True)
        files = self.remote.files(self.version)
        with tempfile.TemporaryDirectory(prefix='kaggle-state-', dir=self.scratch) as temporary:
            folder = Path(temporary)
            if mode == 'NEW_RUN':
                if require_fresh and (self.version != 1 or set(files) != {MARKER}):
                    raise ValueError(f'Lượt bổ sung mới cần Private Dataset riêng, version 1 chỉ chứa {MARKER}.')
                if self.version == 1 and set(files) == {MARKER}:
                    marker = self.remote.download(self.version, MARKER, folder, 512)
                    if marker.read_bytes().rstrip(b'\r\n') != MARKER_TEXT:
                        raise ValueError('Tệp khởi tạo Dataset checkpoint không hợp lệ.')
                    with tempfile.TemporaryDirectory(prefix='kaggle-reserve-', dir=self.scratch) as staging:
                        self.commit(Path(staging), {'version': 1, 'run_id': self.run_id, 'state': 'initialized'})
                elif self.read_remote_index(self.version, self.run_id, files, folder)['state'] != 'initialized':
                    raise ValueError('Dataset có checkpoint. Dùng RESUME với RUN_ID đã lưu.')
                return
            if mode not in {'RESUME', 'EVALUATE_ONLY'} or INDEX not in files:
                raise ValueError('Dataset chưa có checkpoint remote đã hoàn tất.')
            index = self.read_remote_index(self.version, self.run_id, files, folder)
            if index['state'] != 'complete':
                raise ValueError('Chưa có bước được lưu lên Kaggle. Khởi chạy lại NEW_RUN với cùng RUN_ID.')
            if run.exists():
                if inventory(run) != index['files']:
                    raise ValueError('Lượt cục bộ khác version đã xác minh. Mở phiên Kaggle mới để khôi phục.')
            else:
                bundle = self.remote.download(self.version, BUNDLE, folder, index['bundle']['size'])
                with tempfile.TemporaryDirectory(prefix='kaggle-restore-', dir=run.parent) as staging:
                    destination = Path(staging) / run.name
                    destination.mkdir()
                    unpack_bundle(bundle, destination, index)
                    destination.rename(run)
        print(f'Đã xác minh trạng thái Kaggle Dataset version {self.version}.', flush=True)

    def commit(self, folder, index):
        if self.remote.head() != self.version:
            raise ValueError('Dataset checkpoint vừa đổi version. Dùng một notebook ghi cho mỗi lượt.')
        payload = json_bytes(index)
        if len(payload) > INDEX_LIMIT:
            raise ValueError('Index checkpoint vượt giới hạn.')
        (folder / INDEX).write_bytes(payload)
        self.remote.upload(folder, self.run_id)
        expected_version = self.version + 1
        deadline = time.monotonic() + 600
        last_error = None
        while time.monotonic() < deadline:
            try:
                version = self.remote.head()
                if version > expected_version:
                    raise ValueError('Phát hiện version đồng thời. Không xác nhận checkpoint này.')
                if version == expected_version:
                    files = self.remote.files(version)
                    with tempfile.TemporaryDirectory(prefix='kaggle-confirm-', dir=self.scratch) as temporary:
                        if self.read_remote_index(version, self.run_id, files, Path(temporary)) != index:
                            raise ValueError('Version Kaggle không khớp checkpoint vừa tải.')
                    self.version = version
                    print(f'Đã xác nhận checkpoint private Dataset version {version} ({index["state"]}).', flush=True)
                    return
            except KaggleRetry as error:
                last_error = error
            time.sleep(8)
        raise RuntimeError(f'Kaggle chưa xác nhận version mới. {last_error or ""}'.strip())

    def publish(self, run):
        if self.run_id != run.name or self.version is None:
            raise ValueError('Lượt chưa được liên kết với Dataset checkpoint riêng.')
        files = inventory(run)
        if not files:
            raise ValueError('Không lưu version với checkpoint rỗng.')
        if shutil.disk_usage(self.scratch).free < sum(meta['size'] for meta in files.values()) + 1024**2:
            raise RuntimeError('Ổ tạm Kaggle không đủ chỗ đóng gói checkpoint.')
        with tempfile.TemporaryDirectory(prefix='kaggle-upload-', dir=self.scratch) as temporary:
            folder = Path(temporary)
            bundle = folder / BUNDLE
            with zipfile.ZipFile(bundle, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                for name in files:
                    archive.write(run.joinpath(*PurePosixPath(name).parts), name)
            index = {
                'version': 1, 'run_id': self.run_id, 'state': 'complete', 'files': files,
                'bundle': {'size': bundle.stat().st_size, 'sha256': file_sha(bundle)},
            }
            self.commit(folder, index)
