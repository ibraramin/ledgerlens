"""Remote vision-model OCR engines (GLM-OCR and PaddleOCR-VL).

These adapters are dispatched directly by ``ai.ocr.run_ocr_pages`` with the original rendered
page PNG (no RapidOCR preprocessing or spawn pool). Output is normalized to plain OCR lines:

- Markdown responses become ordered plain lines (heading/bold/code markers stripped, markdown
  table separator rows dropped, pipes replaced with three spaces so columns stay parseable);
- JSON list responses of ``{content|label, bbox}`` blocks keep their normalized bounding boxes;
- every line carries ``conf=None`` — these engines do not expose token confidences.

Failures are raised as :class:`OcrEngineError` with a stable ``reason`` so the runner can fall
back to the next engine in the configured chain.
"""

from __future__ import annotations

import base64
import html
import json
import math
import re
import time
from typing import Any, Protocol

import httpx

from ..config import Settings

DEFAULT_PROMPT_VERSION = "vlm-direct-v1"
GLM_PROMPT = "Text Recognition:"
PADDLE_PROMPT = "OCR:"
GLM_OPENAI_PROTOCOL = "openai_chat"
GLM_OLLAMA_PROTOCOL = "ollama_chat"
PADDLE_PROTOCOL = "openai_chat"

_TABLE_SEPARATOR_CELL = re.compile(r"^:?-{1,}:?$")
_HTML_TABLE_TAG_RE = re.compile(
    r"</?(?:table|thead|tbody|tfoot|tr|th|td)\b[^>]*>", re.IGNORECASE
)
_HTML_CELL_TAG_RE = re.compile(r"</?t[hd]\b[^>]*>", re.IGNORECASE)
_HTML_ROW_TAG_RE = re.compile(r"</?tr\b[^>]*>", re.IGNORECASE)
_HTML_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
_CELL_SEP_MARKER = "\x00"
_CELL_SEP_RE = re.compile(rf"{re.escape(_CELL_SEP_MARKER)}+")


class OcrEngineError(Exception):
    """Typed remote OCR failure; ``reason`` is recorded in fallback metadata."""

    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason
        self.message = message or reason


class PageOcrEngine(Protocol):
    name: str

    def cache_identity(self) -> str: ...

    def recognize_page(
        self, png_bytes: bytes, *, timeout_s: float | None = None
    ) -> list[dict[str, Any]]:
        """Return OCR blocks: ``{"text", "bbox", "conf"}`` with normalized bounding boxes."""


# --------------------------------------------------------------------------- parsing


def _strip_code_fence(content: str) -> str:
    text = content.strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _clean_inline(text: str) -> str:
    value = re.sub(r"^\s{0,3}#{1,6}\s+", "", text)
    value = re.sub(r"\*\*(.*?)\*\*", r"\1", value)
    value = re.sub(r"__(.*?)__", r"\1", value)
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = value.replace("**", "").replace("`", "")
    return value.strip()


def _decode_html_entities(text: str) -> str:
    """Decode entities only after tag stripping so escaped tags stay literal text."""
    return html.unescape(text).replace("\u00a0", " ")


def _html_tables_to_lines(content: str) -> str:
    """Turn HTML table cells/rows into column runs and line breaks."""
    if not _HTML_TABLE_TAG_RE.search(content):
        return _decode_html_entities(content)
    text = _HTML_CELL_TAG_RE.sub(_CELL_SEP_MARKER, content)
    text = _CELL_SEP_RE.sub("   ", text)
    text = _HTML_ROW_TAG_RE.sub("\n", text)
    text = _HTML_BREAK_RE.sub("\n", text)
    text = _HTML_TAG_RE.sub("", text)
    return _decode_html_entities(text)


def markdown_to_lines(content: str) -> list[str]:
    """Convert vision-model markdown/HTML-table output into ordered plain OCR lines."""
    lines: list[str] = []
    for raw_line in _html_tables_to_lines(content).splitlines():
        raw = raw_line.strip()
        if not raw:
            continue
        if raw.startswith("```") or raw.startswith("~~~"):
            continue
        if "|" in raw:
            row = raw
            if row.startswith("|"):
                row = row[1:]
            if row.endswith("|"):
                row = row[:-1]
            cells = [cell.strip() for cell in row.split("|")]
            non_empty = [cell for cell in cells if cell]
            if non_empty and all(_TABLE_SEPARATOR_CELL.fullmatch(cell) for cell in non_empty):
                continue
            line = "   ".join(_clean_inline(cell) for cell in cells).strip()
            if line:
                lines.append(line)
            continue
        cleaned = _clean_inline(raw)
        if cleaned:
            lines.append(cleaned)
    return lines


