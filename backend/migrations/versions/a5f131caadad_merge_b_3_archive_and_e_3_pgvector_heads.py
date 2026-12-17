"""Merge B.3 archive and E.3 pgvector heads

Revision ID: a5f131caadad
Revises: f3a9c1b2d4e5, e3f1a9c2b401
Create Date: 2026-12-18 03:22:19.900864
"""
from __future__ import annotations

from collections.abc import Sequence

revision: str = 'a5f131caadad'
down_revision: str | Sequence[str] | None = ('f3a9c1b2d4e5', 'e3f1a9c2b401')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
