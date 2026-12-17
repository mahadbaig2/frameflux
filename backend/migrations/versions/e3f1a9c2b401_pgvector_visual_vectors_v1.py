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

from alembic import op

from backend.app.database.models import EmbeddingModelRecord, VisualVectorV1

revision = "e3f1a9c2b401"
down_revision = "d182a20f91c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    EmbeddingModelRecord.__table__.create(bind, checkfirst=True)
    VisualVectorV1.__table__.create(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    VisualVectorV1.__table__.drop(bind, checkfirst=True)
    EmbeddingModelRecord.__table__.drop(bind, checkfirst=True)