def _normalized_bbox(raw: Any) -> list[float]:
    values: list[float] = []
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        for item in raw:
            try:
                value = float(item)
            except (TypeError, ValueError):
                values = []
                break
            if not math.isfinite(value):
                values = []
                break
            values.append(min(1.0, max(0.0, value)))
    if len(values) != 4:
        return [0.0, 0.0, 1.0, 1.0]
    x0, y0, x1, y1 = values
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


def _parse_json_blocks(content: str) -> list[dict[str, Any]] | None:
    candidate = _strip_code_fence(content)
    if not candidate.startswith("["):
        return None
    try:
        parsed = json.loads(candidate)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, list):
        return None
    blocks: list[dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        text: Any = item.get("content")
        if not isinstance(text, str) or not text.strip():
            text = item.get("label")
        if not isinstance(text, str) or not text.strip():
            text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        bbox = _normalized_bbox(item.get("bbox"))
        for line in markdown_to_lines(text):
            blocks.append({"text": line, "bbox": list(bbox), "conf": None})
    return blocks


def parse_ocr_blocks(content: str) -> list[dict[str, Any]]:
    """Parse remote engine output into normalized OCR blocks."""
    json_blocks = _parse_json_blocks(content)
    if json_blocks is not None:
        return json_blocks
    return [
        {"text": line, "bbox": [0.0, 0.0, 1.0, 1.0], "conf": None}
        for line in markdown_to_lines(content)
    ]


# --------------------------------------------------------------------------- engines


def _openai_chat_content(body: Any) -> str:
    if not isinstance(body, dict):
        raise OcrEngineError("malformed", "OpenAI response is not an object")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise OcrEngineError("malformed", "OpenAI response missing choices")
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif isinstance(part, str):
                parts.append(part)
        return "\n".join(parts)
    raise OcrEngineError("malformed", "OpenAI response missing message content")


class _RemoteOcrEngine:
    name = ""
    protocol = ""
    prompt = ""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = "",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        max_retries: int = 1,
        timeout_s: float = 90.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.model = (model or "").strip()
        self.api_key = (api_key or "").strip()
        self.prompt_version = (prompt_version or "").strip() or DEFAULT_PROMPT_VERSION
        self.max_retries = max(0, int(max_retries))
        self.timeout_s = max(0.1, float(timeout_s))
        headers = {"Content-Type": "application/json", "User-Agent": "ledgerlens"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        self._client = httpx.Client(
            headers=headers,
            timeout=httpx.Timeout(self.timeout_s, connect=min(5.0, self.timeout_s)),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def cache_identity(self) -> str:
        return f"{self.name}:{self.model}:{self.prompt_version}:{self.protocol}"

    def _image_payload(self, png_bytes: bytes) -> tuple[str, str]:
        encoded = base64.b64encode(png_bytes).decode("ascii")
        return encoded, f"data:image/png;base64,{encoded}"

    def _payload(self, png_bytes: bytes) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def _extract_content(self, body: Any) -> str:
        raise NotImplementedError

    def _post(
        self, endpoint: str, payload: dict[str, Any], timeout_s: float | None
    ) -> httpx.Response:
        effective_timeout = max(
            0.1, float(timeout_s if timeout_s is not None else self.timeout_s)
        )
        timeout = httpx.Timeout(effective_timeout, connect=min(5.0, effective_timeout))
        last_reason = "engine_error"
        for attempt in range(self.max_retries + 1):
            try:
                response = self._client.post(endpoint, json=payload, timeout=timeout)
            except httpx.TimeoutException as exc:
                raise OcrEngineError("timeout", f"{self.name} request timed out") from exc
            except httpx.HTTPError as exc:
                raise OcrEngineError(
                    "transport_error", f"{self.name} transport error: {type(exc).__name__}"
                ) from exc
            if response.status_code == 200:
                return response
            last_reason = f"http_{response.status_code}"
            retryable = response.status_code in (408, 429) or 500 <= response.status_code < 600
            if retryable and attempt < self.max_retries:
                time.sleep(min(1.0, 0.1 * (attempt + 1)))
                continue
            raise OcrEngineError(
                last_reason, f"{self.name} returned HTTP {response.status_code}"
            )
        raise OcrEngineError(last_reason, f"{self.name} request failed")

    def recognize_page(
        self, png_bytes: bytes, *, timeout_s: float | None = None
    ) -> list[dict[str, Any]]:
        if not self.base_url or not self.model:
            raise OcrEngineError("config", f"{self.name} base URL and model must be configured")
        endpoint, payload = self._payload(png_bytes)
        response = self._post(endpoint, payload, timeout_s)
        try:
            body = response.json()
        except ValueError as exc:
            raise OcrEngineError("malformed", f"{self.name} returned invalid JSON") from exc
        content = self._extract_content(body)
        if not content.strip():
            raise OcrEngineError("empty", f"{self.name} returned empty content")
        blocks = parse_ocr_blocks(content)
        if not blocks:
            raise OcrEngineError("empty", f"{self.name} returned no OCR lines")
        return blocks


class GlmOcrEngine(_RemoteOcrEngine):
    """GLM-OCR via an OpenAI-compatible ``/v1`` server or native Ollama ``/api/chat``."""

    name = "glm_ocr"
    prompt = GLM_PROMPT

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(base_url=base_url, model=model, **kwargs)
        self.protocol = (
            GLM_OPENAI_PROTOCOL if self.base_url.endswith("/v1") else GLM_OLLAMA_PROTOCOL
        )

    def _payload(self, png_bytes: bytes) -> tuple[str, dict[str, Any]]:
        encoded, data_uri = self._image_payload(png_bytes)
        if self.protocol == GLM_OPENAI_PROTOCOL:
            return (
                f"{self.base_url}/chat/completions",
                {
                    "model": self.model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": self.prompt},
                                {"type": "image_url", "image_url": {"url": data_uri}},
                            ],
                        }
                    ],
                    "temperature": 0,
                    "max_tokens": 2048,
                    "stream": False,
                },
            )
        return (
            f"{self.base_url}/api/chat",
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": self.prompt,
                        "images": [encoded],
                    }
                ],
                "stream": False,
            },
        )

    def _extract_content(self, body: Any) -> str:
        if self.protocol == GLM_OPENAI_PROTOCOL:
            return _openai_chat_content(body)
        if not isinstance(body, dict):
            raise OcrEngineError("malformed", "GLM-OCR response is not an object")
        message = body.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise OcrEngineError("malformed", "GLM-OCR response missing message content")
        return content


