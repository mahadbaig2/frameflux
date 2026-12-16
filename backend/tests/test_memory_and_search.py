"""Integration tests for Phase 4 visual memory retention, clips, expiry, reconciliation, and Phase 5 search."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core import settings
from backend.app.database import AsyncSessionLocal, EventEvidence, StreamSession, TemporalEvent, VideoSource
from backend.app.main import app
from backend.app.memory import retain_event_clip


def test_clip_retention_expiry_reconcile_and_hybrid_search(tmp_path: Path) -> None:
    source_id = str(uuid4())
    session_id = str(uuid4())
    event_id = str(uuid4())

    async def seed_and_retain():
        async with AsyncSessionLocal() as db:
            db.add(VideoSource(id=source_id, name="Warehouse Cam", source_type="demo", config_json={}))
            await db.flush()
            db.add(StreamSession(id=session_id, source_id=source_id, status="stopped"))
            await db.flush()
            db.add(
                TemporalEvent(
                    id=event_id,
                    session_id=session_id,
                    stream_id=source_id,
                    source_name="Warehouse Cam",
                    event_type="object_appeared",
                    object_class="car",
                    track_id="1",
                    confirmation_us=1_000_000,
                    confidence_mean=0.9,
                    confidence_max=0.95,
                    idempotency_key=str(uuid4()),
                )
            )
            await db.commit()
            ev = await retain_event_clip(
                db,
                event_id=event_id,
                source_path=Path("public/demo.mp4"),
                start_s=0.0,
                end_s=1.5,
                caption="Car appeared on Warehouse Cam",
            )
            return ev.id if ev else None

    with TestClient(app) as client:
        clip_id = client.portal.call(seed_and_retain)
        assert clip_id is not None

        # Verify clip is playable via /api/v1/evidence/{id}/file
        r_file = client.get(f"/api/v1/evidence/{clip_id}/file")
        assert r_file.status_code == 200
        assert r_file.headers["content-type"].startswith("video/mp4")

        # Write an orphan file and verify reconcile removes it
        orphan = settings.evidence_dir / "orphan_test.jpg"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_bytes(b"orphan")
        r_rec = client.post("/api/v1/evidence/reconcile")
        assert r_rec.status_code == 200
        assert r_rec.json()["orphan_files_removed"] >= 1
        assert not orphan.exists()

        # Hybrid search finds the event and its clip
        r_search = client.post("/api/v1/search", json={"query": "car Warehouse"})
        assert r_search.status_code == 200
        assert any(item["event_id"] == event_id for item in r_search.json()["results"])

        # Forklift malfunction abstention
        r_assist = client.post("/api/v1/assistant", json={"question": "Why did forklift F12 malfunction?"})
        assert r_assist.status_code == 200
        assert r_assist.json()["uncertainty"] == "abstained_no_maintenance_record"

        # Expire the clip and verify sweep purges file and metadata
        async def expire_clip():
            async with AsyncSessionLocal() as db:
                row = await db.get(EventEvidence, clip_id)
                assert row is not None
                row.expires_at = datetime.now(UTC) - timedelta(minutes=5)
                await db.commit()

        client.portal.call(expire_clip)
        r_sweep = client.post("/api/v1/evidence/sweep")
        assert r_sweep.status_code == 200
        assert r_sweep.json()["expired_rows"] >= 1
        assert client.get(f"/api/v1/evidence/{clip_id}/file").status_code == 404
