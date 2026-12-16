"""Evidence lifecycle, quota enforcement, expiry sweeps, and crash-recovery reconciliation."""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import cv2
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import EventEvidence


async def sweep_expired_evidence(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Purge expired or deleting evidence rows and their private storage files."""
    ref_now = now or datetime.now(UTC)
    rows = (await db.execute(select(EventEvidence))).scalars().all()
    base = settings.evidence_dir.resolve()
    expired_rows = 0
    deleted_files = 0

    for row in rows:
        exp = row.expires_at
        is_expired = exp is not None and (exp if exp.tzinfo else exp.replace(tzinfo=UTC)) < ref_now
        if is_expired or row.status == "deleting":
            target = (base / row.storage_key).resolve()
            if str(target).startswith(str(base)) and target.exists():
                target.unlink(missing_ok=True)
                deleted_files += 1
            await db.delete(row)
            expired_rows += 1

    await db.commit()
    return {"expired_rows": expired_rows, "deleted_files": deleted_files}


async def reconcile_orphan_evidence(db: AsyncSession) -> dict[str, int]:
    """Reconcile storage files against DB metadata after crashes or interrupted writes."""
    base = settings.evidence_dir.resolve()
    rows = (await db.execute(select(EventEvidence))).scalars().all()
    valid_keys = {r.storage_key for r in rows if r.status in ("ready", "pending")}

    marked_failed = 0
    for row in rows:
        if row.status in ("ready", "pending"):
            target = (base / row.storage_key).resolve()
            if not str(target).startswith(str(base)) or not target.exists():
                row.status = "failed"
                marked_failed += 1

    orphan_files_removed = 0
    if base.exists():
        for path in base.rglob("*"):
            if path.is_file():
                rel = path.relative_to(base).as_posix()
                if rel not in valid_keys:
                    path.unlink(missing_ok=True)
                    orphan_files_removed += 1

    await db.commit()
    return {"marked_failed": marked_failed, "orphan_files_removed": orphan_files_removed}


def extract_bounded_clip_sync(
    source_path: Path,
    dest_path: Path,
    start_s: float,
    end_s: float,
    max_duration_s: float = 15.0,
) -> tuple[int, str, int, int]:
    """Extract a bounded MP4 clip from source_path [start_s, end_s] and return (size, sha256, w, h)."""
    cap = cv2.VideoCapture(str(source_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open source video: {source_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    clamped_end = min(end_s, start_s + max_duration_s)
    start_frame = max(0, int(start_s * fps))
    end_frame = max(start_frame + 1, int(clamped_end * fps))

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(dest_path), fourcc, fps, (w, h))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        for _ in range(end_frame - start_frame):
            ok, frame = cap.read()
            if not ok:
                break
            writer.write(frame)
    finally:
        cap.release()
        writer.release()

    raw = dest_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    return len(raw), digest, w, h


async def retain_event_clip(
    db: AsyncSession,
    event_id: str,
    source_path: Path,
    start_s: float,
    end_s: float,
    caption: str,
) -> EventEvidence | None:
    """Persist an opt-in bounded event clip under quota and lifecycle state tracking."""
    settings.evidence_dir.mkdir(parents=True, exist_ok=True)
    used = sum(p.stat().st_size for p in settings.evidence_dir.rglob("*") if p.is_file())
    if used >= settings.max_evidence_bytes:
        return None

    clip_id = str(uuid4())
    rel_key = f"clips/{clip_id}.mp4"
    dest = settings.evidence_dir / rel_key
    ev = EventEvidence(
        id=clip_id,
        event_id=event_id,
        kind="clip",
        status="pending",
        storage_key=rel_key,
        sha256="0" * 64,
        size_bytes=0,
        mime_type="video/mp4",
        caption=caption,
        expires_at=datetime.now(UTC) + timedelta(days=settings.evidence_retention_days),
    )
    db.add(ev)
    await db.flush()

    try:
        size_bytes, digest, w, h = extract_bounded_clip_sync(source_path, dest, start_s, end_s)
        ev.size_bytes = size_bytes
        ev.sha256 = digest
        ev.width = w
        ev.height = h
        ev.status = "ready"
    except Exception:
        ev.status = "failed"
        dest.unlink(missing_ok=True)
    await db.commit()
    return ev
