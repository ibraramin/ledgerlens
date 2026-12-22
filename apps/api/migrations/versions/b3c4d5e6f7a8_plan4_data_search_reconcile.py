"""Plan 4: data/search/reconcile schema (chunks, batches, reconciliations, auth tables)

Revision ID: b3c4d5e6f7a8
Revises: 7c1e2d3f4a5b
Create Date: 2026-12-22 23:10:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from ledgerlens.dbtypes import Vector

revision: str = "b3c4d5e6f7a8"
down_revision: str | None = "7c1e2d3f4a5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_pg_search() -> bool:
    bind = op.get_bind()
    return bool(
        bind.execute(
            sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'pg_search'")
        ).scalar()
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    has_pg_search = _has_pg_search()
    if has_pg_search:
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_search")

    # --- batches (documents.batch_id added below) -----------------------------
    op.create_table(
        "batches",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="upload"),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_batches_created_at", "batches", ["created_at"])

    # --- users / api_tokens (schema only in P4; auth endpoints arrive in P6) ---
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=True),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="user"),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("email"),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "scopes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_api_tokens_user_id", "api_tokens", ["user_id"])

    # --- documents additions + indexes ---------------------------------------
    op.add_column("documents", sa.Column("batch_id", sa.Uuid(as_uuid=True), nullable=True))
    op.add_column("documents", sa.Column("uploaded_by", sa.String(length=64), nullable=True))
    op.add_column("documents", sa.Column("language", sa.String(length=16), nullable=True))
    op.create_foreign_key(
        "fk_documents_batch_id",
        "documents",
        "batches",
        ["batch_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "documents",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple', coalesce(metadata ->> 'search_text', ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_documents_search_vector", "documents", ["search_vector"], postgresql_using="gin"
    )
    op.create_index("ix_documents_doc_type", "documents", ["doc_type"])
    op.create_index("ix_documents_review_status", "documents", ["review_status"])
    op.create_index(
        "ix_documents_review_state", "documents", ["needs_review", "review_status"]
    )
    op.create_index("ix_documents_batch_id", "documents", ["batch_id"])

    # --- invoice record filter/fuzzy indexes ---------------------------------
    op.create_index("ix_invoice_records_currency", "invoice_records", ["currency"])
    op.create_index(
        "ix_invoice_records_supplier_norm_trgm",
        "invoice_records",
        ["supplier_name_norm"],
        postgresql_using="gin",
        postgresql_ops={"supplier_name_norm": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_invoice_records_number_norm_trgm",
        "invoice_records",
        ["invoice_number_norm"],
        postgresql_using="gin",
        postgresql_ops={"invoice_number_norm": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_validation_findings_document_status",
        "validation_findings",
        ["document_id", "status"],
    )

    # --- document chunks (BM25 + HNSW + tsvector fallback) -------------------
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("embedding", Vector(768), nullable=True),
        sa.Column("embedding_model", sa.String(length=128), nullable=True),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', coalesce(content, ''))", persisted=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "document_id", "chunk_index", name="uq_document_chunks_doc_index"
        ),
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
    op.create_index(
        "ix_document_chunks_document_page", "document_chunks", ["document_id", "page_no"]
    )
    op.create_index(
        "ix_document_chunks_tsv_gin", "document_chunks", ["tsv"], postgresql_using="gin"
    )
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_with={"m": 16, "ef_construction": 64},
    )
    if has_pg_search:
        op.execute(
            "CREATE INDEX ix_document_chunks_content_bm25 ON document_chunks "
            "USING paradedb (id, content)"
        )

    # --- reconciliations -----------------------------------------------------
    op.create_table(
        "reconciliations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_record_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("target_record_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("score", sa.Float(), nullable=False, server_default="0"),
        sa.Column(
            "field_results",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "line_item_results",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["source_document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["target_document_id"], ["documents.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_reconciliations_source_document_id", "reconciliations", ["source_document_id"]
    )
    op.create_index(
        "ix_reconciliations_target_document_id", "reconciliations", ["target_document_id"]
    )
    op.create_index("ix_reconciliations_batch_id", "reconciliations", ["batch_id"])
    op.create_index("ix_reconciliations_status", "reconciliations", ["status"])
    op.create_index("ix_reconciliations_created_at", "reconciliations", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_reconciliations_created_at", table_name="reconciliations")
    op.drop_index("ix_reconciliations_status", table_name="reconciliations")
    op.drop_index("ix_reconciliations_batch_id", table_name="reconciliations")
    op.drop_index("ix_reconciliations_target_document_id", table_name="reconciliations")
    op.drop_index("ix_reconciliations_source_document_id", table_name="reconciliations")
    op.drop_table("reconciliations")

    op.execute("DROP INDEX IF EXISTS ix_document_chunks_content_bm25")
    op.drop_index("ix_document_chunks_embedding_hnsw", table_name="document_chunks")
    op.drop_index("ix_document_chunks_tsv_gin", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_page", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_id", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index(
        "ix_validation_findings_document_status", table_name="validation_findings"
    )
    op.drop_index("ix_invoice_records_number_norm_trgm", table_name="invoice_records")
    op.drop_index("ix_invoice_records_supplier_norm_trgm", table_name="invoice_records")
    op.drop_index("ix_invoice_records_currency", table_name="invoice_records")

    op.drop_index("ix_documents_batch_id", table_name="documents")
    op.drop_index("ix_documents_review_state", table_name="documents")
    op.drop_index("ix_documents_review_status", table_name="documents")
    op.drop_index("ix_documents_doc_type", table_name="documents")
    op.drop_index("ix_documents_search_vector", table_name="documents")
    op.drop_column("documents", "search_vector")
    op.drop_constraint("fk_documents_batch_id", "documents", type_="foreignkey")
    op.drop_column("documents", "language")
    op.drop_column("documents", "uploaded_by")
    op.drop_column("documents", "batch_id")

    op.drop_index("ix_api_tokens_user_id", table_name="api_tokens")
    op.drop_table("api_tokens")
    op.drop_table("users")
    op.drop_index("ix_batches_created_at", table_name="batches")
    op.drop_table("batches")
