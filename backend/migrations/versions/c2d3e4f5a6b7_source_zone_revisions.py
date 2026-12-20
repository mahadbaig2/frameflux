"""Add source_zones, source_zone_revisions, and temporal_events.geometry_revision for D.2."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

from backend.app.database.models import SourceZone, SourceZoneRevision

revision = "c2d3e4f5a6b7"
down_revision = "b5a1c2d3e4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    SourceZone.__table__.create(bind, checkfirst=True)
    SourceZoneRevision.__table__.create(bind, checkfirst=True)
    if context.is_offline_mode():
        op.add_column("temporal_events", sa.Column("geometry_revision", sa.Integer(), nullable=True))
    else:
        inspector = sa.inspect(bind)
        cols = {col["name"] for col in inspector.get_columns("temporal_events")}
        if "geometry_revision" not in cols:
            op.add_column("temporal_events", sa.Column("geometry_revision", sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if context.is_offline_mode():
        op.drop_column("temporal_events", "geometry_revision")
    else:
        inspector = sa.inspect(bind)
        cols = {col["name"] for col in inspector.get_columns("temporal_events")}
        if "geometry_revision" in cols:
            op.drop_column("temporal_events", "geometry_revision")
    SourceZoneRevision.__table__.drop(bind, checkfirst=True)
    SourceZone.__table__.drop(bind, checkfirst=True)
