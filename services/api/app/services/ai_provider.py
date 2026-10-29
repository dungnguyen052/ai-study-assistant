import math
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings


class AIServiceError(RuntimeError):
    """Sanitized provider failure safe to expose through the API."""


class AIQuotaError(AIServiceError):
    pass


class AIProvider(Protocol):
    def embed_document(self, content: str, title: str) -> list[float]: ...
    def embed_query(self, content: str) -> list[float]: ...
    def generate(self, system_instruction: str, prompt: str) -> str: ...


class GeminiProvider:
    def __init__(self):
        settings = get_settings()
        if not settings.ai_enabled:
            raise AIServiceError('AI chưa được cấu hình trên máy chủ.')
        from google import genai
        from google.genai import types

        self.settings = settings
        self.types = types
        self.client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=int(settings.ai_request_timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(
                    attempts=3,
                    initial_delay=1.0,
                    max_delay=4.0,
                    exp_base=2.0,
                    jitter=0.2,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                ),
            ),
        )

    def _embedding(self, content: str) -> list[float]:
        try:
            result = self.client.models.embed_content(
                model=self.settings.embedding_model,
                contents=content,
                config=self.types.EmbedContentConfig(
                    output_dimensionality=self.settings.embedding_dimensions,
                ),
            )
            values = list(result.embeddings[0].values)
        except Exception as exc:
            self._raise_sanitized(exc)
        if len(values) != self.settings.embedding_dimensions or not all(math.isfinite(value) for value in values):
            raise AIServiceError('Dịch vụ AI trả về vector không hợp lệ.')
        return values

    def embed_document(self, content: str, title: str) -> list[float]:
        return self._embedding(f'title: {title or "none"} | text: {content}')

    def embed_query(self, content: str) -> list[float]:
        return self._embedding(f'task: question answering | query: {content}')

    def generate(self, system_instruction: str, prompt: str) -> str:
        try:
            response = self.client.models.generate_content(
                model=self.settings.llm_model,
                contents=prompt,
                config=self.types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.2,
                    max_output_tokens=self.settings.ai_max_output_tokens,
                ),
            )
            text = (response.text or '').strip()
        except Exception as exc:
            self._raise_sanitized(exc)
        if not text:
            raise AIServiceError('Dịch vụ AI không trả về nội dung.')
        return text

    @staticmethod
    def _raise_sanitized(exc: Exception):
        code = getattr(exc, 'status_code', None) or getattr(exc, 'code', None)
        if code == 429 or str(code).upper() in {'RESOURCE_EXHAUSTED', 'TOO_MANY_REQUESTS'}:
            raise AIQuotaError('Dịch vụ AI đang vượt quota. Vui lòng thử lại sau.') from exc
        raise AIServiceError('Dịch vụ AI tạm thời không khả dụng. Vui lòng thử lại.') from exc


@lru_cache
def get_ai_provider() -> AIProvider:
    return GeminiProvider()
