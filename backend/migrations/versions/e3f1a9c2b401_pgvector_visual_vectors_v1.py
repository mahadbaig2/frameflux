"""Add embedding_models and pgvector-backed visual_vectors_v1 (512-dim).

Revision ID: e3f1a9c2b401
Revises: d182a20f91c4
Dependencies:
- E.1 (`openclip-vit-b-32-laion2b_s34b_b79k`, 512-dim float32 L2-normalized).
- Logical references to `recordings.id` (B.3), `visual_segments.id` (E.2), and
  `visual_observations.id` (D.4/E.2) are stored without cross-table FKs until
  those owning milestones land their parent tables.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

from backend.app.database.models import EmbeddingModelRecord

revision = "e3f1a9c2b401"
down_revision = "d182a20f91c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    EmbeddingModelRecord.__table__.create(bind, checkfirst=True)
    vec_type = Vector(512) if bind.dialect.name == "postgresql" else sa.JSON()
    op.create_table(
        "visual_vectors_v1",
        sa.Column("observation_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "model_key",
            sa.String(length=128),
            sa.ForeignKey("embedding_models.model_key", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "source_id",
            sa.String(length=36),
            sa.ForeignKey("video_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_id", sa.String(length=36), nullable=False),
        sa.Column("recording_id", sa.String(length=36), nullable=False),
        sa.Column("capture_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("checkpoint_digest", sa.String(length=64), nullable=False),
        sa.Column("preprocess_revision", sa.String(length=200), nullable=False),
        sa.Column("tokenizer_revision", sa.String(length=200), nullable=False),
        sa.Column("embedding", vec_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )
    op.create_index("ix_visual_vectors_v1_source_capture", "visual_vectors_v1", ["source_id", "capture_at"], if_not_exists=True)
    op.create_index(
        "ix_visual_vectors_v1_model_avail_capture",
        "visual_vectors_v1",
        ["model_key", "is_available", "capture_at"],
        if_not_exists=True,
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("visual_vectors_v1")
    EmbeddingModelRecord.__table__.drop(bind, checkfirst=True)
