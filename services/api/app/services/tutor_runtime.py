"""Nối TutorEngine với server model nội bộ (llama.cpp, API kiểu OpenAI) và cấu hình chọn adapter.

- Một server phục vụ cả Base và adapter: mỗi request đặt scale của LoRA (final = 1, base = 0).
- Chỉ gọi địa chỉ loopback đã kiểm tra trong Settings. Không ghi nội dung câu hỏi/học liệu vào log.
- Lỗi mạng, timeout, HTTP lỗi hoặc phản hồi hỏng đều thành RuntimeError để TutorEngine chuyển sang Base
  (với adapter) hoặc API trả 503 thân thiện.
"""

import hashlib
import json
import logging
import socket
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler

from app.core.config import Settings
from app.services.tutor_engine import MODEL_ID, MODEL_REVISION, ModelChoice, TutorEngine

logger = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 1024 * 1024


class LlamaCppTutorModel:
    def __init__(self, base_url: str, *, api_key: str | None, timeout: float, max_tokens: int, lora_id: int = 0):
        self.endpoint = f'{base_url.rstrip("/")}/v1/chat/completions'
        self.api_key = api_key
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.lora_id = lora_id
        # Không đi qua proxy hệ thống: server model luôn ở loopback.
        self.opener = build_opener(ProxyHandler({}))

    def __call__(self, model: ModelChoice, messages: list[dict[str, str]]) -> str:
        body = {
            'messages': messages,
            'temperature': 0,
            'top_p': 1,
            'max_tokens': self.max_tokens,
            'stream': False,
            'lora': [{'id': self.lora_id, 'scale': 1.0 if model == 'final' else 0.0}],
        }
        headers = {'Content-Type': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'
        request = Request(self.endpoint, data=json.dumps(body, ensure_ascii=False).encode('utf-8'), headers=headers,
                          method='POST')
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            logger.warning('Server model trả HTTP %s cho biến thể %s.', error.code, model)
            raise RuntimeError(f'Server model trả HTTP {error.code}.') from None
        except (URLError, TimeoutError, socket.timeout, ConnectionError) as error:
            logger.warning('Không gọi được server model (%s) cho biến thể %s.', type(error).__name__, model)
            raise RuntimeError('Không kết nối được server model.') from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise RuntimeError('Phản hồi server model quá lớn.')
        try:
            data = json.loads(raw)
            content = data['choices'][0]['message']['content']
        except (ValueError, KeyError, IndexError, TypeError):
            raise RuntimeError('Phản hồi server model không đúng định dạng.') from None
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError('Server model trả nội dung rỗng.')
        return content


def load_selection(path: str | None) -> tuple[dict | None, str | None]:
    """Đọc tệp chấp nhận adapter. Trả (selection, sha256 của training-manifest) hoặc (None, None) để dùng Base."""
    if not path:
        return None, None
    try:
        file = Path(path)
        selection = json.loads(file.read_text(encoding='utf-8'))
        manifest = Path(selection['training_manifest_path'])
        if not manifest.is_absolute():
            manifest = file.parent / manifest
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning('Không đọc được tệp chọn adapter; Tutor dùng Base.')
        return None, None
    if not isinstance(selection, dict):
        return None, None
    return selection, digest


def build_tutor_engine(settings: Settings) -> TutorEngine | None:
    if not settings.tutor_enabled:
        return None
    key = settings.tutor_llm_api_key.get_secret_value() if settings.tutor_llm_api_key else None
    model = LlamaCppTutorModel(settings.tutor_llm_url, api_key=key, timeout=settings.tutor_timeout_seconds,
                               max_tokens=settings.tutor_max_tokens, lora_id=settings.tutor_lora_id)
    selection, digest = load_selection(settings.tutor_selection_path)
    engine = TutorEngine(model, selection=selection, final_manifest_sha256=digest)
    logger.info('AI Tutor bật: %s %s, biến thể mặc định %s.', MODEL_ID, MODEL_REVISION[:8], engine.model)
    return engine
