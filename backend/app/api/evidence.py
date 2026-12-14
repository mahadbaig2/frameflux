"""Visual evidence storage, hybrid semantic search, and grounded video assistant endpoints."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import EventEvidence, TemporalEvent, get_db

router = APIRouter(tags=["evidence-and-search"])


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=300)
    object_class: str | None = None
    event_type: str | None = None
    source_name: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


class AssistantRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    source_name: str | None = None


@router.get("/evidence")
async def list_evidence(
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(EventEvidence, TemporalEvent)
        .join(TemporalEvent, EventEvidence.event_id == TemporalEvent.id)
        .where(EventEvidence.status == "ready")
        .order_by(desc(EventEvidence.created_at))
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": ev.id,
            "event_id": ev.event_id,
            "kind": ev.kind,
            "mime_type": ev.mime_type,
            "size_bytes": ev.size_bytes,
            "width": ev.width,
            "height": ev.height,
            "caption": ev.caption,
            "sha256": ev.sha256,
            "created_at": ev.created_at.isoformat() if ev.created_at else None,
            "expires_at": ev.expires_at.isoformat() if ev.expires_at else None,
            "source_name": te.source_name,
            "object_class": te.object_class,
            "event_type": te.event_type,
            "confidence_max": te.confidence_max,
            "offset_s": round(te.confirmation_us / 1_000_000, 2),
            "file_url": f"{settings.api_prefix}/evidence/{ev.id}/file",
        }
        for ev, te in rows
    ]


@router.get("/evidence/{evidence_id}/file")
async def get_evidence_file(evidence_id: str, db: AsyncSession = Depends(get_db)) -> FileResponse:
    row = await db.get(EventEvidence, evidence_id)
    if row is None or row.status != "ready":
        raise HTTPException(404, "Evidence not found or unavailable")
    if row.expires_at and row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise HTTPException(410, "Evidence expired")
    base = settings.evidence_dir.resolve()
    target = (base / row.storage_key).resolve()
    if not str(target).startswith(str(base)) or not target.exists():
        raise HTTPException(404, "Evidence file missing")
    return FileResponse(path=str(target), media_type=row.mime_type)


@router.delete("/evidence/{evidence_id}", status_code=204)
async def delete_evidence(evidence_id: str, db: AsyncSession = Depends(get_db)) -> None:
    row = await db.get(EventEvidence, evidence_id)
    if row is None:
        raise HTTPException(404, "Evidence not found")
    base = settings.evidence_dir.resolve()
    target = (base / row.storage_key).resolve()
    if str(target).startswith(str(base)) and target.exists():
        target.unlink(missing_ok=True)
    await db.delete(row)
    await db.commit()


@router.post("/search")
async def hybrid_search(
    payload: SearchRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Structured SQL + text search over persisted events and retained evidence."""
    stmt = select(TemporalEvent).order_by(desc(TemporalEvent.committed_at))
    if payload.object_class:
        stmt = stmt.where(TemporalEvent.object_class.ilike(f"%{payload.object_class}%"))
    if payload.event_type:
        stmt = stmt.where(TemporalEvent.event_type == payload.event_type)
    if payload.source_name:
        stmt = stmt.where(TemporalEvent.source_name.ilike(f"%{payload.source_name}%"))

    terms = [t.strip() for t in payload.query.split() if len(t.strip()) >= 2]
    if terms:
        clauses = []
        for term in terms:
            p = f"%{term}%"
            clauses.append(
                or_(
                    TemporalEvent.object_class.ilike(p),
                    TemporalEvent.event_type.ilike(p),
                    TemporalEvent.source_name.ilike(p),
                    TemporalEvent.geometry_name.ilike(p),
                    TemporalEvent.reason.ilike(p),
                )
            )
        stmt = stmt.where(or_(*clauses))

    events = (await db.execute(stmt.limit(payload.limit))).scalars().all()
    results = []
    for ev in events:
        ev_rows = (
            await db.execute(
                select(EventEvidence).where(
                    EventEvidence.event_id == ev.id, EventEvidence.status == "ready"
                )
            )
        ).scalars().all()
        results.append(
            {
                "event_id": ev.id,
                "session_id": ev.session_id,
                "source_name": ev.source_name,
                "event_type": ev.event_type,
                "object_class": ev.object_class,
                "track_id": ev.track_id,
                "confidence_max": ev.confidence_max,
                "offset_s": round(ev.confirmation_us / 1_000_000, 2),
                "committed_at": ev.committed_at.isoformat() if ev.committed_at else None,
                "coverage_status": ev.coverage_status,
                "evidence": [
                    {
                        "id": item.id,
                        "kind": item.kind,
                        "caption": item.caption,
                        "file_url": f"{settings.api_prefix}/evidence/{item.id}/file",
                    }
                    for item in ev_rows
                ],
            }
        )
    return {
        "query": payload.query,
        "count": len(results),
        "mode": "sql_structured_and_text",
        "results": results,
    }


@router.post("/assistant")
async def grounded_assistant(
    payload: AssistantRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Evidence-grounded retrieval assistant.

    Distinguishes direct detector observations from missing evidence and never fabricates events.
    """
    q_lower = payload.question.lower()
    tokens = [w.strip("?.,!") for w in q_lower.split() if len(w.strip("?.,!")) >= 3]

    stmt = select(TemporalEvent).order_by(desc(TemporalEvent.committed_at))
    if payload.source_name:
        stmt = stmt.where(TemporalEvent.source_name.ilike(f"%{payload.source_name}%"))

    all_recent = (await db.execute(stmt.limit(100))).scalars().all()
    if not all_recent:
        return {
            "answer": "No persisted events are available in the database yet. Start a stream or demo video to record observations before querying.",
            "citations": [],
            "uncertainty": "abstained_no_data",
            "observations_count": 0,
        }

    matched = [
        ev
        for ev in all_recent
        if any(
            tok in ev.object_class.lower()
            or tok in ev.event_type.lower()
            or tok in ev.source_name.lower()
            or (ev.geometry_name and tok in ev.geometry_name.lower())
            for tok in tokens
        )
    ]

    if not matched:
        classes = sorted({ev.object_class for ev in all_recent})
        return {
            "answer": (
                f"Insufficient supporting evidence for '{payload.question}'. "
                f"Recorded observations only cover classes: {', '.join(classes)}."
            ),
            "citations": [],
            "uncertainty": "abstained_missing_evidence",
            "observations_count": len(all_recent),
        }

    top = matched[:5]
    summary_parts = [
        f"{ev.object_class} ({ev.event_type}, {ev.confidence_max:.0%} max conf) on '{ev.source_name}' at {ev.confirmation_us / 1_000_000:.1f}s"
        for ev in top
    ]
    return {
        "answer": (
            f"Based on {len(matched)} matching detector observation(s) (most recent {len(top)} cited): "
            + "; ".join(summary_parts)
            + ". Note: these are detector predictions, not human-verified ground truth."
        ),
        "citations": [
            {
                "event_id": ev.id,
                "source_name": ev.source_name,
                "object_class": ev.object_class,
                "event_type": ev.event_type,
                "offset_s": round(ev.confirmation_us / 1_000_000, 2),
                "confidence_max": ev.confidence_max,
                "committed_at": ev.committed_at.isoformat() if ev.committed_at else None,
            }
            for ev in top
        ],
        "uncertainty": "grounded_detector_predictions",
        "observations_count": len(matched),
    }
