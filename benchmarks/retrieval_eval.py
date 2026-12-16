"""Reproducible 50-query retrieval evaluation for PRD Phase 5."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.database import AsyncSessionLocal, StreamSession, TemporalEvent, VideoSource
from backend.app.main import app


def run_eval() -> dict:
    source_id = str(uuid4())
    session_id = str(uuid4())
    classes = ["pallet", "forklift", "stillage", "pallet_truck", "small_load_carrier"]
    zones = [("pickup", "Pickup aisle"), ("exit", "Exit aisle"), ("dock", "Loading dock")]

    async def seed():
        async with AsyncSessionLocal() as db:
            db.add(VideoSource(id=source_id, name="Eval Warehouse", source_type="file", config_json={}))
            await db.flush()
            db.add(StreamSession(id=session_id, source_id=source_id, status="stopped"))
            await db.flush()
            events = []
            for i in range(30):
                cls = classes[i % len(classes)]
                zid, zname = zones[i % len(zones)]
                ev_id = str(uuid4())
                events.append((ev_id, cls, zid, zname))
                db.add(
                    TemporalEvent(
                        id=ev_id,
                        session_id=session_id,
                        stream_id=source_id,
                        source_name="Eval Warehouse",
                        event_type="object_entered_zone",
                        object_class=cls,
                        track_id=str(i + 1),
                        geometry_id=zid,
                        geometry_name=zname,
                        confirmation_us=(i + 1) * 1_000_000,
                        confidence_mean=0.82,
                        confidence_max=0.90,
                        idempotency_key=str(uuid4()),
                    )
                )
            await db.commit()
            return events

    with TestClient(app) as client:
        seeded = client.portal.call(seed)

        # Build 50 judged queries: 40 positive queries + 10 negative/no-answer queries
        queries: list[tuple[str, str | None, str | None]] = []
        for idx in range(40):
            ev_id, cls, _zid, zname = seeded[idx % len(seeded)]
            queries.append((f"{cls} {zname}", cls, ev_id))
        for neg in [
            "airplane", "elephant", "submarine", "helicopter", "giraffe",
            "train", "boat", "surfboard", "umbrella", "toothbrush",
        ]:
            queries.append((neg, None, None))

        r1 = r5 = r10 = 0
        mrr_sum = 0.0
        positive_count = 0
        abstention_correct = 0
        negative_count = 0
        citations_valid = 0
        citations_total = 0

        for q, cls, _expected_id in queries:
            body = {"query": q, "limit": 10}
            if cls:
                body["object_class"] = cls
            res = client.post("/api/v1/search", json=body).json()
            results = res["results"]
            if cls is None:
                negative_count += 1
                if len(results) == 0:
                    abstention_correct += 1
                continue

            positive_count += 1
            hit_ranks = [i + 1 for i, item in enumerate(results) if item["object_class"] == cls]
            if hit_ranks:
                best = hit_ranks[0]
                if best <= 1:
                    r1 += 1
                if best <= 5:
                    r5 += 1
                if best <= 10:
                    r10 += 1
                mrr_sum += 1.0 / best

            assist = client.post("/api/v1/assistant", json={"question": f"When was {cls} visible?"}).json()
            for c in assist.get("citations", []):
                citations_total += 1
                if c["object_class"] == cls:
                    citations_valid += 1

        report = {
            "total_queries": len(queries),
            "positive_queries": positive_count,
            "negative_queries": negative_count,
            "recall_at_1": round(r1 / max(1, positive_count), 4),
            "recall_at_5": round(r5 / max(1, positive_count), 4),
            "recall_at_10": round(r10 / max(1, positive_count), 4),
            "mrr": round(mrr_sum / max(1, positive_count), 4),
            "abstention_accuracy": round(abstention_correct / max(1, negative_count), 4),
            "citation_validity": round(citations_valid / max(1, citations_total), 4),
        }
        Path(".models/warehouse/retrieval_eval.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return report


if __name__ == "__main__":
    run_eval()
