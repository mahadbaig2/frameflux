"""OP.4 perception provenance columns on sessions, events, and observations.

Revision ID: e5f6a7b8c9d0
Revises: e4a2b9d1c603
Create Date: 2026-12-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "e5f6a7b8c9d0"
down_revision = "e4a2b9d1c603"
branch_labels = None
depends_on = None


def _existing_columns(table_name: str) -> set[str]:
    if context.is_offline_mode():
        return set()
    inspector = sa.inspect(op.get_bind())
    return {col["name"] for col in inspector.get_columns(table_name)}


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if column.name not in _existing_columns(table_name):
        op.add_column(table_name, column)


def _drop_column_if_present(table_name: str, column_name: str) -> None:
    if context.is_offline_mode() or column_name in _existing_columns(table_name):
        op.drop_column(table_name, column_name)


def upgrade() -> None:
    _add_column_if_missing(
        "stream_sessions",
        sa.Column("tracker_config_hash", sa.String(length=64), nullable=True),
    )
    _add_column_if_missing(
        "stream_sessions",
        sa.Column("rule_config_hash", sa.String(length=64), nullable=True),
    )
    _add_column_if_missing(
        "stream_sessions",
        sa.Column("detector_release_id", sa.String(length=128), nullable=True),
    )

    _add_column_if_missing(
        "temporal_events",
        sa.Column("tracker_config_hash", sa.String(length=64), nullable=True),
    )
    _add_column_if_missing(
        "temporal_events",
        sa.Column("detector_release_id", sa.String(length=128), nullable=True),
    )

    _add_column_if_missing(
        "visual_observations",
        sa.Column("tracker_config_hash", sa.String(length=64), nullable=True),
    )
    _add_column_if_missing(
        "visual_observations",
        sa.Column("rule_revision", sa.Integer(), nullable=True),
    )
    _add_column_if_missing(
        "visual_observations",
        sa.Column("geometry_revision", sa.Integer(), nullable=True),
    )
    _add_column_if_missing(
        "visual_observations",
        sa.Column("detector_release_id", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    for col in ("detector_release_id", "geometry_revision", "rule_revision", "tracker_config_hash"):
        _drop_column_if_present("visual_observations", col)

    for col in ("detector_release_id", "tracker_config_hash"):
        _drop_column_if_present("temporal_events", col)

    for col in ("detector_release_id", "rule_config_hash", "tracker_config_hash"):
        _drop_column_if_present("stream_sessions", col)
