"""Add warehouse scan associations."""
from alembic import op

from backend.app.database.models import WarehouseScan

revision = "d182a20f91c4"
down_revision = "b067e3fd77c2"


def upgrade() -> None:
    WarehouseScan.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    WarehouseScan.__table__.drop(op.get_bind(), checkfirst=True)
