"""Extraction tier fusion (spec §5 "Extraction fusion (auto mode)").

Deterministic extraction always runs. The LLM tier runs when the document is
OCR-heavy, deterministic core coverage is low, deterministic line items are missing or
inconsistent, the document type is ambiguous, or ``LL_EXTRACTION_MODE`` forces it.
Field-level merge truth table:

- agree → value kept, confidence boosted, both evidence trails kept;
- deterministic-only + LLM null → deterministic kept (LLM null never erases);
- deterministic null + evidence-backed LLM value → accepted with lower confidence;
- conflict → prefer LLM for OCR text, deterministic for text layer; warning recorded;
- LLM values require resolver-verified evidence (line ref → real page/bbox) or are
  rejected — never invented.

The LLM extraction is cached in ``processed_cache`` keyed by
``(document sha256, prompt_version, model, chunk index, chunk prompt digest)``.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from ..ai.llm import LlmProvider, build_provider
from ..ai.prompting import PromptBundle, prepare_prompt_bundle, resolve_evidence
from ..ai.schema import INVOICE_JSON_SCHEMA, canonicalize_llm_output
from ..config import Settings
from .normalize import CURRENCY_SYMBOLS, parse_date, to_decimal

SCALAR_FIELDS = (
    "document_type",
    "invoice_number",
    "invoice_date",
    "due_date",
    "supplier_name",
    "supplier_address",
    "supplier_tax_id",
    "customer_name",
    "customer_address",
    "currency",
    "subtotal",
    "tax",
    "total",
)
LINE_ITEM_FIELDS = ("description", "quantity", "unit_price", "tax_rate", "amount")
CORE_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "currency", "total")
LLM_VERSION = "extract-invoice-v1"
_LLM_FIELD_BASE = 0.82
_LLM_DOC_TYPE_NO_EVIDENCE = 0.6
LLM_CACHE_PREFIX = "llm:"
_DATE_CAND_RE = re.compile(
    r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}-[A-Za-z]{3,9}-\d{2,4}"
    r"|\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{4}"
    r"|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})"
)
_NUM_TOKEN_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_NUMERIC_FIELDS = {"subtotal", "tax", "total", "quantity", "unit_price", "tax_rate", "amount"}


class ResultCache(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...
    def put(self, key: str, value: dict[str, Any]) -> None: ...


@dataclass
class LlmTierResult:
    called: bool
    ok: bool
    error: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    raw_digest: str | None = None
    latency_ms: int = 0
    chunks: int = 0
    cache_hits: int = 0
    warnings: list[str] = field(default_factory=list)
    part: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Auto-trigger policy
# ---------------------------------------------------------------------------


def _tolerance(expected: Decimal) -> Decimal:
    return max(Decimal("0.02"), abs(expected) * Decimal("0.001"))


def _line_items_inconsistent(items: list[dict[str, Any]], data: dict[str, Any]) -> bool:
    total_sum = Decimal("0")
    any_amount = False
    for item in items:
        qty = to_decimal(item.get("quantity"))
        unit = to_decimal(item.get("unit_price"))
        amount = to_decimal(item.get("amount"))
        if qty is not None and unit is not None and amount is not None:
            expected = qty * unit
            if abs(expected - amount) > _tolerance(expected):
                return True
        if amount is not None:
            total_sum += amount
            any_amount = True
    if not any_amount:
        return False
    subtotal = to_decimal(data.get("subtotal"))
    if subtotal is not None:
        return abs(total_sum - subtotal) > _tolerance(subtotal)
    total = to_decimal(data.get("total"))
    if total is not None:
        tax = to_decimal(data.get("tax")) or Decimal("0")
        if abs(total_sum + tax - total) > _tolerance(total):
            return True
    return False


def should_run_llm(
    content: Any, det_envelope: dict[str, Any], settings: Settings
) -> tuple[bool, str]:
    """Auto policy: return (run, reason)."""
    mode = (settings.extraction_mode or "auto").lower()
    if mode == "never":
        return False, "mode_never"
    if getattr(content, "kind", "pdf") == "spreadsheet":
        return False, "spreadsheet_deterministic"
    if mode == "always":
        return True, "mode_always"
    pages = list(getattr(content, "pages", []) or [])
    if not pages:
        return False, "no_pages"
    ocr_share = float(getattr(content, "ocr_pages", 0) or 0) / len(pages)
    if ocr_share >= settings.llm_ocr_share_threshold:
        return True, "ocr_share"
    data = det_envelope.get("data") or {}
    present = sum(1 for name in CORE_FIELDS if data.get(name) not in (None, "", []))
    if present < settings.llm_min_core_coverage:
        return True, "low_core_coverage"
    items = data.get("line_items") or []
    if not items:
        return True, "no_line_items"
    if _line_items_inconsistent(items, data):
        return True, "line_items_inconsistent"
    if data.get("document_type") in (None, "unknown"):
        return True, "ambiguous_doc_type"
    return False, "coverage_sufficient"


def _prefer_llm_for_content(content: Any, settings: Settings) -> bool:
    pages = list(getattr(content, "pages", []) or [])
    if not pages:
        return False
    ocr_share = float(getattr(content, "ocr_pages", 0) or 0) / len(pages)
    return bool(getattr(content, "ocr_used", False)) and (
        ocr_share >= settings.llm_ocr_share_threshold
    )


# ---------------------------------------------------------------------------
# LLM tier
# ---------------------------------------------------------------------------


def llm_cache_key(
    doc_sha: str, prompt_version: str, model: str, chunk_index: int, chunk_user: str
) -> str:
    digest = hashlib.sha256(
        f"{doc_sha}|{prompt_version}|{model}|chunk:{chunk_index}|"
        f"{hashlib.sha256(chunk_user.encode('utf-8')).hexdigest()}".encode()
    ).hexdigest()
    return f"{LLM_CACHE_PREFIX}{digest[:60]}"


def _norm_ref_key(key: str) -> str:
    return re.sub(r"\[(\d+)\]", r".\1", key).strip()


def _compact(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _snippet_numbers(snippet: str) -> list[Decimal]:
    numbers: list[Decimal] = []
    for match in _NUM_TOKEN_RE.finditer(snippet):
        dec = to_decimal(match.group(0))
        if dec is not None:
            numbers.append(dec)
    return numbers


def _snippet_supports(field_name: str, value: Any, snippet: str) -> bool:
    """Does ``snippet`` literally (or OCR-fuzzily) support this value?"""
    if field_name in ("invoice_date", "due_date"):
        iso = value if isinstance(value, str) else None
        if iso is None:
            return False
        return any(
            parse_date(match.group(0).strip(" .,;")) == iso
            for match in _DATE_CAND_RE.finditer(snippet)
        )
    if field_name == "currency":
        code = str(value).upper()
        if code in snippet.upper():
            return True
        return any(
            symbol in snippet and mapped == code for symbol, mapped in CURRENCY_SYMBOLS.items()
        )
    if field_name in _NUMERIC_FIELDS or isinstance(value, (int, float)):
        val = to_decimal(value)
        if val is None:
            return False
        tol = max(Decimal("0.02"), abs(val) * Decimal("0.001"))
        return any(abs(num - val) <= tol for num in _snippet_numbers(snippet))
    compact = _compact(value)
    snippet_compact = _compact(snippet)
    if not compact:
        return False
    if compact in snippet_compact:
        return True
    # OCR-noise tolerance for longer strings (short IDs must match exactly).
    if len(compact) >= 8:
        ratio = difflib.SequenceMatcher(None, compact, snippet_compact).ratio()
        return ratio >= 0.85
    return False


def _value_supported(field_name: str, value: Any, evidence: list[dict[str, Any]]) -> bool:
    """True when at least one cited evidence snippet supports the value."""
    if value in (None, ""):
        return True
    if not evidence:
        return False
    return any(
        _snippet_supports(field_name, value, str(item.get("snippet", "")))
        for item in evidence
    )


def _build_llm_part(
    merged_fields: dict[str, Any],
    merged_refs: dict[str, list[str]],
    merged_items: list[dict[str, Any]],
    merged_item_refs: list[dict[str, list[str]]],
    merged_warnings: list[str],
    bundle: PromptBundle,
) -> dict[str, Any]:
    data: dict[str, Any] = {}
    confidence: dict[str, float] = {}
    evidence: dict[str, Any] = {}
    warnings = list(merged_warnings)
    line_map = bundle.line_map

    for name in SCALAR_FIELDS:
        raw_value = merged_fields.get(name)
        value = raw_value
        if name == "document_type":
            if value not in (None, "unknown", ""):
                refs = merged_refs.get(name, [])
                ev = resolve_evidence(refs, line_map) if refs else []
                if ev:
                    evidence[name] = ev
                    confidence[name] = 0.8
                else:
                    # Classification hint without a resolvable citation: accepted at
                    # reduced confidence (never treated as a page-extracted value).
                    confidence[name] = _LLM_DOC_TYPE_NO_EVIDENCE
            else:
                value = value or "unknown"
                confidence[name] = 0.0
            data[name] = value
            continue
        if value in (None, ""):
            data[name] = None
            confidence[name] = 0.0
            continue
        ev = resolve_evidence(merged_refs.get(name, []), line_map)
        if not ev:
            data[name] = None
            confidence[name] = 0.0
            warnings.append(f"llm:{name} rejected (no resolvable evidence)")
            continue
        if not _value_supported(name, value, ev):
            data[name] = None
            confidence[name] = 0.0
            warnings.append(f"llm:{name} rejected (evidence does not support value)")
            continue
        data[name] = value
        evidence[name] = ev
        confidence[name] = _LLM_FIELD_BASE

    items: list[dict[str, Any]] = []
    item_confidences: list[dict[str, float]] = []
    for index, raw_item in enumerate(merged_items):
        refs_map = merged_item_refs[index]
        desc_ev = resolve_evidence(refs_map.get("description", []), line_map)
        amount_ev = resolve_evidence(refs_map.get("amount", []), line_map)
        row_ev = desc_ev or amount_ev
        if not row_ev and raw_item.get("description") is not None:
            # Try quantity/unit refs as a fallback row anchor.
            for field_name in ("quantity", "unit_price"):
                row_ev = resolve_evidence(refs_map.get(field_name, []), line_map)
                if row_ev:
                    break
        description = raw_item.get("description")
        amount = raw_item.get("amount")
        if not row_ev or (description is None and amount is None):
            warnings.append("llm: line item rejected (no resolvable evidence)")
            continue
        candidate: dict[str, Any] = {"line_no": len(items) + 1}
        candidate_conf: dict[str, float] = {}
        candidate_evidence: dict[str, list[dict[str, Any]]] = {}
        for field_name in LINE_ITEM_FIELDS:
            value = raw_item.get(field_name)
            if value in (None, ""):
                candidate[field_name] = None
                candidate_conf[field_name] = 0.0
                continue
            field_ev = resolve_evidence(refs_map.get(field_name, []), line_map) or row_ev
            if not _value_supported(field_name, value, field_ev):
                candidate[field_name] = None
                candidate_conf[field_name] = 0.0
                warnings.append(
                    f"llm: line_items.{index}.{field_name} rejected "
                    "(evidence does not support value)"
                )
                continue
            candidate[field_name] = value
            candidate_conf[field_name] = _LLM_FIELD_BASE
            if field_name in ("description", "amount") or refs_map.get(field_name):
                candidate_evidence[field_name] = field_ev
        if candidate.get("description") is None and candidate.get("amount") is None:
            warnings.append("llm: line item rejected (no supported description/amount)")
            continue
        for field_name, field_ev in candidate_evidence.items():
            evidence[f"line_items.{len(items)}.{field_name}"] = field_ev
        items.append(candidate)
        item_confidences.append(candidate_conf)

    if bundle.truncated:
        warnings.append("llm: document truncated at chunk limit")
    confidence["line_items"] = 0.8 if items else 0.0
    present = [v for k, v in confidence.items() if v > 0]
    confidence["overall"] = round(sum(present) / len(present), 3) if present else 0.0

    return {
        "data": {**data, "line_items": items},
        "confidence": confidence,
        "evidence": evidence,
        "line_item_confidence": item_confidences,
        "warnings": warnings,
    }


def run_llm_tier(
    content: Any,
    settings: Settings,
    *,
    doc_type_hint: str,
    doc_sha: str,
    cache: ResultCache | None = None,
    provider: LlmProvider | None = None,
    deadline: float | None = None,
) -> LlmTierResult:
    """Call the LLM provider per prompt chunk; merge chunks; build evidence-gated part."""
    actual_provider = provider if provider is not None else build_provider(settings)
    if actual_provider is None:
        return LlmTierResult(called=False, ok=False, error="llm_disabled")

    bundle = prepare_prompt_bundle(content, settings, doc_type_hint=doc_type_hint)
    if not bundle.chunks:
        return LlmTierResult(
            called=False, ok=False, error="no_text_lines", prompt_version=bundle.version
        )

    started = time.perf_counter()
    budget_deadline = started + float(settings.llm_total_budget_s)
    if deadline is not None:
        budget_deadline = min(budget_deadline, deadline)

    merged_fields: dict[str, Any] = {}
    merged_refs: dict[str, list[str]] = {}
    merged_items: list[dict[str, Any]] = []
    merged_item_refs: list[dict[str, list[str]]] = []
    merged_aggregate_refs: list[str] = []
    merged_warnings: list[str] = []
    errors: list[str] = []
    any_ok = False
    chunks_ok = 0
    cache_hits = 0
    latency_ms = 0
    raw_digests: list[str] = []

    for chunk in bundle.chunks:
        remaining = budget_deadline - time.perf_counter()
        if remaining <= 1.0:
            errors.append("llm_budget_exhausted")
            break
        key = llm_cache_key(doc_sha, bundle.version, actual_provider.model, chunk.index, chunk.user)
        cached = cache.get(key) if cache is not None else None
        parsed: Any = None
        if isinstance(cached, dict) and isinstance(cached.get("data"), dict):
            parsed = cached["data"]
            cache_hits += 1
            latency_ms += int(cached.get("latency_ms") or 0)
            cached_digest = cached.get("raw_response_digest")
            if isinstance(cached_digest, str) and cached_digest:
                raw_digests.append(cached_digest)
        else:
            timeout_s = max(1.0, min(float(settings.llm_timeout_s), remaining))
            result = actual_provider.extract_json(
                system=chunk.system,
                user=chunk.user,
                schema=INVOICE_JSON_SCHEMA,
                schema_name="invoice_extraction",
                timeout_s=timeout_s,
                max_tokens=int(settings.llm_max_tokens),
                deadline=budget_deadline,
            )
            latency_ms += result.latency_ms
            if not result.ok:
                error = result.error or "llm_error"
                errors.append(error)
                if error == "llm_http_400" or error.startswith("llm_http_4"):
                    break  # schema/format unsupported — no point retrying other chunks
                continue
            parsed = result.data
            raw_digest = (
                hashlib.sha256(result.raw_text.encode("utf-8")).hexdigest()
                if isinstance(result.raw_text, str) and result.raw_text
                else None
            )
            if raw_digest:
                raw_digests.append(raw_digest)
            if cache is not None and isinstance(parsed, dict):
                cache.put(
                    key,
                    {
                        "data": parsed,
                        "model": result.model,
                        "latency_ms": result.latency_ms,
                        "prompt_version": bundle.version,
                        "raw_response_digest": raw_digest,
                    },
                )
        if parsed is None:
            errors.append("llm_invalid_json")
            continue
        canon = canonicalize_llm_output(parsed, max_line_items=int(settings.max_line_items))
        if canon is None:
            errors.append("llm_invalid_shape")
            continue
        any_ok = True
        chunks_ok += 1
        merged_warnings.extend(canon.warnings)
        norm_refs = {_norm_ref_key(k): v for k, v in canon.field_refs.items()}
        for name in SCALAR_FIELDS:
            if merged_fields.get(name) in (None, "", []) and canon.data.get(name) not in (
                None,
                "",
                [],
            ):
                merged_fields[name] = canon.data[name]
                refs = norm_refs.get(name)
                if refs:
                    merged_refs[name] = refs
        if not merged_aggregate_refs:
            merged_aggregate_refs = list(norm_refs.get("line_items", []))
        for item_index, item in enumerate(canon.data.get("line_items") or []):
            merged_items.append(dict(item))
            merged_item_refs.append(
                {
                    name: norm_refs.get(f"line_items.{item_index}.{name}", [])
                    for name in LINE_ITEM_FIELDS
                }
            )
        # Positional "line_items" refs (one per row) are attached after the loop.
        if merged_aggregate_refs and len(merged_aggregate_refs) == len(merged_items):
            for position, refs_map in enumerate(merged_item_refs):
                ref = [merged_aggregate_refs[position]]
                for name in LINE_ITEM_FIELDS:
                    if not refs_map.get(name):
                        refs_map[name] = list(ref)

    wall_ms = int((time.perf_counter() - started) * 1000)
    combined_digest = (
        hashlib.sha256("|".join(raw_digests).encode("utf-8")).hexdigest()
        if raw_digests
        else None
    )
    if not any_ok:
        joined = ",".join(dict.fromkeys(errors))[:180] or "llm_error"
        return LlmTierResult(
            called=True,
            ok=False,
            error=joined,
            model=actual_provider.model,
            prompt_version=bundle.version,
            raw_digest=combined_digest,
            latency_ms=wall_ms,
            chunks=len(bundle.chunks),
            cache_hits=cache_hits,
        )

    part = _build_llm_part(
        merged_fields,
        merged_refs,
        merged_items,
        merged_item_refs,
        merged_warnings,
        bundle,
    )
    if errors:
        part["warnings"] = [
            *part["warnings"],
            *[f"llm_partial:{err}" for err in dict.fromkeys(errors)],
        ]
    return LlmTierResult(
        called=True,
        ok=True,
        model=actual_provider.model,
        prompt_version=bundle.version,
        raw_digest=combined_digest,
        latency_ms=wall_ms,
        chunks=len(bundle.chunks),
        cache_hits=cache_hits,
        warnings=part["warnings"],
        part=part,
    )


# ---------------------------------------------------------------------------
# Field-level merge
# ---------------------------------------------------------------------------


def _values_equal(field_name: str, det_value: Any, llm_value: Any, settings: Settings) -> bool:
    if field_name == "document_type":
        return det_value == llm_value
    if field_name in ("subtotal", "tax", "total"):
        a = to_decimal(det_value)
        b = to_decimal(llm_value)
        if a is None or b is None:
            return False
        tol = max(
            Decimal(str(settings.validation_abs_tol)),
            abs(a) * Decimal(str(settings.validation_rel_tol)),
        )
        return abs(a - b) <= tol
    if field_name in ("supplier_name", "customer_name", "supplier_address", "customer_address"):
        return _compact(det_value) == _compact(llm_value)
    return str(det_value).strip().lower() == str(llm_value).strip().lower()


def _line_value_equal(
    field_name: str, det_value: Any, llm_value: Any, settings: Settings
) -> bool:
    if field_name == "description":
        return _compact(det_value) == _compact(llm_value)
    a = to_decimal(det_value)
    b = to_decimal(llm_value)
    if a is None or b is None:
        return False
    tol = max(
        Decimal(str(settings.validation_abs_tol)),
        abs(a) * Decimal(str(settings.validation_rel_tol)),
    )
    return abs(a - b) <= tol


def _items_equivalent(
    det_items: list[dict[str, Any]], llm_items: list[dict[str, Any]], settings: Settings
) -> bool:
    if len(det_items) != len(llm_items):
        return False
    for det, llm in zip(det_items, llm_items, strict=True):
        a_desc = _compact(det.get("description"))
        b_desc = _compact(llm.get("description"))
        if not a_desc or not b_desc or a_desc != b_desc:
            return False
        a_amt = to_decimal(det.get("amount"))
        b_amt = to_decimal(llm.get("amount"))
        if a_amt is None or b_amt is None:
            if a_amt is not None or b_amt is not None:
                return False
            continue
        tol = max(
            Decimal(str(settings.validation_abs_tol)),
            abs(a_amt) * Decimal(str(settings.validation_rel_tol)),
        )
        if abs(a_amt - b_amt) > tol:
            return False
    return True


def _tag_evidence(entries: Any, via: str) -> list[dict[str, Any]]:
    if not isinstance(entries, list):
        return []
    tagged: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict):
            tagged.append({**entry, "via": entry.get("via", via)})
    return tagged


def _merge_evidence(primary: Any, secondary: Any, max_items: int = 4) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    primary_entries = primary if isinstance(primary, list) else []
    secondary_entries = secondary if isinstance(secondary, list) else []
    for entry in [*primary_entries, *secondary_entries]:
        key = (
            entry.get("page"),
            entry.get("line"),
            entry.get("sheet"),
            entry.get("cell"),
            tuple(entry.get("bbox") or []),
            entry.get("via"),
        )
        if key in seen:
            continue
        seen.add(key)
        merged.append(entry)
        if len(merged) >= max_items:
            break
    return merged


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _clean_line_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for item in items:
        cleaned.append(
            {
                "line_no": len(cleaned) + 1,
                "description": item.get("description"),
                "quantity": item.get("quantity"),
                "unit_price": item.get("unit_price"),
                "tax_rate": item.get("tax_rate"),
                "amount": item.get("amount"),
            }
        )
    return cleaned


def _merge_envelopes(
    det: dict[str, Any],
    llm: dict[str, Any],
    content: Any,
    settings: Settings,
) -> tuple[dict[str, Any], int, dict[str, Any]]:
    """Return (fused_envelope_without_meta, llm_accepted_count, differences)."""
    det_data = det.get("data") or {}
    det_conf = det.get("confidence") or {}
    det_evidence = det.get("evidence") or {}
    det_items = list(det_data.get("line_items") or [])
    det_item_conf = list(det.get("line_item_confidence") or [])

    llm_data = llm.get("data") or {}
    llm_conf = llm.get("confidence") or {}
    llm_evidence = llm.get("evidence") or {}
    llm_items = list(llm_data.get("line_items") or [])
    llm_item_conf = list(llm.get("line_item_confidence") or [])

    prefer_llm = _prefer_llm_for_content(content, settings)
    data: dict[str, Any] = {}
    confidence: dict[str, float] = {}
    evidence: dict[str, Any] = {}
    warnings: list[str] = []
    differences: dict[str, Any] = {}
    accepted = 0

    for name in SCALAR_FIELDS:
        det_val = det_data.get(name)
        llm_val = llm_data.get(name)
        det_c = float(det_conf.get(name, 0.0) or 0.0)
        llm_c = float(llm_conf.get(name, 0.0) or 0.0)
        det_ev = _tag_evidence(det_evidence.get(name), "deterministic")
        llm_ev = _tag_evidence(llm_evidence.get(name), "llm")

        if det_val in (None, "") and llm_val in (None, ""):
            data[name] = None
            confidence[name] = 0.0
            continue
        if llm_val in (None, ""):
            data[name] = det_val
            confidence[name] = det_c
            if det_ev:
                evidence[name] = det_ev
            continue
        if det_val in (None, ""):
            data[name] = llm_val
            confidence[name] = round(max(0.0, llm_c - 0.05), 3)
            if llm_ev:
                evidence[name] = _merge_evidence(llm_ev, det_ev)
            accepted += 1
            if name != "document_type":
                warnings.append(f"llm_filled:{name}")
            continue

        # both present
        if name == "document_type" and det_val == "unknown":
            data[name] = llm_val
            confidence[name] = round(max(0.0, llm_c - 0.05), 3)
            if llm_ev:
                evidence[name] = _merge_evidence(llm_ev, det_ev)
            accepted += 1
            continue
        if _values_equal(name, det_val, llm_val, settings):
            data[name] = det_val
            confidence[name] = round(min(0.97, max(det_c, llm_c) + 0.04), 3)
            evidence[name] = _merge_evidence(det_ev, llm_ev)
            accepted += 1
            continue
        # conflict
        differences[name] = {
            "deterministic": det_val,
            "llm": llm_val,
            "preferred": "llm" if prefer_llm else "deterministic",
        }
        if prefer_llm:
            data[name] = llm_val
            confidence[name] = round(max(0.0, llm_c - 0.04), 3)
            evidence[name] = _merge_evidence(llm_ev, det_ev)
            preferred = "llm"
        else:
            data[name] = det_val
            confidence[name] = round(min(0.97, det_c * 0.9), 3)
            evidence[name] = _merge_evidence(det_ev, llm_ev)
            preferred = "deterministic"
        warnings.append(
            f"conflict:{name}: deterministic={_short(det_val)} llm={_short(llm_val)} "
            f"(preferred {preferred})"
        )

    # --- line items -----------------------------------------------------------
    det_items_conf = float(det_conf.get("line_items", 0.0) or 0.0)
    llm_items_conf = float(llm_conf.get("line_items", 0.0) or 0.0)
    det_item_evidence = {
        key: _tag_evidence(value, "deterministic")
        for key, value in det_evidence.items()
        if str(key).startswith("line_items.")
    }
    llm_item_evidence = {
        key: _tag_evidence(value, "llm")
        for key, value in llm_evidence.items()
        if str(key).startswith("line_items.")
    }

    if not det_items and not llm_items:
        data["line_items"] = []
        confidence["line_items"] = 0.0
        line_item_confidence: list[dict[str, float]] = []
    elif not llm_items:
        data["line_items"] = _clean_line_items(det_items)
        confidence["line_items"] = det_items_conf
        line_item_confidence = det_item_conf
        evidence.update(det_item_evidence)
    elif not det_items:
        data["line_items"] = _clean_line_items(llm_items)
        confidence["line_items"] = round(max(0.0, llm_items_conf - 0.05), 3)
        line_item_confidence = llm_item_conf
        evidence.update(llm_item_evidence)
        accepted += 1
        warnings.append("llm_filled:line_items")
    elif _items_equivalent(det_items, llm_items, settings):
        merged_items: list[dict[str, Any]] = []
        merged_item_conf: list[dict[str, float]] = []
        for index, (det_item, llm_item) in enumerate(
            zip(det_items, llm_items, strict=True)
        ):
            out: dict[str, Any] = {"line_no": index + 1}
            item_conf: dict[str, float] = {}
            for field_name in LINE_ITEM_FIELDS:
                d_val = det_item.get(field_name)
                l_val = llm_item.get(field_name)
                det_conf_map = (
                    det_item_conf[index] if index < len(det_item_conf) else {}
                )
                llm_conf_map = (
                    llm_item_conf[index] if index < len(llm_item_conf) else {}
                )
                d_c = float((det_conf_map or {}).get(field_name, 0.0) or 0.0)
                l_c = float((llm_conf_map or {}).get(field_name, 0.0) or 0.0)
                path = f"line_items.{index}.{field_name}"
                d_ev = det_item_evidence.get(path) or []
                l_ev = llm_item_evidence.get(path) or []
                if l_val in (None, ""):
                    out[field_name] = d_val
                    item_conf[field_name] = d_c
                    if d_ev:
                        evidence[path] = _merge_evidence(d_ev, l_ev)
                elif d_val in (None, ""):
                    out[field_name] = l_val
                    item_conf[field_name] = l_c
                    if l_ev or d_ev:
                        evidence[path] = _merge_evidence(l_ev, d_ev)
                    accepted += 1
                elif _line_value_equal(field_name, d_val, l_val, settings):
                    out[field_name] = l_val if prefer_llm else d_val
                    item_conf[field_name] = round(min(0.95, max(d_c, l_c) + 0.04), 3)
                    if prefer_llm:
                        evidence[path] = _merge_evidence(l_ev, d_ev)
                    else:
                        evidence[path] = _merge_evidence(d_ev, l_ev)
                    accepted += 1
                else:
                    # Both sources state different values on an otherwise agreeing row:
                    # apply the same source-preference policy as scalar fields.
                    diff_key = f"line_items.{index}.{field_name}"
                    differences[diff_key] = {
                        "deterministic": d_val,
                        "llm": l_val,
                        "preferred": "llm" if prefer_llm else "deterministic",
                    }
                    if prefer_llm:
                        out[field_name] = l_val
                        item_conf[field_name] = round(max(0.0, l_c - 0.04), 3)
                        evidence[path] = _merge_evidence(l_ev, d_ev)
                    else:
                        out[field_name] = d_val
                        item_conf[field_name] = round(min(0.97, d_c * 0.9), 3)
                        evidence[path] = _merge_evidence(d_ev, l_ev)
                    warnings.append(
                        f"conflict:{diff_key}: deterministic={_short(d_val)} "
                        f"llm={_short(l_val)} "
                        f"(preferred {'llm' if prefer_llm else 'deterministic'})"
                    )
            merged_items.append(out)
            merged_item_conf.append(item_conf)
        data["line_items"] = merged_items
        confidence["line_items"] = round(min(0.95, max(det_items_conf, llm_items_conf) + 0.04), 3)
        line_item_confidence = merged_item_conf
    else:
        differences["line_items"] = {
            "deterministic_count": len(det_items),
            "llm_count": len(llm_items),
            "preferred": "llm" if prefer_llm else "deterministic",
        }
        if prefer_llm:
            data["line_items"] = _clean_line_items(llm_items)
            confidence["line_items"] = round(max(0.0, llm_items_conf - 0.04), 3)
            line_item_confidence = llm_item_conf
            evidence.update(_merge_evidence_keys(llm_item_evidence, det_item_evidence))
            preferred = "llm"
        else:
            data["line_items"] = _clean_line_items(det_items)
            confidence["line_items"] = round(min(0.97, det_items_conf * 0.9), 3)
            line_item_confidence = det_item_conf
            evidence.update(_merge_evidence_keys(det_item_evidence, llm_item_evidence))
            preferred = "deterministic"
        warnings.append(
            f"conflict:line_items: deterministic={len(det_items)} items "
            f"llm={len(llm_items)} items (preferred {preferred})"
        )

    present = [value for key, value in confidence.items() if key != "overall" and value > 0]
    confidence["overall"] = round(sum(present) / len(present), 3) if present else 0.0

    combined_warnings: list[str] = []
    for warning in [
        *(det.get("warnings") or []),
        *(llm.get("warnings") or []),
        *warnings,
    ]:
        if isinstance(warning, str) and warning not in combined_warnings:
            combined_warnings.append(warning)
        if len(combined_warnings) >= 40:
            break

    fused = {
        "data": data,
        "confidence": confidence,
        "evidence": evidence,
        "line_item_confidence": line_item_confidence,
        "warnings": combined_warnings,
    }
    return fused, accepted, differences


def _merge_evidence_keys(
    primary: dict[str, list[dict[str, Any]]], secondary: dict[str, list[dict[str, Any]]]
) -> dict[str, list[dict[str, Any]]]:
    merged: dict[str, list[dict[str, Any]]] = {}
    for key in set(primary) | set(secondary):
        merged[key] = _merge_evidence(primary.get(key), secondary.get(key))
    return merged


def fuse_extraction(
    content: Any,
    det_envelope: dict[str, Any],
    settings: Settings,
    *,
    doc_sha: str,
    cache: ResultCache | None = None,
    provider: LlmProvider | None = None,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Run the auto policy and fuse deterministic + LLM results into one envelope."""
    det = copy.deepcopy(det_envelope)
    run, reason = should_run_llm(content, det, settings)
    meta: dict[str, Any] = {
        "llm_called": False,
        "llm_ok": False,
        "llm_error": None,
        "llm_reason": reason,
        "llm_chunks": 0,
        "llm_cache_hits": 0,
        "provider": "deterministic",
        "model": None,
        "prompt_version": None,
        "raw_response_digest": None,
        "runtime_ms": 0,
        "llm_accepted_fields": 0,
        "differences": {},
    }
    if not run:
        det["meta"] = meta
        return det

    det_type = str((det.get("data") or {}).get("document_type") or "unknown")
    tier = run_llm_tier(
        content,
        settings,
        doc_type_hint=det_type,
        doc_sha=doc_sha,
        cache=cache,
        provider=provider,
        deadline=deadline,
    )
    meta["llm_called"] = tier.called
    meta["llm_ok"] = tier.ok
    meta["llm_error"] = tier.error
    meta["llm_chunks"] = tier.chunks
    meta["llm_cache_hits"] = tier.cache_hits
    meta["model"] = tier.model
    meta["prompt_version"] = tier.prompt_version
    meta["raw_response_digest"] = tier.raw_digest
    meta["runtime_ms"] = tier.latency_ms

    if not tier.ok or tier.part is None:
        warnings = list(det.get("warnings") or [])
        fallback = f"llm_fallback:{tier.error or 'unavailable'}"
        if fallback not in warnings:
            warnings.append(fallback)
        det["warnings"] = warnings
        det["meta"] = meta
        return det

    fused, accepted, differences = _merge_envelopes(det, tier.part, content, settings)
    meta["llm_accepted_fields"] = accepted
    meta["differences"] = differences
    meta["provider"] = "hybrid"
    fused["meta"] = meta
    return fused


__all__ = [
    "CORE_FIELDS",
    "LINE_ITEM_FIELDS",
    "LLM_VERSION",
    "ResultCache",
    "SCALAR_FIELDS",
    "fuse_extraction",
    "llm_cache_key",
    "run_llm_tier",
    "should_run_llm",
]
