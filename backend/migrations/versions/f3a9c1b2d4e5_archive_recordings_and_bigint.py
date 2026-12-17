"""Add B.3 archive recordings, coverage_intervals, and BigInteger temporal_events timestamps."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from backend.app.database.models import CoverageInterval, Recording

revision = "f3a9c1b2d4e5"
down_revision = "d182a20f91c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    Recording.__table__.create(op.get_bind(), checkfirst=True)
    CoverageInterval.__table__.create(op.get_bind(), checkfirst=True)

    with op.batch_alter_table("temporal_events") as batch_op:
        batch_op.alter_column(
            "first_observed_us",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "last_observed_us",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "confirmation_us",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("temporal_events") as batch_op:
        batch_op.alter_column(
            "confirmation_us",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "last_observed_us",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "first_observed_us",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    CoverageInterval.__table__.drop(op.get_bind(), checkfirst=True)
    Recording.__table__.drop(op.get_bind(), checkfirst=True)
