"""Persistence, API, concurrency, and session isolation tests for D.2 source-scoped zone revisions."""
from __future__ import annotations

import asyncio
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from backend.app.main import app
from backend.app.streams import session_manager


def _poly(x1: float = 0.2, y1: float = 0.2, x2: float = 0.8, y2: float = 0.8) -> list[dict[str, float]]:
    return [
        {"x": x1, "y": y1},
        {"x": x2, "y": y1},
        {"x": x2, "y": y2},
        {"x": x1, "y": y2},
    ]


def test_alembic_upgrade_head_on_disposable_sqlite(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "d2_mig.sqlite"
    url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("FRAMEFLUX_DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")

    eng = create_engine(url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    assert "source_zones" in tables
    assert "source_zone_revisions" in tables
    ev_cols = {c["name"] for c in insp.get_columns("temporal_events")}
    assert "geometry_revision" in ev_cols
    eng.dispose()


def test_source_scoped_zone_crud_revisions_scoping_and_conflicts() -> None:
    with TestClient(app) as client:
        s1 = client.post("/api/v1/sources", json={"name": "Cam A", "source_type": "demo", "uri": "/demo.mp4"}).json()["id"]
        s2 = client.post("/api/v1/sources", json={"name": "Cam B", "source_type": "demo", "uri": "/demo.mp4"}).json()["id"]

        # Invalid polygon rejected (422)
        bad = client.post(
            f"/api/v1/sources/{s1}/zones",
            json={
                "name": "Bad",
                "kind": "receiving",
                "points": [{"x": 0.1, "y": 0.1}, {"x": 0.2, "y": 0.2}, {"x": 0.3, "y": 0.3}],
            },
        )
        assert bad.status_code == 422

        # Create zone on source 1 (revision=1, parent_revision=None)
        z1_resp = client.post(
            f"/api/v1/sources/{s1}/zones",
            json={"name": "Receiving", "kind": "receiving", "points": _poly(0.1, 0.1, 0.5, 0.5)},
        )
        assert z1_resp.status_code == 201, z1_resp.text
        z1 = z1_resp.json()
        zone_id = z1["zone_id"]
        assert z1["source_id"] == s1
        assert z1["current_revision"] == 1
        assert z1["parent_revision"] is None
        assert z1["confirm_samples"] == 2
        assert z1["anchor_policy"] == "bottom_center"

        # Duplicate name within same source rejected (409)
        dup_same = client.post(
            f"/api/v1/sources/{s1}/zones",
            json={"name": "Receiving", "kind": "receiving", "points": _poly(0.2, 0.2, 0.6, 0.6)},
        )
        assert dup_same.status_code == 409

        # Same human-readable name allowed on different source (s2)
        z2_resp = client.post(
            f"/api/v1/sources/{s2}/zones",
            json={"name": "Receiving", "kind": "receiving", "points": _poly(0.1, 0.1, 0.5, 0.5)},
        )
        assert z2_resp.status_code == 201
        assert z2_resp.json()["zone_id"] != zone_id

        # Strict source scoping: reading/updating s1's zone under s2 returns 404
        assert client.get(f"/api/v1/sources/{s2}/zones/{zone_id}").status_code == 404
        assert (
            client.patch(
                f"/api/v1/sources/{s2}/zones/{zone_id}",
                json={"expected_revision": 1, "name": "Hacked"},
            ).status_code
            == 404
        )

        # Update zone on s1 -> revision=2, parent_revision=1, stable zone_id preserved
        upd = client.patch(
            f"/api/v1/sources/{s1}/zones/{zone_id}",
            json={"expected_revision": 1, "points": _poly(0.2, 0.2, 0.7, 0.7), "min_dwell_ms": 500},
        )
        assert upd.status_code == 200, upd.text
        u_json = upd.json()
        assert u_json["zone_id"] == zone_id
        assert u_json["current_revision"] == 2
        assert u_json["parent_revision"] == 1
        assert u_json["geometry_sha256"] != z1["geometry_sha256"]

        # Stale expected_revision=1 returns 409
        stale = client.patch(
            f"/api/v1/sources/{s1}/zones/{zone_id}",
            json={"expected_revision": 1, "name": "Stale"},
        )
        assert stale.status_code == 409

        # Historical revision 1 remains immutable and readable
        revs = client.get(f"/api/v1/sources/{s1}/zones/{zone_id}/revisions").json()
        assert [r["revision"] for r in revs] == [1, 2]
        assert revs[0]["points"] == _poly(0.1, 0.1, 0.5, 0.5)
        assert revs[1]["points"] == _poly(0.2, 0.2, 0.7, 0.7)
        rev1_direct = client.get(f"/api/v1/sources/{s1}/zones/{zone_id}?revision=1").json()
        assert rev1_direct["geometry_sha256"] == z1["geometry_sha256"]


def test_concurrent_zone_edits_and_session_revision_isolation() -> None:
    with TestClient(app) as client:
        s1 = client.post("/api/v1/sources", json={"name": f"Cam-{uuid4()}", "source_type": "demo", "uri": "/demo.mp4"}).json()["id"]
        z = client.post(
            f"/api/v1/sources/{s1}/zones",
            json={"name": "Dock", "kind": "loading_bay", "points": _poly(0.1, 0.1, 0.4, 0.4)},
        ).json()
        zone_id = z["zone_id"]

        # Start session 1 -> pins revision 1
        sess1 = client.post(f"/api/v1/sources/{s1}/sessions", json={}).json()["session_id"]
        managed1 = session_manager.get(sess1)
        assert managed1 is not None

        # Concurrent PATCHes with expected_revision=1 -> one succeeds (200), one conflicts (409)
        async def _race() -> list[int]:
            import httpx

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                r_a, r_b = await asyncio.gather(
                    ac.patch(
                        f"/api/v1/sources/{s1}/zones/{zone_id}",
                        json={"expected_revision": 1, "points": _poly(0.2, 0.2, 0.6, 0.6)},
                    ),
                    ac.patch(
                        f"/api/v1/sources/{s1}/zones/{zone_id}",
                        json={"expected_revision": 1, "points": _poly(0.3, 0.3, 0.7, 0.7)},
                    ),
                )
            return sorted([r_a.status_code, r_b.status_code])

        statuses = client.portal.call(_race)
        assert statuses == [200, 409]

        # Stop session 1 and start session 2 -> session 2 loads revision 2
        assert client.delete(f"/api/v1/sessions/{sess1}").is_success
        sess2 = client.post(f"/api/v1/sources/{s1}/sessions", json={}).json()["session_id"]
        assert client.get(f"/api/v1/sources/{s1}/zones/{zone_id}").json()["current_revision"] == 2
        assert client.delete(f"/api/v1/sessions/{sess2}").is_success
