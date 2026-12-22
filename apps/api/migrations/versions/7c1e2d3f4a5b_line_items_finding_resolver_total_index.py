"""line items, finding resolver, invoice total index

Revision ID: 7c1e2d3f4a5b
Revises: dfdf907311e1
Create Date: 2026-12-22 21:40:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c1e2d3f4a5b"
down_revision: str | None = "dfdf907311e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "line_items",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "document_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("record_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "extraction_version_id",
            sa.BigInteger(),
            sa.ForeignKey("extraction_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=True),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("tax_rate", sa.Numeric(8, 4), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("confidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_index("ix_line_items_document_id", "line_items", ["document_id"])
    op.create_index(
        "ix_line_items_document_record", "line_items", ["document_id", "record_index"]
    )
    op.add_column(
        "validation_findings", sa.Column("resolved_by", sa.String(64), nullable=True)
    )
    op.add_column(
        "invoice_records", sa.Column("due_date", sa.Date(), nullable=True)
    )
    op.add_column(
        "extraction_versions",
        sa.Column("raw_response_digest", sa.String(64), nullable=True),
    )
    op.create_index("ix_invoice_records_total", "invoice_records", ["total"])


def downgrade() -> None:
    op.drop_index("ix_invoice_records_total", table_name="invoice_records")
    op.drop_column("extraction_versions", "raw_response_digest")
    op.drop_column("invoice_records", "due_date")
    op.drop_column("validation_findings", "resolved_by")
    op.drop_index("ix_line_items_document_record", table_name="line_items")
    op.drop_index("ix_line_items_document_id", table_name="line_items")
    op.drop_table("line_items")
