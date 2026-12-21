"""Visual evidence storage, hybrid semantic search, and grounded video assistant endpoints."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import Principal, require_admin, require_any_authenticated, require_source_access
from backend.app.core import settings
from backend.app.database import EventEvidence, TemporalEvent, get_db
from backend.app.memory import (
    EMBEDDING_MODEL_ID,
    cosine_similarity,
    reconcile_orphan_evidence,
    sweep_expired_evidence,
)

router = APIRouter(tags=["evidence-and-search"])


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=300)
    object_class: str | None = None
    event_type: str | None = None
    source_name: str | None = None
    query_evidence_id: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


class AssistantRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    source_name: str | None = None


@router.get("/evidence")
async def list_evidence(
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(EventEvidence, TemporalEvent)
        .join(TemporalEvent, EventEvidence.event_id == TemporalEvent.id)
        .where(EventEvidence.status == "ready")
        .order_by(desc(EventEvidence.created_at))
        .limit(limit)
    )
    if not principal.is_admin:
        permitted = sorted(principal.permitted_source_ids or ())
        if not permitted:
            return []
        stmt = stmt.where(TemporalEvent.stream_id.in_(permitted))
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
async def get_evidence_file(
    evidence_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    row = await db.get(EventEvidence, evidence_id)
    if row is None or row.status != "ready":
        raise HTTPException(404, "Evidence not found or unavailable")
    te = await db.get(TemporalEvent, row.event_id)
    if te is None:
        raise HTTPException(404, "Evidence parent event not found")
    await require_source_access(db, principal, te.stream_id, action="evidence.file")
    if row.expires_at and row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise HTTPException(410, "Evidence expired")
    base = settings.evidence_dir.resolve()
    target = (base / row.storage_key).resolve()
    if not str(target).startswith(str(base)) or not target.exists():
        raise HTTPException(404, "Evidence file missing")
    return FileResponse(path=str(target), media_type=row.mime_type)


@router.delete("/evidence/{evidence_id}", status_code=204)
async def delete_evidence(
    evidence_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = await db.get(EventEvidence, evidence_id)
    if row is None:
        raise HTTPException(404, "Evidence not found")
    base = settings.evidence_dir.resolve()
    target = (base / row.storage_key).resolve()
    if str(target).startswith(str(base)) and target.exists():
        target.unlink(missing_ok=True)
    await db.delete(row)
    await db.commit()


@router.post("/evidence/sweep")
async def sweep_evidence(
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Purge expired or deleting evidence and remove files from private storage."""
    return await sweep_expired_evidence(db)


@router.post("/evidence/reconcile")
async def reconcile_evidence(
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Reconcile private storage files against database records after crashes."""
    return await reconcile_orphan_evidence(db)


@router.post("/search")
async def hybrid_search(
    payload: SearchRequest,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Structured SQL + text search over persisted events and retained evidence."""
    if not principal.is_admin and not (principal.permitted_source_ids or ()):
        return {"query": payload.query, "count": 0, "mode": "sql_structured_and_text", "results": []}

    stmt = select(TemporalEvent).order_by(desc(TemporalEvent.committed_at))
    if not principal.is_admin:
        stmt = stmt.where(TemporalEvent.stream_id.in_(sorted(principal.permitted_source_ids or ())))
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

    events = (await db.execute(stmt.limit(max(payload.limit * 3, 60)))).scalars().all()
    now_utc = datetime.now(UTC)

    # Optional visual vector similarity ranking when query_evidence_id is provided
    query_vec: list[float] | None = None
    if payload.query_evidence_id:
        q_ev = await db.get(EventEvidence, payload.query_evidence_id)
        if q_ev is not None:
            q_te = await db.get(TemporalEvent, q_ev.event_id)
            if q_te is not None:
                await require_source_access(db, principal, q_te.stream_id, action="evidence.search_ref")
        if q_ev and q_ev.status == "ready" and q_ev.embedding_model == EMBEDDING_MODEL_ID and q_ev.embedding_json:
            query_vec = q_ev.embedding_json

    scored_rows: list[tuple[float, TemporalEvent, list[EventEvidence]]] = []
    for rank_idx, ev in enumerate(events):
        ev_rows = (
            await db.execute(
                select(EventEvidence).where(
                    EventEvidence.event_id == ev.id,
                    EventEvidence.status == "ready",
                )
            )
        ).scalars().all()
        valid_ev = [
            item
            for item in ev_rows
            if item.expires_at is None
            or (item.expires_at if item.expires_at.tzinfo else item.expires_at.replace(tzinfo=UTC)) >= now_utc
        ]

        # Reciprocal Rank Fusion (k=60) between SQL/lexical rank and visual vector similarity
        rrf_score = 1.0 / (60.0 + rank_idx + 1)
        if query_vec is not None:
            best_sim = max(
                (
                    cosine_similarity(query_vec, item.embedding_json)
                    for item in valid_ev
                    if item.embedding_model == EMBEDDING_MODEL_ID and item.embedding_json
                ),
                default=0.0,
            )
            rrf_score += max(0.0, best_sim)
        scored_rows.append((rrf_score, ev, valid_ev))

    scored_rows.sort(key=lambda t: t[0], reverse=True)
    results = []
    for score, ev, valid_ev in scored_rows[: payload.limit]:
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
                "rank_score": round(score, 4),
                "evidence": [
                    {
                        "id": item.id,
                        "kind": item.kind,
                        "caption": item.caption,
                        "file_url": f"{settings.api_prefix}/evidence/{item.id}/file",
                    }
                    for item in valid_ev
                ],
            }
        )
    return {
        "query": payload.query,
        "count": len(results),
        "mode": "hybrid_rrf_sql_and_vector" if query_vec is not None else "sql_structured_and_text",
        "results": results,
    }


@router.post("/assistant")
async def grounded_assistant(
    payload: AssistantRequest,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Evidence-grounded retrieval assistant.

    Distinguishes direct detector observations from missing evidence and never fabricates events.
    """
    q_lower = payload.question.lower()
    if any(k in q_lower for k in ("malfunction", "fault", "broken", "mechanical")):
        return {
            "answer": (
                "Cannot confirm a mechanical forklift fault or malfunction from video alone. "
                "Visual stops or stationary intervals are detector observations only; confirming a fault "
                "requires an authorized fleet fault or maintenance record joined by equipment ID and time."
            ),
            "citations": [],
            "uncertainty": "abstained_no_maintenance_record",
            "source_type": "system_policy",
            "observations_count": 0,
        }
    tokens = [w.strip("?.,!") for w in q_lower.split() if len(w.strip("?.,!")) >= 3]

    stmt = select(TemporalEvent).order_by(desc(TemporalEvent.committed_at))
    if not principal.is_admin:
        permitted = sorted(principal.permitted_source_ids or ())
        if not permitted:
            return {
                "answer": "No authorized camera sources are assigned to your account.",
                "citations": [],
                "uncertainty": "abstained_no_data",
                "observations_count": 0,
            }
        stmt = stmt.where(TemporalEvent.stream_id.in_(permitted))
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
