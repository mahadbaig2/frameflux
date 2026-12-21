"""Distinct recorded and indexed coverage interval queries with union duration math."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import CoverageInterval, IndexVersion, Recording
from backend.app.media.timestamps import ensure_utc, timedelta_to_us


def union_interval_seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    """Compute total seconds covered by the union of half-open [start, end) intervals."""
    if not intervals:
        return 0.0
    ordered = sorted((ensure_utc(s), ensure_utc(e)) for s, e in intervals if e > s)
    if not ordered:
        return 0.0
    total_us = 0
    cur_s, cur_e = ordered[0]
    for nxt_s, nxt_e in ordered[1:]:
        if nxt_s <= cur_e:
            if nxt_e > cur_e:
                cur_e = nxt_e
        else:
            total_us += timedelta_to_us(cur_e - cur_s)
            cur_s, cur_e = nxt_s, nxt_e
    total_us += timedelta_to_us(cur_e - cur_s)
    return round(total_us / 1_000_000.0, 6)


def _clip_interval(
    start: datetime,
    end: datetime,
    win_start: datetime,
    win_end: datetime,
) -> tuple[datetime, datetime] | None:
    s = max(ensure_utc(start), win_start)
    e = min(ensure_utc(end), win_end)
    return (s, e) if e > s else None


async def query_source_coverage(
    db: AsyncSession,
    source_id: str,
    start: datetime,
    end: datetime,
    *,
    index_version: str | None = None,
) -> dict[str, Any]:
    """Return distinct recorded vs indexed coverage, union durations, and explicit gaps."""
    win_start = ensure_utc(start)
    win_end = ensure_utc(end)
    if win_end <= win_start:
        raise ValueError("Coverage query requires end > start (half-open [start, end))")

    effective_index_version = index_version
    if effective_index_version is None:
        effective_index_version = await db.scalar(
            select(IndexVersion.index_version).where(IndexVersion.status == "active").limit(1)
        )

    requested_seconds = round(timedelta_to_us(win_end - win_start) / 1_000_000.0, 6)
    rows = (
        await db.execute(
            select(CoverageInterval)
            .where(CoverageInterval.source_id == source_id)
            .order_by(CoverageInterval.start_at.asc())
        )
    ).scalars().all()

    # Map recording_id -> status so missing/failed/deleting recordings never count as available
    rec_ids = [r.recording_id for r in rows if r.recording_id]
    ready_rec_ids: set[str] = set()
    if rec_ids:
        rec_rows = (
            await db.execute(select(Recording.id, Recording.status).where(Recording.id.in_(rec_ids)))
        ).all()
        ready_rec_ids = {rid for rid, st in rec_rows if st == "ready"}

    recorded_available_spans: list[tuple[datetime, datetime]] = []
    indexed_available_spans: list[tuple[datetime, datetime]] = []
    recorded_intervals: list[dict[str, Any]] = []
    indexed_intervals: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    for row in rows:
        clipped = _clip_interval(row.start_at, row.end_at, win_start, win_end)
        if clipped is None:
            continue
        cs, ce = clipped
        is_rec_ready = row.recording_id is None or row.recording_id in ready_rec_ids
        eff_status = row.status if (row.status != "available" or is_rec_ready) else "gap"
        eff_reason = row.reason if eff_status == row.status else "recording_unavailable"

        item = {
            "id": row.id,
            "epoch_id": row.epoch_id,
            "kind": row.kind,
            "start_at": cs.isoformat(),
            "end_at": ce.isoformat(),
            "status": eff_status,
            "reason": eff_reason,
            "recording_id": row.recording_id if eff_status == "available" else None,
        }

        if row.kind == "indexed":
            if effective_index_version is not None and row.index_version != effective_index_version:
                continue
            indexed_intervals.append(item)
            if eff_status == "available":
                indexed_available_spans.append((cs, ce))
            else:
                gaps.append(item)
        else:
            recorded_intervals.append(item)
            if eff_status == "available":
                recorded_available_spans.append((cs, ce))
            else:
                gaps.append(item)

    recorded_seconds = union_interval_seconds(recorded_available_spans)
    indexed_seconds = union_interval_seconds(indexed_available_spans)
    partial = bool(gaps) or (recorded_seconds < requested_seconds)
    if recorded_seconds == 0.0:
        coverage_state = "unavailable"
    elif partial:
        coverage_state = "partial"
    else:
        coverage_state = "covered"

    return {
        "source_id": source_id,
        "start_at": win_start.isoformat(),
        "end_at": win_end.isoformat(),
        "requested_seconds": requested_seconds,
        "recorded_seconds": recorded_seconds,
        "indexed_seconds": indexed_seconds,
        "coverage_state": coverage_state,
        "partial": partial,
        "recorded_intervals": recorded_intervals,
        "indexed_intervals": indexed_intervals,
        "gaps": gaps,
    }
