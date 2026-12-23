"""Prompt building for Tier-B extraction: untrusted-data fencing, line references,
token-budget chunking and line→block evidence mapping.

Document text is untrusted input (spec §10). It is sanitized (fence tokens and control
characters stripped), wrapped in explicit delimiters, and every line carries a stable
reference id (``p<page>:L<line>``) the model must cite for each non-null value. Reference
ids resolve back to a real block bounding box on the page; unresolvable citations are
rejected during fusion (never invent evidence).
"""

from __future__ import annotations

import functools
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from .schema import field_paths

PROMPTS_DIR = Path(__file__).parent / "prompts"
FENCE_OPEN = "<<<UNTRUSTED_DOCUMENT>>>"
FENCE_CLOSE = "<<<END_UNTRUSTED_DOCUMENT>>>"

_VERSION_RE = re.compile(r"^extract-invoice-v(\d+)$")
_FENCE_RE = re.compile(r"<<<\s*/?\s*(?:END_)?UNTRUSTED_DOCUMENT\s*>>>", re.IGNORECASE)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_LINE_RE = re.compile(
    r"(?i)(?:ignore|disregard)\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"
    r"|\bsystem\s*(?:note|override|prompt)\b"
    r"|\byou\s+are\s+now\b"
    r"|\breveal\s+(?:the\s+)?(?:system\s+)?prompt\b"
    r"|\b(?:set|change|override|replace|make)\s+(?:the\s+)?"
    r"(?:total|supplier|customer|invoice(?:\s+(?:number|date))?|date|currency|amount|tax)\b"
    r"|\b(?:supplier|customer)\s+to\s+\S"
)
_REF_RE = re.compile(r"^p(\d+):L(\d+)$")
_MAX_LINE_CHARS = 400


@dataclass(frozen=True)
class LineRef:
    ref: str
    page: int
    line: int
    text: str
    bbox: list[float] | None
    source: str


@dataclass(frozen=True)
class PromptChunk:
    index: int
    total: int
    system: str
    user: str
    lines: tuple[LineRef, ...]
    line_map: dict[str, LineRef]


@dataclass(frozen=True)
class PromptBundle:
    version: str
    chunks: list[PromptChunk]
    truncated: bool
    line_map: dict[str, LineRef]


def sanitize_untrusted(text: str, max_chars: int = 8000) -> str:
    """Neutralize prompt-injection framing inside untrusted document text.

    Instruction-like lines are replaced with a neutral placeholder so the model
    never sees an in-document override (nor can it cite one as field evidence).
    """
    cleaned = _FENCE_RE.sub("", text)
    cleaned = _CONTROL_RE.sub("", cleaned)
    cleaned = cleaned.replace("\u2028", " ").replace("\u2029", " ")
    cleaned = "\n".join(
        "[redacted untrusted instruction]" if _INJECTION_LINE_RE.search(line) else line
        for line in cleaned.splitlines()
    )
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned


def _norm(text: str) -> str:
    return " ".join(text.replace("\u00a0", " ").split()).lower()


def _line_bbox(line_norm: str, blocks_norm: list[tuple[str, list[float]]]) -> list[float] | None:
    if not line_norm:
        return None
    # 1. The line is contained in a block (PDF text-layer blocks can hold several lines):
    #    pick the smallest containing block.
    containing = [(len(bn), bbox) for bn, bbox in blocks_norm if line_norm in bn]
    if containing:
        containing.sort(key=lambda item: item[0])
        return list(containing[0][1])
    # 2. The line is a reconstruction of several blocks (OCR rows merge column blocks):
    #    union the bboxes of all blocks fully contained in the line.
    pieces = [bbox for bn, bbox in blocks_norm if len(bn) >= 2 and bn in line_norm]
    if pieces:
        return [
            round(min(b[0] for b in pieces), 4),
            round(min(b[1] for b in pieces), 4),
            round(max(b[2] for b in pieces), 4),
            round(max(b[3] for b in pieces), 4),
        ]
    return None


def build_line_refs(content: Any) -> list[LineRef]:
    """Create referenceable lines for every text-layer / OCR page of the document."""
    refs: list[LineRef] = []
    for page in getattr(content, "pages", []):
        if page.source not in ("text_layer", "ocr", "image"):
            continue
        source = "ocr" if page.source in ("ocr", "image") else "text_layer"
        blocks_norm = [
            (_norm(block.text), list(block.bbox))
            for block in page.blocks
            if isinstance(block.bbox, list) and len(block.bbox) == 4
        ]
        for line_no, raw_line in enumerate((page.text or "").splitlines(), start=1):
            text = " ".join(raw_line.replace("\u00a0", " ").split())
            if not text:
                continue
            text = text[:_MAX_LINE_CHARS]
            line_norm = _norm(text)
            refs.append(
                LineRef(
                    ref=f"p{page.page_no}:L{line_no}",
                    page=page.page_no,
                    line=line_no,
                    text=text,
                    bbox=_line_bbox(line_norm, blocks_norm),
                    source=source,
                )
            )
    return refs


