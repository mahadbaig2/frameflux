"""Add index_versions, index_cutover_audit, and coverage_intervals.index_version for E.4.

Revision ID: e4a2b9d1c603
Revises: e2f1a8c3d502
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from backend.app.database.models import IndexCutoverAudit, IndexVersion

revision = "e4a2b9d1c603"
down_revision = "e2f1a8c3d502"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    IndexVersion.__table__.create(bind, checkfirst=True)
    IndexCutoverAudit.__table__.create(bind, checkfirst=True)

    inspector = sa.inspect(bind)
    cov_cols = {c["name"] for c in inspector.get_columns("coverage_intervals")}
    if "index_version" not in cov_cols:
        op.add_column("coverage_intervals", sa.Column("index_version", sa.String(length=128), nullable=True))
    cov_indexes = {idx["name"] for idx in inspector.get_indexes("coverage_intervals")}
    if "ix_coverage_intervals_index_version" not in cov_indexes:
        op.create_index("ix_coverage_intervals_index_version", "coverage_intervals", ["index_version"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cov_indexes = {idx["name"] for idx in inspector.get_indexes("coverage_intervals")}
    if "ix_coverage_intervals_index_version" in cov_indexes:
        op.drop_index("ix_coverage_intervals_index_version", table_name="coverage_intervals")
    cov_cols = {c["name"] for c in inspector.get_columns("coverage_intervals")}
    if "index_version" in cov_cols:
        op.drop_column("coverage_intervals", "index_version")

    IndexCutoverAudit.__table__.drop(bind, checkfirst=True)
    IndexVersion.__table__.drop(bind, checkfirst=True)
