"""Range-capable private archive playback and frame-accurate JPEG extraction."""
from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import Response, StreamingResponse

from backend.app.core import settings
from backend.app.database.models import Recording
from backend.app.media.archive import ArchiveError, resolve_storage_path
from backend.app.media.timestamps import clock_basis_label, ensure_utc

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def parse_byte_range(range_header: str, total_size: int) -> tuple[int, int]:
    """Parse an HTTP Range header or raise HTTPException(416) on invalid/unsatisfiable bounds."""
    if total_size <= 0:
        raise HTTPException(416, "Empty media asset", headers={"Content-Range": "bytes */0"})
    match = _RANGE_RE.match(range_header.strip())
    if not match:
        raise HTTPException(416, "Invalid byte range", headers={"Content-Range": f"bytes */{total_size}"})
    start_s, end_s = match.groups()
    if not start_s and not end_s:
        raise HTTPException(416, "Empty byte range", headers={"Content-Range": f"bytes */{total_size}"})

    if not start_s:
        suffix = int(end_s)
        if suffix <= 0:
            raise HTTPException(416, "Invalid suffix range", headers={"Content-Range": f"bytes */{total_size}"})
        start = max(0, total_size - suffix)
        end = total_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else total_size - 1

    if start >= total_size or end < start:
        raise HTTPException(
            416,
            "Requested range not satisfiable",
            headers={"Content-Range": f"bytes */{total_size}"},
        )
    end = min(end, total_size - 1)
    return start, end


def validate_playable_recording(recording: Recording | None, recordings_dir: Path | None = None) -> Path:
    """Verify recording is ready, unexpired, and backed by an existing contained file."""
    if recording is None:
        raise HTTPException(404, "Recording not found")
    if recording.status != "ready":
        raise HTTPException(409, f"Recording is not playable (status={recording.status})")
    if recording.expires_at is not None and ensure_utc(recording.expires_at) <= datetime.now(UTC):
        raise HTTPException(410, "Recording has expired")

    base = recordings_dir or settings.recordings_dir
    try:
        path = resolve_storage_path(base, recording.storage_key)
    except ArchiveError as exc:
        raise HTTPException(404, "Recording storage path unavailable") from exc
    if not path.is_file():
        raise HTTPException(404, "Recording media file missing")
    return path


def _iter_file_slice(path: Path, start: int, length: int, chunk_size: int = 65536) -> Iterator[bytes]:
    with path.open("rb") as fh:
        fh.seek(start)
        remaining = length
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def build_playback_response(
    recording: Recording,
    path: Path,
    range_header: str | None,
) -> Response:
    """Build a 200 or 206 StreamingResponse with strict private cache & provenance headers."""
    total_size = path.stat().st_size
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "X-FrameFlux-Recording-Id": recording.id,
        "X-FrameFlux-Epoch-Id": recording.epoch_id,
        "X-FrameFlux-Clock-Quality": recording.clock_quality or "unknown",
        "X-FrameFlux-Clock-Basis": clock_basis_label(recording.clock_quality),
    }

    if not range_header:
        headers["Content-Length"] = str(total_size)
        return StreamingResponse(
            _iter_file_slice(path, 0, total_size),
            status_code=200,
            media_type="video/mp4",
            headers=headers,
        )

    start, end = parse_byte_range(range_header, total_size)
    length = end - start + 1
    headers["Content-Range"] = f"bytes {start}-{end}/{total_size}"
    headers["Content-Length"] = str(length)
    return StreamingResponse(
        _iter_file_slice(path, start, length),
        status_code=206,
        media_type="video/mp4",
        headers=headers,
    )
