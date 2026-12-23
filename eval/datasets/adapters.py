"""Adapters from downloaded public GT (eval/data/*/gt.json) to canonical eval records.

Raw public datasets live under gitignored ``eval/data/`` and are never committed.
Fields absent from a dataset's GT are left out of ``present_fields`` so downstream
metrics exclude them from accuracy denominators (ADR-0005).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCALAR_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
    "subtotal",
    "tax",
    "total",
)
LINE_ITEM_FIELDS = ("description", "quantity", "unit_price", "tax_rate", "amount")
CANONICAL_FIELDS = (*SCALAR_FIELDS, "line_items")
SUBSETS = ("cord", "sroie", "synth", "confbench")


@dataclass
class EvalDocument:
    """One corpus document plus its canonical ground truth."""

    id: str
    subset: str
    file: str
    filename: str
    kind: str
    gt: dict[str, Any] = field(default_factory=dict)
    present_fields: list[str] = field(default_factory=list)
    known_null_fields: list[str] = field(default_factory=list)
    expected_rules: list[str] = field(default_factory=list)
    forbidden_values: dict[str, list[Any]] = field(default_factory=dict)
    expected_failure_codes: list[str] = field(default_factory=list)
    pair_id: str | None = None
    pair_role: str | None = None
    pair_expected_mismatch: bool | None = None
    variant: str | None = None
    layout: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().lower() not in {"none", "null", "nan"}
    if isinstance(value, (list, tuple)):
        return len(value) > 0
    if isinstance(value, float):
        return value == value
    return True


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\u00a0", " ").strip()
    return text or None


def _line_item(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if _has_value(value)}


def _cord_gt(raw: dict[str, Any]) -> dict[str, Any]:
    parsed = raw.get("gt_parse") if isinstance(raw.get("gt_parse"), dict) else {}
    subtotal = parsed.get("sub_total") if isinstance(parsed.get("sub_total"), dict) else {}
    total = parsed.get("total") if isinstance(parsed.get("total"), dict) else {}
    menu = parsed.get("menu")
    if isinstance(menu, dict):
        menu = [menu]
    items: list[dict[str, Any]] = []
    for item in menu or []:
        if not isinstance(item, dict):
            continue
        line = _line_item(
            description=_clean_text(item.get("nm")),
            quantity=_num(item.get("cnt")),
            unit_price=_num(item.get("unitprice")),
            amount=_num(
                item.get("price")
                if _has_value(item.get("price"))
                else item.get("itemsubtotal")
            ),
        )
        if line:
            items.append(line)
    return {
        "subtotal": _num(subtotal.get("subtotal_price")),
        "tax": _num(subtotal.get("tax_price")),
        "total": _num(total.get("total_price")),
        "line_items": items,
    }


def _sroie_gt(raw: dict[str, Any]) -> dict[str, Any]:
    entities = raw.get("entities") if isinstance(raw.get("entities"), dict) else {}
    return {
        "invoice_date": _clean_text(entities.get("date")),
        "supplier_name": _clean_text(entities.get("company")),
        "total": _num(entities.get("total")),
    }


def _synth_gt(raw: dict[str, Any]) -> dict[str, Any]:
    number = (
        raw.get("invoice_number")
        if _has_value(raw.get("invoice_number"))
        else raw.get("document_number")
    )
    items: list[dict[str, Any]] = []
    for item in raw.get("line_items") or []:
        if not isinstance(item, dict):
            continue
        line = _line_item(
            description=_clean_text(item.get("description")),
            quantity=_num(item.get("quantity")),
            unit_price=_num(item.get("unit_price")),
            tax_rate=(
                _num(str(item.get("tax_rate")).rstrip("%"))
                if item.get("tax_rate") is not None
                else None
            ),
            amount=_num(item.get("amount")),
        )
        if line:
            items.append(line)
    return {
        "invoice_number": _clean_text(number),
        "invoice_date": _clean_text(raw.get("document_date")),
        "supplier_name": _clean_text(raw.get("supplier_name")),
        "customer_name": _clean_text(raw.get("customer_name")),
        "currency": _clean_text(raw.get("document_currency")),
        "subtotal": _num(raw.get("document_total_net")),
        "tax": _num(raw.get("document_total_tax")),
        "total": _num(raw.get("document_total_amount")),
        "line_items": items,
    }


def _confbench_gt(raw: dict[str, Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for item in raw.get("LineItems") or []:
        if not isinstance(item, dict):
            continue
        line = _line_item(
            description=_clean_text(item.get("LineItemDescription")),
            amount=_num(item.get("LineItemRate")),
        )
        if line:
            items.append(line)
    return {
        "customer_name": _clean_text(raw.get("Advertiser")),
        "total": _num(raw.get("GrossTotal")),
        "line_items": items,
    }


def _compact_gt(gt: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    present: list[str] = []
    out: dict[str, Any] = {}
    for key in CANONICAL_FIELDS:
        value = gt.get(key)
        if key == "line_items":
            if isinstance(value, list) and value:
                out[key] = value
                present.append(key)
        elif _has_value(value):
            out[key] = value
            present.append(key)
    return out, present


def load_manifest(repo_root: Path, manifest_path: Path | None = None) -> dict[str, Any]:
    path = manifest_path or repo_root / "eval" / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _load_gt(repo_root: Path, manifest: dict[str, Any], subset: str) -> dict[str, Any]:
    gt_path = repo_root / manifest["subsets"][subset]["gt_file"]["path"]
    if not gt_path.exists():
        raise FileNotFoundError(
            f"missing {gt_path}; run `python3 eval/datasets/build.py --subset all` first"
        )
    return json.loads(gt_path.read_text(encoding="utf-8"))


def _filename(path: str) -> str:
    return Path(path).name


def _sniff_upload_extension(path: Path) -> str | None:
    """Return the extension implied by magic bytes for common binary formats."""
    try:
        head = path.read_bytes()[:8]
    except OSError:
        return None
    if head.startswith(b"%PDF-"):
        return ".pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith((b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")):
        return ".tiff"
    if head.startswith(b"PK\x03\x04"):
        return ".xlsx"
    return None


def _upload_filename(repo_root: Path, rel_path: str) -> str:
    """Use the real format's extension when a public dataset mislabels file bytes.

    InvoiceOCR-Synth ships JPEG bytes under ``.png`` names; the API rejects that
    correctly as MAGIC_MISMATCH. Evaluation uploads use the sniffed extension.
    """
    path = repo_root / rel_path
    original = Path(rel_path)
    sniffed = _sniff_upload_extension(path)
    if sniffed is None:
        return original.name
    ext = original.suffix.lower()
    if ext == sniffed or (ext == ".jpeg" and sniffed == ".jpg"):
        return original.name
    return f"{original.stem}{sniffed}"


def _public_docs_for_subset(
    repo_root: Path, manifest: dict[str, Any], subset: str
) -> list[EvalDocument]:
    spec = manifest["subsets"][subset]
    gt_doc = _load_gt(repo_root, manifest, subset)
    kind = "pdf" if subset == "confbench" else "image"
    docs: list[EvalDocument] = []
    if subset == "confbench":
        by_original = gt_doc.get("by_original_id") or {}
        for entry in gt_doc.get("documents") or []:
            original_id = entry["original_id"]
            raw_gt = by_original.get(original_id) or {}
            compact, present = _compact_gt(_confbench_gt(raw_gt))
            for file_entry in entry.get("files") or []:
                rel = file_entry["file"]
                variant = file_entry.get("variant")
                docs.append(
                    EvalDocument(
                        id=file_entry["id"],
                        subset=subset,
                        file=rel,
                        filename=_upload_filename(repo_root, rel),
                        kind=kind,
                        gt=compact,
                        present_fields=present,
                        variant=str(variant) if variant is not None else None,
                        meta={
                            "license": spec["license"],
                            "source": spec["source"],
                            "original_id": original_id,
                        },
                    )
                )
        return docs

    converter = {"cord": _cord_gt, "sroie": _sroie_gt, "synth": _synth_gt}[subset]
    for row in gt_doc.get("rows") or []:
        rel = row["file"]
        compact, present = _compact_gt(converter(row.get("gt") or {}))
        docs.append(
            EvalDocument(
                id=f"{subset}-{row.get('row_idx', 0)}-{row['id']}",
                subset=subset,
                file=rel,
                filename=_upload_filename(repo_root, rel),
                kind=kind,
                gt=compact,
                present_fields=present,
                meta={
                    "license": spec["license"],
                    "source": spec["source"],
                    "row_idx": row.get("row_idx"),
                },
            )
        )
    return docs


def load_public_documents(
    repo_root: Path,
    subsets: tuple[str, ...] = SUBSETS,
    manifest_path: Path | None = None,
) -> list[EvalDocument]:
    manifest = load_manifest(repo_root, manifest_path)
    docs: list[EvalDocument] = []
    for subset in subsets:
        docs.extend(_public_docs_for_subset(repo_root, manifest, subset))
    return docs


def verify_public_files(repo_root: Path, docs: list[EvalDocument]) -> list[str]:
    missing = [doc.file for doc in docs if not (repo_root / doc.file).is_file()]
    return missing


def parse_gt_price(value: Any) -> float | None:
    """Tiny helper for tests/adapters: parse a printed amount like '$1,234.50'."""
    if value is None:
        return None
    return _num(re.sub(r"[^0-9.\-]", "", str(value)))
