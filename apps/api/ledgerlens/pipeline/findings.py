"""Findings persistence with diff / keep-resolved semantics (FR-3.3, spec §8).

Identity key = ``(record_index, rule_code, field, expected, actual)``. On re-validation:

- open finding with the same key → kept open (message/detail refreshed);
- ignored finding with the same key → stays ignored (user decision persists);
- manually resolved finding with the same key → stays resolved (history kept);
- auto-resolved finding with the same key → re-opened (rule fired again);
- no existing row → new open finding;
- open finding whose rule no longer fires → auto-resolved with a marker note.

``needs_review`` is derived strictly from open findings whose rule spec blocks
auto-approval (``validate.blocks_auto_approval``). History is never deleted.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Document, ReviewStatus, ValidationFinding
from .validate import FindingDraft, blocks_auto_approval

AUTO_RESOLVE_NOTE = "Auto-resolved: condition no longer present"
AUTO_RESOLVER = "system-auto"
_FIELD_MAX = 255


def _now() -> datetime:
    return datetime.now(UTC)


def _cut(value: str | None) -> str | None:
    if value is None:
        return None
    return value[:_FIELD_MAX]


@dataclass
class SyncSummary:
    created: int = 0
    kept_open: int = 0
    reopened: int = 0
    auto_resolved: int = 0
    kept_resolved: int = 0
    kept_ignored: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "created": self.created,
            "kept_open": self.kept_open,
            "reopened": self.reopened,
            "auto_resolved": self.auto_resolved,
            "kept_resolved": self.kept_resolved,
            "kept_ignored": self.kept_ignored,
        }


def finding_key(
    row: ValidationFinding | FindingDraft,
) -> tuple[str, str | None, str | None, str | None]:
    return (row.rule_code, row.field, _cut(row.expected), _cut(row.actual))


def sync_findings(
    session: Session,
    document_id: uuid.UUID,
    record_index: int,
    drafts: list[FindingDraft],
    *,
    extraction_version: int | None = None,
) -> SyncSummary:
    """Persist a fresh validation pass for one record, preserving resolution history."""
    existing = list(
        session.scalars(
            select(ValidationFinding)
            .where(
                ValidationFinding.document_id == document_id,
                ValidationFinding.record_index == record_index,
            )
            .order_by(ValidationFinding.id)
        ).all()
    )
    by_key: dict[tuple[str, str | None, str | None, str | None], list[ValidationFinding]] = {}
    for row in existing:
        by_key.setdefault(finding_key(row), []).append(row)

    desired: dict[tuple[str, str | None, str | None, str | None], FindingDraft] = {}
    for draft in drafts:
        key = finding_key(draft)
        if key not in desired:
            desired[key] = draft

    summary = SyncSummary()
    now = _now()

    for key, draft in desired.items():
        rows = by_key.get(key, [])
        open_row = next((row for row in rows if row.status == "open"), None)
        if open_row is not None:
            open_row.message = draft.message
            open_row.severity = draft.severity
            open_row.detail = draft.detail or None
            if extraction_version is not None:
                open_row.extraction_version = extraction_version
            open_row.updated_at = now
            summary.kept_open += 1
            continue
        if any(row.status == "ignored" for row in rows):
            summary.kept_ignored += 1
            continue
        resolved_rows = [row for row in rows if row.status == "resolved"]
        if any((row.resolution_note or "") != AUTO_RESOLVE_NOTE for row in resolved_rows):
            summary.kept_resolved += 1
            continue
        if resolved_rows:
            row = max(resolved_rows, key=lambda item: item.id)
            row.status = "open"
            row.message = draft.message
            row.severity = draft.severity
            row.detail = draft.detail or None
            row.resolved_at = None
            row.resolved_by = None
            row.resolution_note = None
            row.extraction_version = extraction_version
            row.updated_at = now
            summary.reopened += 1
            continue
        session.add(
            ValidationFinding(
                document_id=document_id,
                record_index=record_index,
                rule_code=draft.rule_code,
                severity=draft.severity,
                field=draft.field,
                message=draft.message,
                expected=_cut(draft.expected),
                actual=_cut(draft.actual),
                status="open",
                detail=draft.detail or None,
                extraction_version=extraction_version,
            )
        )
        summary.created += 1

    for row in existing:
        if finding_key(row) in desired:
            continue
        if row.status == "open":
            row.status = "resolved"
            row.resolution_note = AUTO_RESOLVE_NOTE
            row.resolved_by = AUTO_RESOLVER
            row.resolved_at = now
            row.updated_at = now
            summary.auto_resolved += 1
    return summary


def open_blocking_findings(session: Session, document_id: uuid.UUID) -> list[ValidationFinding]:
    session.flush()  # sessionmaker uses autoflush=False; pending findings must be visible
    rows = session.scalars(
        select(ValidationFinding).where(
            ValidationFinding.document_id == document_id,
            ValidationFinding.status == "open",
        )
    ).all()
    return [row for row in rows if blocks_auto_approval(row.rule_code)]


def recompute_review_state(session: Session, doc: Document) -> dict[str, Any]:
    """Derive ``needs_review`` from open blocking findings; keep manual approval."""
    blocking = open_blocking_findings(session, doc.id)
    has_blocking = bool(blocking)
    doc.needs_review = has_blocking
    if has_blocking:
        doc.review_status = ReviewStatus.PENDING
    elif doc.review_status != ReviewStatus.APPROVED:
        doc.review_status = ReviewStatus.AUTO_APPROVED
    doc.updated_at = _now()
    return {
        "needs_review": has_blocking,
        "review_status": doc.review_status,
        "open_blocking": len(blocking),
    }


__all__ = [
    "AUTO_RESOLVE_NOTE",
    "AUTO_RESOLVER",
    "SyncSummary",
    "finding_key",
    "open_blocking_findings",
    "recompute_review_state",
    "sync_findings",
]
