from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.database import AsyncSessionLocal, StreamSession, TemporalEvent, VideoSource
from backend.app.database.models import SessionMedia
from backend.app.main import app


async def seed(source_id):
    session_id = str(uuid4())

    def event(kind, seconds, zone=None, track="7"):
        return TemporalEvent(
            id=str(uuid4()), session_id=session_id, stream_id=source_id, source_name="Receiving camera",
            event_type=kind, object_class="pallet", track_id=track,
            geometry_id=zone, geometry_name={"A": "Receiving", "B": "Staging"}.get(zone),
            confirmation_us=seconds * 1_000_000, idempotency_key=str(uuid4()),
            coverage_status="interrupted" if kind == "coverage_interrupted" else "covered",
            gap_flag=kind == "coverage_interrupted",
        )

    arrival = event("object_entered_zone", 12, "B")
    entry = event("object_entered_zone", 2, "A")
    wrong_track = event("object_entered_zone", 8, "B", track="8")
    exit_event = event("object_exited_zone", 6, "A")
    interrupted = event("object_entered_zone", 20, "A")
    async with AsyncSessionLocal() as db:
        db.add(VideoSource(id=source_id, name="Receiving camera", source_type="demo", config_json={
            "zones": [{"id": "A", "name": "Receiving"}, {"id": "B", "name": "Staging"}]
        }))
        await db.flush()
        db.add(StreamSession(id=session_id, source_id=source_id, status="stopped", stopped_at=datetime.now(UTC)))
        await db.flush()
        db.add(SessionMedia(session_id=session_id, kind="demo", fps=5, threshold=.55))
        db.add_all([entry, wrong_track, exit_event, arrival, interrupted, event("object_exited_zone", 22, "A"),
                    event("coverage_interrupted", 23), event("object_entered_zone", 26, "B")])
        await db.commit()
    return entry.id, interrupted.id, arrival.id


def test_warehouse_scan_and_cited_clip_after_restart():
    source_id = str(uuid4())

    async def seed_fixture():
        return await seed(source_id)

    with TestClient(app) as client:
        entry, interrupted, arrival = client.portal.call(seed_fixture)
        header = "scan_id,sku,unit_id,entry_event_id\n"
        log = header + f"{source_id}-1,sku47,PALLET-12,{entry}\n{source_id}-2,SKU47,PALLET-13,{interrupted}\n"
        path = "/api/v1/warehouse/"
        files = {"file": ("scans.csv", log, "text/csv")}
        assert client.post(path + "scans", files=files).json() == {"imported": 2, "repeated": 0}
        assert client.post(path + "scans", files=files).json() == {"imported": 0, "repeated": 2}
        changed = log.replace("PALLET-12", "PALLET-X")
        assert client.post(path+"scans", files={"file": ("scans.csv", changed)}).status_code == 409

    with TestClient(app) as client:
        query = {"source_id": source_id, "from_zone_id": "A", "to_zone_id": "B",
                 "question": "When did the SKU47 items move?"}
        result = client.post(path+"movements", json=query).json()
        match, = result["matches"]
        assert match["unit_id"] == "PALLET-12"
        assert match["departed_s"] == 6
        assert match["arrived_s"] == 12
        assert match["clip"]["url"] == "/demo.mp4"
        assert (match["clip"]["start_s"], match["clip"]["end_s"]) == (4, 15)
        assert match["evidence_event_ids"][-1] == arrival
        assert client.post(path+"movements", json={**query, "question": "SKU48"}).json()["status"] == "insufficient_evidence"
        assert client.post(path+"movements", json={**query, "question": "When did forklift F12 malfunction?"}).json()["status"] == "unsupported"
        assert client.delete("/api/v1/events/"+entry).is_success
        assert client.post(path+"movements", json=query).json()["matches"] == []


def test_warehouse_rejects_movement_across_class_change():
    source_id = str(uuid4())
    session_id = str(uuid4())

    async def seed_class_flip():
        entry = TemporalEvent(
            id=str(uuid4()), session_id=session_id, stream_id=source_id, source_name="Aisle",
            event_type="object_entered_zone", object_class="pallet", track_id="9",
            geometry_id="A", geometry_name="Pickup", confirmation_us=2_000_000, idempotency_key=str(uuid4()),
            coverage_status="covered", gap_flag=False,
        )
        exit_flipped = TemporalEvent(
            id=str(uuid4()), session_id=session_id, stream_id=source_id, source_name="Aisle",
            event_type="object_exited_zone", object_class="forklift", track_id="9",
            geometry_id="A", geometry_name="Pickup", confirmation_us=4_000_000, idempotency_key=str(uuid4()),
            coverage_status="covered", gap_flag=False,
        )
        arrival_flipped = TemporalEvent(
            id=str(uuid4()), session_id=session_id, stream_id=source_id, source_name="Aisle",
            event_type="object_entered_zone", object_class="forklift", track_id="9",
            geometry_id="B", geometry_name="Exit", confirmation_us=6_000_000, idempotency_key=str(uuid4()),
            coverage_status="covered", gap_flag=False,
        )
        async with AsyncSessionLocal() as db:
            pts = [{"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 0.0}, {"x": 1.0, "y": 1.0}]
            db.add(VideoSource(id=source_id, name="Aisle", source_type="demo", config_json={
                "zones": [{"id": "A", "name": "Pickup", "points": pts}, {"id": "B", "name": "Exit", "points": pts}]
            }))
            await db.flush()
            db.add(StreamSession(id=session_id, source_id=source_id, status="stopped", stopped_at=datetime.now(UTC)))
            await db.flush()
            db.add_all([entry, exit_flipped, arrival_flipped])
            await db.commit()
        return entry.id

    with TestClient(app) as client:
        entry_id = client.portal.call(seed_class_flip)
        files = {"file": ("scans.csv", f"scan_id,sku,unit_id,entry_event_id\n{source_id}-flip,SKU99,PALLET-99,{entry_id}\n", "text/csv")}
        assert client.post("/api/v1/warehouse/scans", files=files).json() == {"imported": 1, "repeated": 0}
        res = client.post("/api/v1/warehouse/movements", json={
            "source_id": source_id, "from_zone_id": "A", "to_zone_id": "B", "question": "SKU99"
        }).json()
        assert res["status"] == "insufficient_evidence"
        assert res["matches"] == []
