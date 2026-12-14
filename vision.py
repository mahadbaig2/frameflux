"""Single-user, CPU-only perception service."""
import sqlite3
import time
from uuid import UUID
from dataclasses import dataclass, field

import cv2
import numpy as np
import supervision as sv
from trackers import ByteTrackTracker
from fastapi import FastAPI, Body, HTTPException, Query
from PIL import Image
from io import BytesIO

app = FastAPI()
cv2.setNumThreads(2)
net = cv2.dnn.readNetFromCaffe(".models/deploy.prototxt", ".models/mobilenet_iter_73000.caffemodel")
labels = "background aeroplane bicycle bird boat bottle bus car cat chair cow diningtable dog horse motorbike person pottedplant sheep sofa train tvmonitor".split()
db = sqlite3.connect("events.sqlite")
db.row_factory = sqlite3.Row
db.execute("""CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, created REAL, session TEXT, source TEXT, offset REAL,
 track INTEGER, label TEXT, confidence REAL, kind TEXT)""")


@dataclass
class Session:
    tracker: ByteTrackTracker = field(default_factory=lambda: ByteTrackTracker(
        track_activation_threshold=.3, high_conf_det_threshold=.3, minimum_consecutive_frames=1))
    last: float = -1
    visible: dict = field(default_factory=dict)


sessions = {}


def detect(image, tracker, threshold):
    net.setInput(cv2.dnn.blobFromImage(image, 1/127.5, (300, 300), (127.5,)*3))
    rows = net.forward()[0, 0]
    rows = rows[rows[:, 2] >= .15]
    boxes = rows[:, 3:7].clip(0, 1) * 640
    tracks = tracker.update(sv.Detections(xyxy=boxes, confidence=rows[:, 2],
                                        class_id=rows[:, 1].astype(int)))
    return [dict(id=int(i), label=labels[c], confidence=float(score), box=(box/640).clip(0, 1).tolist())
            for box, _, score, c, i, _ in tracks if i is not None and i >= 0 and score >= threshold]


def transitions(state, objects, t):
    for obj in objects:
        key = obj["id"]
        if key not in state.visible:
            yield obj, "Appeared", t
        state.visible[key] = (obj, t)
    for key, (obj, last) in list(state.visible.items()):
        if t - last >= 2:
            del state.visible[key]
            yield obj, "Lost sight", last


@app.get("/events")
async def history():
    return [dict(row) for row in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 500")]


@app.delete("/events")
async def clear():
    with db:
        db.execute("DELETE FROM events")


@app.post("/frame")
async def frame(session: UUID, source: str = Query(min_length=1, max_length=200),
                t: float = Query(ge=0, le=864000), threshold: float = Query(ge=.3, le=.95),
                data: bytes = Body(media_type="image/jpeg")):
    start = time.monotonic()
    if len(data) > 800000:
        raise HTTPException(413)
    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as im:
            if im.width > 800 or im.height > 800:
                raise ValueError
            image = cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "Invalid frame")
    sid = str(session)
    if sid not in sessions:
        if len(sessions) >= 8:
            sessions.pop(next(iter(sessions)))
        sessions[sid] = Session()
    state = sessions[sid]
    if t <= state.last:
        raise HTTPException(409, "Out of order")
    if t - state.last > 1.5 and state.last >= 0:
        state.visible.clear()
    state.last = t
    objects = detect(image, state.tracker, threshold)
    changes = list(transitions(state, objects, t))
    if changes:
        with db:
            for obj, kind, offset in changes:
                db.execute("INSERT INTO events VALUES(NULL,?,?,?,?,?,?,?,?)",
                           (time.time(), sid, source, offset, obj["id"], obj["label"], obj["confidence"], kind))
            db.execute("DELETE FROM events WHERE id <= (SELECT max(id)-500 FROM events)")
    return dict(objects=objects, changed=bool(changes), ms=round((time.monotonic()-start)*1000))
