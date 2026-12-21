"""Model catalog, pipeline presets, and automation rules endpoints."""
from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import Principal, require_admin, require_any_authenticated
from backend.app.automation import deliver_webhook, validate_webhook_destination
from backend.app.database import AutomationRule, PipelinePreset, get_db
from vision.detection.warehouse import MODEL_PATH

router = APIRouter(tags=["pipelines-and-rules"])


class PipelineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    config: dict[str, Any] = Field(default_factory=dict)


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    event_type: str = Field(min_length=1, max_length=64)
    object_class: str | None = Field(default=None, max_length=120)
    action_type: Literal["internal_notification", "webhook", "save_evidence"] = "internal_notification"
    destination: str | None = Field(default=None, max_length=500)
    cooldown_sec: int = Field(default=10, ge=0, le=86400)


class RuleToggle(BaseModel):
    enabled: bool


@router.get("/models")
async def list_models(_principal: Principal = Depends(require_any_authenticated)) -> list[dict[str, Any]]:
    mobilenet_ready = (
        Path(".models/deploy.prototxt").exists()
        and Path(".models/mobilenet_iter_73000.caffemodel").exists()
    )
    rfdetr_ready = False
    rfdetr_reason = ""
    try:
        import rfdetr  # noqa: F401
        import torch  # noqa: F401
        rfdetr_ready = True
    except (ImportError, OSError) as exc:
        rfdetr_reason = str(exc)

    warehouse_ready = MODEL_PATH.is_file() and find_spec("onnxruntime") is not None
    return [
        {
            "id": "warehouse-loco",
            "name": "Warehouse LOCO (CPU)",
            "device": "cpu",
            "license": "AGPL-3.0",
            "available": warehouse_ready,
            "reason": "Ready" if warehouse_ready else "Install the warehouse runtime and provision the optional model",
        },
        {
            "id": "mobilenet-ssd",
            "name": "MobileNet SSD (VOC 20)",
            "device": "cpu",
            "license": "MIT",
            "available": mobilenet_ready,
            "reason": "Ready" if mobilenet_ready else "Run fetch_assets.py",
        },
        {
            "id": "rfdetr-nano",
            "name": "RF-DETR Nano (COCO 80)",
            "device": "cpu",
            "license": "Apache-2.0",
            "available": rfdetr_ready,
            "reason": "Ready" if rfdetr_ready else f"Runtime unavailable on host: {rfdetr_reason}",
        },
    ]


@router.get("/pipelines")
async def list_pipelines(
    _principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (await db.execute(select(PipelinePreset).order_by(PipelinePreset.created_at.desc()))).scalars().all()
    if not rows:
        default_preset = PipelinePreset(
            id=str(uuid4()),
            name="Balanced CPU 5 Hz",
            description="MobileNet SSD + ByteTrack at 5 Hz with 0.55 confidence threshold.",
            revision=1,
            config_json={
                "model_id": "mobilenet-ssd",
                "device": "cpu",
                "fps": 5,
                "threshold": 0.55,
                "enable_tracking": True,
                "save_evidence": False,
            },
        )
        db.add(default_preset)
        await db.commit()
        await db.refresh(default_preset)
        rows = [default_preset]
    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "revision": r.revision,
            "config": r.config_json or {},
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/pipelines", status_code=201)
async def create_pipeline(
    payload: PipelineCreate,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = PipelinePreset(
        id=str(uuid4()),
        name=payload.name,
        description=payload.description,
        revision=1,
        config_json=payload.config,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "revision": row.revision,
        "config": row.config_json,
    }


@router.delete("/pipelines/{pipeline_id}", status_code=204)
async def delete_pipeline(
    pipeline_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = await db.get(PipelinePreset, pipeline_id)
    if row is None:
        raise HTTPException(404, "Pipeline preset not found")
    await db.delete(row)
    await db.commit()


@router.get("/rules")
async def list_rules(
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (await db.execute(select(AutomationRule).order_by(AutomationRule.created_at.desc()))).scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "enabled": r.enabled,
            "event_type": r.event_type,
            "object_class": r.object_class,
            "action_type": r.action_type,
            "destination": r.destination,
            "cooldown_sec": r.cooldown_sec,
            "delivery_count": r.delivery_count,
            "last_status": r.last_status,
        }
        for r in rows
    ]


@router.post("/rules", status_code=201)
async def create_rule(
    payload: RuleCreate,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.action_type == "webhook":
        if not payload.destination:
            raise HTTPException(422, "Webhook rule requires a destination URL")
        try:
            validate_webhook_destination(payload.destination)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    row = AutomationRule(
        id=str(uuid4()),
        name=payload.name,
        enabled=True,
        event_type=payload.event_type,
        object_class=payload.object_class,
        action_type=payload.action_type,
        destination=payload.destination,
        cooldown_sec=payload.cooldown_sec,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return {"id": row.id, "name": row.name, "enabled": row.enabled, "action_type": row.action_type}


@router.patch("/rules/{rule_id}")
async def toggle_rule(
    rule_id: str,
    payload: RuleToggle,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await db.get(AutomationRule, rule_id)
    if row is None:
        raise HTTPException(404, "Rule not found")
    row.enabled = payload.enabled
    await db.commit()
    return {"id": row.id, "enabled": row.enabled}


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule(
    rule_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = await db.get(AutomationRule, rule_id)
    if row is None:
        raise HTTPException(404, "Rule not found")
    await db.delete(row)
    await db.commit()


@router.post("/rules/{rule_id}/test")
async def test_rule_delivery(
    rule_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Execute a dry-run or local webhook test delivery for an automation rule."""
    row = await db.get(AutomationRule, rule_id)
    if row is None:
        raise HTTPException(404, "Rule not found")
    if row.action_type != "webhook" or not row.destination:
        row.delivery_count += 1
        row.last_status = "test_recorded"
        await db.commit()
        return {"status": "test_recorded", "rule_id": row.id}
    result = await deliver_webhook(
        row.destination,
        {
            "rule_id": row.id,
            "name": row.name,
            "event_type": row.event_type,
            "test_mode": True,
        },
    )
    row.delivery_count += 1
    row.last_status = result["status"]
    await db.commit()
    return result
