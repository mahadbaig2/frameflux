"""Add durable index_jobs table for B.5 archive indexing foundation."""
from __future__ import annotations

from alembic import op

from backend.app.database.models import IndexJob

revision = "b5a1c2d3e4f6"
down_revision = "a5f131caadad"
branch_labels = None
depends_on = None


def upgrade() -> None:
    IndexJob.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    IndexJob.__table__.drop(op.get_bind(), checkfirst=True)
