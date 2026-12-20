"""Add visual_observations table for D.4 archive observation and crop provenance."""
from __future__ import annotations

from alembic import op

from backend.app.database.models import VisualObservation

revision = "d4e5f6a7b8c9"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    VisualObservation.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    VisualObservation.__table__.drop(op.get_bind(), checkfirst=True)