class PaddleOcrVlEngine(_RemoteOcrEngine):
    """PaddleOCR-VL via an OpenAI-compatible chat-completions endpoint."""

    name = "paddleocr_vl"
    protocol = PADDLE_PROTOCOL
    prompt = PADDLE_PROMPT

    def _payload(self, png_bytes: bytes) -> tuple[str, dict[str, Any]]:
        _, data_uri = self._image_payload(png_bytes)
        return (
            f"{self.base_url}/chat/completions",
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": self.prompt},
                            {"type": "image_url", "image_url": {"url": data_uri}},
                        ],
                    }
                ],
                "temperature": 0,
                "max_tokens": 2048,
                "stream": False,
            },
        )

    def _extract_content(self, body: Any) -> str:
        return _openai_chat_content(body)


def _prompt_version(settings: Settings) -> str:
    raw = getattr(settings, "ocr_vlm_prompt_version", "")
    return str(raw or "").strip() or DEFAULT_PROMPT_VERSION


def engine_cache_identity(name: str, settings: Settings) -> str:
    """Stable identity for cache keys without constructing an HTTP client."""
    engine_name = str(name or "").strip().lower()
    model = str(getattr(settings, "ocr_vlm_model", "") or "").strip()
    prompt_version = _prompt_version(settings)
    if engine_name == "glm_ocr":
        base_url = str(getattr(settings, "ocr_vlm_base_url", "") or "").strip().rstrip("/")
        protocol = (
            GLM_OPENAI_PROTOCOL if base_url.endswith("/v1") else GLM_OLLAMA_PROTOCOL
        )
        return f"{engine_name}:{model}:{prompt_version}:{protocol}"
    if engine_name == "paddleocr_vl":
        return f"{engine_name}:{model}:{prompt_version}:{PADDLE_PROTOCOL}"
    raise ValueError(f"no remote OCR engine '{name}'")


def get_page_ocr_engine(
    name: str,
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
) -> PageOcrEngine:
    engine_name = str(name or "").strip().lower()
    common: dict[str, Any] = {
        "base_url": settings.ocr_vlm_base_url,
        "model": settings.ocr_vlm_model,
        "api_key": settings.ocr_vlm_api_key,
        "prompt_version": settings.ocr_vlm_prompt_version,
        "max_retries": settings.ocr_vlm_max_retries,
        "timeout_s": settings.ocr_vlm_timeout_s,
        "transport": transport,
    }
    if engine_name == "glm_ocr":
        return GlmOcrEngine(**common)
    if engine_name == "paddleocr_vl":
        return PaddleOcrVlEngine(**common)
    raise ValueError(f"no remote OCR engine '{name}'")


__all__ = [
    "DEFAULT_PROMPT_VERSION",
    "GLM_PROMPT",
    "GlmOcrEngine",
    "OcrEngineError",
    "PADDLE_PROMPT",
    "PageOcrEngine",
    "PaddleOcrVlEngine",
    "engine_cache_identity",
    "get_page_ocr_engine",
    "markdown_to_lines",
    "parse_ocr_blocks",
]
