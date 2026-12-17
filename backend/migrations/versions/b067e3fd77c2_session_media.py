"""Create missing baseline tables and store the exact input used by each session.

The original initial revision was empty. Existing installations used create_all.
Do not drop existing baseline data on downgrade.
"""
from alembic import op

from backend.app.database.models import Base, SessionMedia

revision = "b067e3fd77c2"
down_revision = "e405ea7bfb14"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    SessionMedia.__table__.drop(op.get_bind(), checkfirst=True)
