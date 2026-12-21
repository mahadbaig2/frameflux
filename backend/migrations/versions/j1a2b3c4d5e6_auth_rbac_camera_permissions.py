"""Add users, camera_permissions, auth_sessions, audit_logs, and upload_assets for J.1.

Revision ID: j1a2b3c4d5e6
Revises: e4a2b9d1c603
"""
from __future__ import annotations

from alembic import op

from backend.app.database.models import AuditLog, AuthSession, CameraPermission, UploadAsset, User

revision = "j1a2b3c4d5e6"
down_revision = "e4a2b9d1c603"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    User.__table__.create(bind, checkfirst=True)
    CameraPermission.__table__.create(bind, checkfirst=True)
    AuthSession.__table__.create(bind, checkfirst=True)
    AuditLog.__table__.create(bind, checkfirst=True)
    UploadAsset.__table__.create(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    UploadAsset.__table__.drop(bind, checkfirst=True)
    AuditLog.__table__.drop(bind, checkfirst=True)
    AuthSession.__table__.drop(bind, checkfirst=True)
    CameraPermission.__table__.drop(bind, checkfirst=True)
    User.__table__.drop(bind, checkfirst=True)
