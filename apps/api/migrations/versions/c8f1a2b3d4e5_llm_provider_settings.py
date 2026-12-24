"""In-app LLM provider settings singleton (encrypted API key at rest)

Revision ID: c8f1a2b3d4e5
Revises: b3c4d5e6f7a8
Create Date: 2026-12-24 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8f1a2b3d4e5"
down_revision: str | None = "b3c4d5e6f7a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_provider_settings",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("model", sa.String(length=256), nullable=False),
        sa.Column(
            "api_style",
            sa.String(length=32),
            nullable=False,
            server_default="chat_completions",
        ),
        sa.Column("api_key_encrypted", sa.Text(), nullable=True),
        sa.Column("extra_headers", sa.Text(), nullable=True),
        sa.Column("session_id", sa.String(length=256), nullable=True),
        sa.Column(
            "updated_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("llm_provider_settings")
