"""Add visual_segments and reconcile deferred E.3/D.4 foreign keys.

Revision ID: e2f1a8c3d502
Revises: d4e5f6a7b8c9
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from backend.app.database.models import VisualSegment

revision = "e2f1a8c3d502"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    VisualSegment.__table__.create(bind, checkfirst=True)

    if bind.dialect.name == "postgresql":
        # Preserve any pre-E.2 standalone vector rows lacking parent records in an audit table
        # so adding strict foreign keys succeeds cleanly on populated disposable databases.
        op.execute(
            """
            CREATE TABLE IF NOT EXISTS visual_vectors_v1_orphan_archive (
                LIKE visual_vectors_v1 INCLUDING DEFAULTS
            )
            """
        )
        op.execute(
            """
            WITH moved AS (
                DELETE FROM visual_vectors_v1 v
                WHERE NOT EXISTS (SELECT 1 FROM visual_observations o WHERE o.id = v.observation_id)
                   OR NOT EXISTS (SELECT 1 FROM visual_segments s WHERE s.id = v.segment_id)
                   OR NOT EXISTS (SELECT 1 FROM recordings r WHERE r.id = v.recording_id)
                RETURNING v.*
            )
            INSERT INTO visual_vectors_v1_orphan_archive
            SELECT * FROM moved
            """
        )
        op.execute(
            """
            UPDATE visual_observations o
            SET segment_id = NULL
            WHERE o.segment_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM visual_segments s WHERE s.id = o.segment_id)
            """
        )

        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_visual_observations_segment_id') THEN
                    ALTER TABLE visual_observations
                    ADD CONSTRAINT fk_visual_observations_segment_id
                    FOREIGN KEY (segment_id) REFERENCES visual_segments(id) ON DELETE SET NULL;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_visual_vectors_v1_observation_id') THEN
                    ALTER TABLE visual_vectors_v1
                    ADD CONSTRAINT fk_visual_vectors_v1_observation_id
                    FOREIGN KEY (observation_id) REFERENCES visual_observations(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_visual_vectors_v1_segment_id') THEN
                    ALTER TABLE visual_vectors_v1
                    ADD CONSTRAINT fk_visual_vectors_v1_segment_id
                    FOREIGN KEY (segment_id) REFERENCES visual_segments(id) ON DELETE CASCADE;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_visual_vectors_v1_recording_id') THEN
                    ALTER TABLE visual_vectors_v1
                    ADD CONSTRAINT fk_visual_vectors_v1_recording_id
                    FOREIGN KEY (recording_id) REFERENCES recordings(id) ON DELETE CASCADE;
                END IF;
            END $$;
            """
        )
    else:
        with op.batch_alter_table("visual_observations") as batch_op:
            batch_op.create_foreign_key(
                "fk_visual_observations_segment_id",
                "visual_segments",
                ["segment_id"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE visual_vectors_v1 DROP CONSTRAINT IF EXISTS fk_visual_vectors_v1_recording_id")
        op.execute("ALTER TABLE visual_vectors_v1 DROP CONSTRAINT IF EXISTS visual_vectors_v1_recording_id_fkey")
        op.execute("ALTER TABLE visual_vectors_v1 DROP CONSTRAINT IF EXISTS fk_visual_vectors_v1_segment_id")
        op.execute("ALTER TABLE visual_vectors_v1 DROP CONSTRAINT IF EXISTS visual_vectors_v1_segment_id_fkey")
        op.execute("ALTER TABLE visual_vectors_v1 DROP CONSTRAINT IF EXISTS fk_visual_vectors_v1_observation_id")
        op.execute("ALTER TABLE visual_vectors_v1 DROP CONSTRAINT IF EXISTS visual_vectors_v1_observation_id_fkey")
        op.execute("ALTER TABLE visual_observations DROP CONSTRAINT IF EXISTS fk_visual_observations_segment_id")
        op.execute("ALTER TABLE visual_observations DROP CONSTRAINT IF EXISTS visual_observations_segment_id_fkey")
        # Restore archived pre-E.2 vectors if any existed prior to upgrade
        op.execute(
            """
            DO $$
            BEGIN
                IF to_regclass('public.visual_vectors_v1_orphan_archive') IS NOT NULL THEN
                    INSERT INTO visual_vectors_v1
                    SELECT a.* FROM visual_vectors_v1_orphan_archive a
                    WHERE EXISTS (SELECT 1 FROM video_sources vs WHERE vs.id = a.source_id)
                      AND EXISTS (SELECT 1 FROM embedding_models em WHERE em.model_key = a.model_key)
                    ON CONFLICT (observation_id, model_key) DO NOTHING;
                END IF;
            END $$;
            """
        )
        op.execute("DROP TABLE IF EXISTS visual_vectors_v1_orphan_archive")
    else:
        with op.batch_alter_table("visual_observations") as batch_op:
            batch_op.drop_constraint("fk_visual_observations_segment_id", type_="foreignkey")

    VisualSegment.__table__.drop(bind, checkfirst=True)
    # Keep sa import used for static checks
    _ = sa
