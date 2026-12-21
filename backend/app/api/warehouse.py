"""Lookup warehouse movements from operator-confirmed scans and zone observations."""
from __future__ import annotations

import csv
import io
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import (
    Principal,
    require_any_authenticated,
    require_operator_or_admin,
    require_source_access,
)
from backend.app.database import TemporalEvent, VideoSource, get_db
from backend.app.database.models import SessionMedia, WarehouseScan

from .events import playback_info

router = APIRouter(prefix="/warehouse", tags=["warehouse"])
Token = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")]
ENTRY = "object_entered_zone"
EXIT = "object_exited_zone"
STOP = {"coverage_interrupted", "object_visibility_lost", "stream_recovered"}
MAX_ROWS = 500
MAX_SEARCH_SCANS = 100


class ScanInput(BaseModel):
    scan_id: Token
    sku: Token
    unit_id: Token
    entry_event_id: UUID


class MovementQuery(BaseModel):
    source_id: UUID
    from_zone_id: str = Field(min_length=1, max_length=64)
    to_zone_id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=240)


def sku_from_question(question: str) -> str | None:
    direct = re.fullmatch(r"[A-Z0-9][A-Z0-9_.-]{0,79}", question.strip(), re.I)
    if direct:
        return direct.group().upper()
    match = re.fullmatch(
        r"(?:when did|when was|show me when)\s+(?:the\s+)?"
        r"(?:SKU\s+)?([A-Z0-9][A-Z0-9_.-]{0,79})(?:\s+items?)?"
        r"\s+(?:move|moved)\s*[?.]?",
        question.strip(),
        re.I,
    )
    return match.group(1).upper() if match else None


@router.post("/scans")
async def import_scans(
    file: UploadFile = File(...),
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """Import operator-confirmed scan-to-track associations as one transaction."""
    data = await file.read(128 * 1024 + 1)
    if len(data) > 128 * 1024:
        raise HTTPException(413, "Scan log exceeds 128 KiB")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")), strict=True)
        columns = set(ScanInput.model_fields)
        if set(reader.fieldnames or ()) != columns or len(reader.fieldnames or ()) != len(columns):
            raise ValueError("Expected scan_id,sku,unit_id,entry_event_id")
        rows = []
        for raw in reader:
            if len(rows) >= MAX_ROWS:
                raise ValueError("Use at most 500 scans per import")
            if None in raw:
                raise ValueError(f"Unexpected field on CSV line {reader.line_num}")
            try:
                rows.append(ScanInput.model_validate(raw))
            except ValidationError as exc:
                raise ValueError(f"Invalid scan fields on CSV line {reader.line_num}") from exc
        if not rows:
            raise ValueError("The scan log is empty")
    except (UnicodeDecodeError, ValueError, csv.Error) as exc:
        raise HTTPException(422, str(exc)) from exc

    saved = repeated = 0
    try:
        for row in rows:
            existing = await db.get(WarehouseScan, row.scan_id)
            event_id = str(row.entry_event_id)
            sku = row.sku.upper()
            if existing:
                if (existing.entry_event_id, existing.sku, existing.unit_id) != (event_id, sku, row.unit_id):
                    raise HTTPException(409, f"Scan {row.scan_id} already has a different association")
                repeated += 1
                continue
            entry = await db.get(TemporalEvent, event_id)
            if not entry or entry.event_type != ENTRY or not entry.track_id or not usable(entry):
                raise HTTPException(422, f"Scan {row.scan_id} requires a covered zone entry with a track ID")
            await require_source_access(
                db,
                principal,
                entry.stream_id,
                allowed_roles=("admin", "operator"),
                action="warehouse.scan_import",
            )
            db.add(WarehouseScan(scan_id=row.scan_id, sku=sku, unit_id=row.unit_id, entry_event_id=event_id))
            await db.flush()
            saved += 1
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "A zone entry already has a scan") from exc
    return {"imported": saved, "repeated": repeated}


def usable(event: TemporalEvent) -> bool:
    return not event.gap_flag and event.coverage_status == "covered"


async def find_movement(db: AsyncSession, anchor: TemporalEvent, query: MovementQuery):
    events = (await db.execute(
        select(TemporalEvent, WarehouseScan.scan_id)
        .outerjoin(WarehouseScan, WarehouseScan.entry_event_id == TemporalEvent.id)
        .where(
            TemporalEvent.session_id == anchor.session_id,
            TemporalEvent.confirmation_us > anchor.confirmation_us,
            or_(
                TemporalEvent.track_id == anchor.track_id,
                TemporalEvent.track_id.is_(None)
                & (TemporalEvent.event_type.in_(STOP) | TemporalEvent.gap_flag.is_(True)),
            ),
        )
        .order_by(TemporalEvent.confirmation_us, TemporalEvent.id)
        .limit(1000)
    )).all()
    departure = None
    for event, competing_scan in events:
        if competing_scan or not usable(event) or event.event_type in STOP:
            break
        if event.object_class != anchor.object_class:
            break
        if event.geometry_id == query.from_zone_id:
            if event.event_type == ENTRY:
                break
            if event.event_type == EXIT:
                departure = event
        if event.geometry_id == query.to_zone_id and event.event_type == ENTRY:
            if departure and event.confirmation_us > departure.confirmation_us:
                return departure, event
            break
    return None


@router.post("/movements")
async def search_movements(
    query: MovementQuery,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
):
    await require_source_access(db, principal, str(query.source_id), action="warehouse.movement_search")
    source = await db.get(VideoSource, str(query.source_id))
    if source is None:
        raise HTTPException(404, "Camera source not found")
    if query.from_zone_id == query.to_zone_id:
        raise HTTPException(422, "Choose two different zones")
    sku = sku_from_question(query.question)
    if not sku:
        return {"sku": None, "matches": [], "truncated": False, "status": "unsupported"}
    scanned = (await db.execute(
        select(WarehouseScan, TemporalEvent)
        .join(TemporalEvent, TemporalEvent.id == WarehouseScan.entry_event_id)
        .where(WarehouseScan.sku == sku, TemporalEvent.stream_id == str(query.source_id),
               TemporalEvent.geometry_id == query.from_zone_id)
        .order_by(TemporalEvent.committed_at.desc(), TemporalEvent.id)
        .limit(MAX_SEARCH_SCANS + 1)
    )).all()
    matches = []
    for scan, anchor in scanned[:MAX_SEARCH_SCANS]:
        movement = await find_movement(db, anchor, query)
        if movement is None:
            continue
        departure, arrival = movement
        playback = playback_info(await db.get(SessionMedia, anchor.session_id))
        matches.append({
            "scan_id": scan.scan_id,
            "unit_id": scan.unit_id,
            "session_id": anchor.session_id,
            "camera": source.name,
            "from_zone": departure.geometry_name or query.from_zone_id,
            "to_zone": arrival.geometry_name or query.to_zone_id,
            "departed_s": departure.confirmation_us / 1_000_000,
            "arrived_s": arrival.confirmation_us / 1_000_000,
            "recorded_at": arrival.committed_at.isoformat() if arrival.committed_at.tzinfo
                else arrival.committed_at.isoformat() + "Z",
            "evidence_event_ids": [anchor.id, departure.id, arrival.id],
            "clip": {
                **playback, "start_s": max(0, departure.confirmation_us / 1_000_000 - 2),
                "end_s": arrival.confirmation_us / 1_000_000 + 3,
            },
        })
    return {"sku": sku, "matches": matches, "truncated": len(scanned) > MAX_SEARCH_SCANS,
            "status": "matched" if matches else "insufficient_evidence"}
