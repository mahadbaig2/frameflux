"""CLI for E.4 / OP.5 resumable archive backfill, readiness check, atomic activation, and rollback."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core import settings
from backend.app.database.models import IndexCutoverAudit, IndexVersion
from backend.app.memory.cutover import (
    activate_index_version,
    check_candidate_readiness,
    plan_or_run_backfill,
    rollback_index_version,
)


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def _parse_dt(val: str | None) -> datetime | None:
    return datetime.fromisoformat(val) if val else None


async def _cmd_backfill(args: argparse.Namespace) -> dict:
    engine = create_async_engine(args.database_url)
    sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with sm() as db:
            return await plan_or_run_backfill(
                db,
                index_version=args.index_version,
                source_ids=args.source_id or None,
                start_utc=_parse_dt(args.start_utc),
                end_utc=_parse_dt(args.end_utc),
                recordings_dir=Path(args.recordings_dir) if args.recordings_dir else None,
                dry_run=args.dry_run,
                max_attempts=args.max_attempts,
            )
    finally:
        await engine.dispose()


async def _cmd_check(args: argparse.Namespace) -> dict:
    engine = create_async_engine(args.database_url)
    sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with sm() as db:
            return await check_candidate_readiness(
                db,
                index_version=args.index_version,
                source_ids=args.source_id or None,
                start_utc=_parse_dt(args.start_utc),
                end_utc=_parse_dt(args.end_utc),
            )
    finally:
        await engine.dispose()


async def _cmd_activate(args: argparse.Namespace) -> dict:
    engine = create_async_engine(args.database_url)
    sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with sm() as db:
            ver = await activate_index_version(
                db,
                target_version=args.index_version,
                expected_active_version=args.expected_active,
                source_ids=args.source_id or None,
                start_utc=_parse_dt(args.start_utc),
                end_utc=_parse_dt(args.end_utc),
                reason=args.reason,
            )
            return {
                "action": "activate",
                "active_version": ver.index_version,
                "previous_version": ver.previous_version,
                "model_key": ver.model_key,
                "checkpoint_digest": ver.checkpoint_digest,
            }
    finally:
        await engine.dispose()


async def _cmd_rollback(args: argparse.Namespace) -> dict:
    engine = create_async_engine(args.database_url)
    sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with sm() as db:
            ver = await rollback_index_version(
                db,
                expected_active_version=args.expected_active,
                reason=args.reason,
            )
            return {
                "action": "rollback",
                "active_version": ver.index_version,
                "model_key": ver.model_key,
                "checkpoint_digest": ver.checkpoint_digest,
            }
    finally:
        await engine.dispose()


async def _cmd_status(args: argparse.Namespace) -> dict:
    engine = create_async_engine(args.database_url)
    sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with sm() as db:
            versions = (await db.execute(select(IndexVersion).order_by(IndexVersion.created_at.asc()))).scalars().all()
            audits = (
                await db.execute(select(IndexCutoverAudit).order_by(IndexCutoverAudit.created_at.desc()).limit(10))
            ).scalars().all()
            return {
                "versions": [
                    {
                        "index_version": v.index_version,
                        "status": v.status,
                        "model_key": v.model_key,
                        "dimension": v.dimension,
                        "previous_version": v.previous_version,
                    }
                    for v in versions
                ],
                "recent_cutovers": [
                    {
                        "action": a.action,
                        "from_version": a.from_version,
                        "to_version": a.to_version,
                        "reason": a.reason,
                        "created_at": a.created_at.isoformat(),
                    }
                    for a in audits
                ],
            }
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="FrameFlux E.4 archive backfill & index cutover CLI")
    parser.add_argument("--database-url", default=settings.database_url)
    sub = parser.add_subparsers(dest="command", required=True)

    p_bf = sub.add_parser("backfill", help="Plan (dry-run) or enqueue idempotent backfill jobs")
    p_bf.add_argument("--index-version", required=True)
    p_bf.add_argument("--source-id", action="append", default=[])
    p_bf.add_argument("--start-utc", default=None)
    p_bf.add_argument("--end-utc", default=None)
    p_bf.add_argument("--recordings-dir", default=None)
    p_bf.add_argument("--dry-run", action="store_true")
    p_bf.add_argument("--max-attempts", type=int, default=3)

    p_chk = sub.add_parser("check", help="Check candidate index readiness in scope")
    p_chk.add_argument("--index-version", required=True)
    p_chk.add_argument("--source-id", action="append", default=[])
    p_chk.add_argument("--start-utc", default=None)
    p_chk.add_argument("--end-utc", default=None)

    p_act = sub.add_parser("activate", help="Atomically activate a ready candidate index version")
    p_act.add_argument("--index-version", required=True)
    p_act.add_argument("--expected-active", default=None)
    p_act.add_argument("--source-id", action="append", default=[])
    p_act.add_argument("--start-utc", default=None)
    p_act.add_argument("--end-utc", default=None)
    p_act.add_argument("--reason", default="e4_cutover")

    p_rb = sub.add_parser("rollback", help="Atomically roll back active index version to previous_version")
    p_rb.add_argument("--expected-active", default=None)
    p_rb.add_argument("--reason", default="e4_rollback")

    sub.add_parser("status", help="Inspect registered index versions and cutover audit log")

    args = parser.parse_args()
    handlers = {
        "backfill": _cmd_backfill,
        "check": _cmd_check,
        "activate": _cmd_activate,
        "rollback": _cmd_rollback,
        "status": _cmd_status,
    }
    result = _run_async(handlers[args.command](args))
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
