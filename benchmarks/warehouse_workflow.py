"""Replay the cropped TalTech fixture against a local FrameFlux API with an evaluation database."""
import argparse
import asyncio
import csv
import io
import json
from pathlib import Path
from uuid import uuid4

import httpx
import websockets


def zone(key, name, low, high):
    return {
        "id": key, "name": name, "classes": ["pallet"],
        "points": [{"x": x, "y": y} for x, y in ((0.15, low), (0.93, low), (0.93, high), (0.15, high))],
    }


async def run(base_url, video, output):
    zones = [zone("pickup", "Pickup aisle", 0.12, 0.37), zone("exit", "Exit aisle", 0.70, 0.90)]
    async with httpx.AsyncClient(base_url=base_url, timeout=60) as api:
        async def post(path, **kwargs):
            response = await api.post(path, **kwargs)
            response.raise_for_status()
            return response.json()

        with video.open("rb") as clip:
            asset = await post("/api/v1/uploads", files={"file": (video.name, clip, "video/mp4")})
        source = await post("/api/v1/sources", json={
            "name": f"TalTech aisle replay {uuid4().hex[:8]}", "source_type": "file",
            "config": {"zones": zones, "model_id": "warehouse-loco"},
        })
        started = await post(f"/api/v1/sources/{source['id']}/sessions", json={"threshold": 0.18, "fps": 5})
        session = started["session_id"]
        root = f"/api/v1/sessions/{session}"
        try:
            route = base_url.replace("http://", "ws://", 1) + started["ws_path"]
            async with websockets.connect(route) as ws:
                await post(root+"/media", json={"kind": "file", "upload_id": asset["upload_id"]})
                predicted = 0
                for sample in range(55):
                    # The offline 5 Hz runner chooses the first 24 Hz frame at or after the sample.
                    index = (sample * 24 + 4) // 5
                    await ws.send(json.dumps({"position": (index+0.01)/24}))
                    async with asyncio.timeout(15):
                        while True:
                            msg = json.loads(await ws.recv())
                            if msg.get("state") == "failed":
                                raise RuntimeError(msg.get("message", "Worker failed"))
                            if msg["type"] == "prediction":
                                predicted += 1
                                break
                (await api.delete(root)).raise_for_status()
        except Exception:
            await api.delete(root)
            raise
        history = (await api.get("/api/v1/events", params={"session_id": session, "limit": 200})).raise_for_status().json()
        pickup = next(event for event in history if event["geometry_id"] == "pickup"
                      and event["event_type"] == "object_entered_zone"
                      and 4.8 <= event["confirmation_us"]/1e6 <= 5.7)
        scan = io.StringIO()
        writer = csv.writer(scan)
        writer.writerow(["scan_id", "sku", "unit_id", "entry_event_id"])
        writer.writerow([f"scan-{session[:8]}", "SKU47", "PALLET-47", pickup["id"]])
        files = {"file": ("scans.csv", scan.getvalue(), "text/csv")}
        log = await post("/api/v1/warehouse/scans", files=files)
        assert log["imported"] == 1, log
        assert (await post("/api/v1/warehouse/scans", files=files))["repeated"] == 1
        query = {"source_id": source["id"], "from_zone_id": "pickup", "to_zone_id": "exit"}
        result = await post("/api/v1/warehouse/movements", json={**query, "question": "When did SKU47 move?"})
        (match,) = result["matches"]
        assert match["unit_id"] == "PALLET-47" and match["evidence_event_ids"][0] == pickup["id"]
        assert match["clip"]["url"] == "/api/v1/uploads/" + asset["upload_id"]
        assert not (await post("/api/v1/warehouse/movements", json={**query, "question": "SKU48"}))["matches"]
        probe = await api.get(match["clip"]["url"], headers={"Range": "bytes=0-31"})
        with video.open("rb") as clip:
            assert probe.status_code == 206 and probe.content == clip.read(32)
        report = {"source_id": source["id"], "session_id": session, "predictions": predicted,
                  "track_id": pickup["track_id"], "scan_csv": scan.getvalue(), "match": match}
        output.write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8125")
    parser.add_argument("--video", type=Path, default=Path(".models/warehouse/aisle-close.mp4"))
    parser.add_argument("--output", type=Path, default=Path(".models/warehouse/workflow.json"))
    args = parser.parse_args()
    asyncio.run(run(args.api, args.video, args.output))


if __name__ == "__main__":
    main()
