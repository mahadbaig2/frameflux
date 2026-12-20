"""Add epoch_id, clock_quality, capture_at, and recording_id to temporal_events for D.3."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "d3e4f5a6b7c8"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column("temporal_events", sa.Column("epoch_id", sa.String(length=36), nullable=True))
        op.add_column(
            "temporal_events",
            sa.Column("clock_quality", sa.String(length=32), nullable=False, server_default="unknown"),
        )
        op.add_column("temporal_events", sa.Column("capture_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column("temporal_events", sa.Column("recording_id", sa.String(length=36), nullable=True))
        op.create_index("ix_temporal_events_epoch_id", "temporal_events", ["epoch_id"])
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {col["name"] for col in inspector.get_columns("temporal_events")}
    indexes = {idx["name"] for idx in inspector.get_indexes("temporal_events")}
    if "epoch_id" not in cols:
        op.add_column("temporal_events", sa.Column("epoch_id", sa.String(length=36), nullable=True))
    if "clock_quality" not in cols:
        op.add_column(
            "temporal_events",
            sa.Column("clock_quality", sa.String(length=32), nullable=False, server_default="unknown"),
        )
    if "capture_at" not in cols:
        op.add_column("temporal_events", sa.Column("capture_at", sa.DateTime(timezone=True), nullable=True))
    if "recording_id" not in cols:
        op.add_column("temporal_events", sa.Column("recording_id", sa.String(length=36), nullable=True))
    if "ix_temporal_events_epoch_id" not in indexes:
        op.create_index("ix_temporal_events_epoch_id", "temporal_events", ["epoch_id"])


def downgrade() -> None:
    if context.is_offline_mode():
        op.drop_index("ix_temporal_events_epoch_id", table_name="temporal_events")
        op.drop_column("temporal_events", "recording_id")
        op.drop_column("temporal_events", "capture_at")
        op.drop_column("temporal_events", "clock_quality")
        op.drop_column("temporal_events", "epoch_id")
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {col["name"] for col in inspector.get_columns("temporal_events")}
    indexes = {idx["name"] for idx in inspector.get_indexes("temporal_events")}
    if "ix_temporal_events_epoch_id" in indexes:
        op.drop_index("ix_temporal_events_epoch_id", table_name="temporal_events")
    for col in ("recording_id", "capture_at", "clock_quality", "epoch_id"):
        if col in cols:
            op.drop_column("temporal_events", col)