def estimate_tokens(text: str) -> int:
    """Conservative token estimate (~4 chars per token + per-line overhead)."""
    return int(math.ceil(len(text) / 4.0)) + 1


def chunk_lines(
    lines: list[LineRef], *, max_tokens: int, max_chunks: int
) -> tuple[list[list[LineRef]], bool]:
    chunks: list[list[LineRef]] = []
    current: list[LineRef] = []
    used = 0
    truncated = False
    for line in lines:
        rendered = sanitize_untrusted(f"[{line.ref}] {line.text}\n")
        cost = estimate_tokens(rendered)
        if current and used + cost > max_tokens:
            chunks.append(current)
            current = []
            used = 0
        if not current and len(chunks) >= max_chunks:
            truncated = True
            break
        current.append(line)
        used += cost
    if current:
        chunks.append(current)
    # If the final chunk list exceeds max_chunks, drop the tail (budget is hard).
    if len(chunks) > max_chunks:
        chunks = chunks[:max_chunks]
        truncated = True
    return chunks, truncated


@functools.lru_cache(maxsize=8)
def load_prompt_templates(version: str) -> tuple[str, str]:
    """Load ``extract_invoice.v<N>_system.md`` / ``_user.md`` for a prompt version."""
    match = _VERSION_RE.match(version)
    if not match:
        raise ValueError(f"unsupported prompt version {version!r}")
    number = match.group(1)
    system_path = PROMPTS_DIR / f"extract_invoice.v{number}_system.md"
    user_path = PROMPTS_DIR / f"extract_invoice.v{number}_user.md"
    if not system_path.is_file() or not user_path.is_file():
        raise ValueError(f"prompt version {version!r} is not bundled")
    return system_path.read_text(encoding="utf-8"), user_path.read_text(encoding="utf-8")


def render_chunk(
    lines: list[LineRef],
    *,
    chunk_index: int,
    chunk_total: int,
    doc_type_hint: str,
    version: str,
) -> tuple[str, str]:
    system, user_template = load_prompt_templates(version)
    rendered_lines = "\n".join(
        sanitize_untrusted(f"[{line.ref}] {line.text}") for line in lines
    )
    user = (
        user_template.replace("{{DOC_TYPE_HINT}}", doc_type_hint or "unknown")
        .replace("{{CHUNK_INDEX}}", str(chunk_index))
        .replace("{{CHUNK_TOTAL}}", str(chunk_total))
        .replace("{{DOCUMENT_LINES}}", rendered_lines)
    )
    return system, user


def prepare_prompt_bundle(
    content: Any,
    settings: Settings,
    *,
    doc_type_hint: str = "unknown",
    version: str | None = None,
) -> PromptBundle:
    """Build all prompt chunks for a document within the configured token budget."""
    prompt_version = version or settings.llm_prompt_version
    lines = build_line_refs(content)
    input_budget = max(
        256,
        int(settings.llm_context_tokens
            - settings.llm_max_tokens
            - settings.llm_prompt_overhead_tokens),
    )
    chunks_lines, truncated = chunk_lines(
        lines, max_tokens=input_budget, max_chunks=max(1, int(settings.llm_max_chunks))
    )
    # Only lines actually shown to the model can be cited as evidence (a truncated
    # tail line must not resolve to a bbox the model never saw).
    line_map = {line.ref: line for chunk in chunks_lines for line in chunk}
    chunks: list[PromptChunk] = []
    total = len(chunks_lines)
    for index, chunk in enumerate(chunks_lines):
        system, user = render_chunk(
            chunk,
            chunk_index=index + 1,
            chunk_total=total,
            doc_type_hint=doc_type_hint,
            version=prompt_version,
        )
        chunks.append(
            PromptChunk(
                index=index,
                total=total,
                system=system,
                user=user,
                lines=tuple(chunk),
                line_map={line.ref: line for line in chunk},
            )
        )
    return PromptBundle(
        version=prompt_version, chunks=chunks, truncated=truncated, line_map=line_map
    )


def resolve_evidence(
    refs: list[str], line_map: dict[str, LineRef], *, max_items: int = 3
) -> list[dict[str, Any]]:
    """Map LLM line-reference ids to evidence entries with real page bboxes.

    Unknown references and lines without a resolvable block bbox are skipped.
    """
    evidence: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for ref in refs:
        if not _REF_RE.match(ref):
            continue
        line = line_map.get(ref)
        if line is None or line.bbox is None:
            continue
        key = (line.page, line.line)
        if key in seen:
            continue
        seen.add(key)
        evidence.append(
            {
                "page": line.page,
                "bbox": list(line.bbox),
                "snippet": line.text[:160],
                "source": line.source,
                "line": line.line,
                "via": "llm",
            }
        )
        if len(evidence) >= max_items:
            break
    return evidence


__all__ = [
    "FENCE_CLOSE",
    "FENCE_OPEN",
    "LineRef",
    "PromptBundle",
    "PromptChunk",
    "build_line_refs",
    "chunk_lines",
    "estimate_tokens",
    "field_paths",
    "load_prompt_templates",
    "prepare_prompt_bundle",
    "render_chunk",
    "resolve_evidence",
    "sanitize_untrusted",
]
