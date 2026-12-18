"""Worker-level tests for duplicate/out-of-order frame rejection and epoch resets."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import numpy as np

from backend.app.media.contracts import ClockQuality, FramePacket
from backend.app.streams.worker import ManagedSession, SessionManager


class _StubEngine:
    def __init__(self) -> None:
        self.reset_calls: int = 0

    def call(self, op: str, *args):
        if op == "reset_session":
            self.reset_calls += 1
            return []
        return None


def _packet(source_id, epoch_id, seq: int, source_pts_us: int) -> FramePacket:
    return FramePacket(
        source_id=source_id,
        epoch_id=epoch_id,
        seq=seq,
        source_pts_us=source_pts_us,
        capture_at=datetime.now(UTC),
        clock_quality=ClockQuality.RECEIVER_ESTIMATE,
        frame_rgb=np.zeros((16, 16, 3), dtype=np.uint8),
        width=16,
        height=16,
        rotation=0,
        received_monotonic=float(seq),
    )


def test_submit_packet_rejects_duplicate_and_out_of_order_and_resets_on_epoch() -> None:
    async def _run() -> None:
        worker = SessionManager()
        stream_id = uuid4()
        session_id = uuid4()
        epoch1 = uuid4()
        epoch2 = uuid4()
        stub = _StubEngine()
        managed = ManagedSession(
            stream_id=stream_id,
            session_id=session_id,
            source_name="cam-1",
            model_id="mobilenet-ssd",
            display_threshold=0.5,
            target_fps=5.0,
            save_evidence=False,
            engine=stub,  # type: ignore[arg-type]
            model_version="test",
        )
        worker._sessions[str(session_id)] = managed

        # First packet in epoch1 accepted
        r1 = await worker.submit_packet(str(session_id), _packet(stream_id, epoch1, 1, 200_000))
        assert r1["accepted"] is True
        assert stub.reset_calls == 0

        # Duplicate timestamp rejected
        r_dup = await worker.submit_packet(str(session_id), _packet(stream_id, epoch1, 2, 200_000))
        assert r_dup == {"accepted": False, "reason": "out_of_order_or_duplicate"}
        assert managed.skipped_frames == 1

        # Out-of-order (older) timestamp rejected
        r_ooo = await worker.submit_packet(str(session_id), _packet(stream_id, epoch1, 3, 100_000))
        assert r_ooo == {"accepted": False, "reason": "out_of_order_or_duplicate"}
        assert managed.skipped_frames == 2

        # New epoch resets tracker/session and allows source_pts_us=0 again
        r_epoch2 = await worker.submit_packet(str(session_id), _packet(stream_id, epoch2, 1, 0))
        assert r_epoch2["accepted"] is True
        assert r_epoch2["epoch_id"] == str(epoch2)
        assert stub.reset_calls == 1
        assert managed.last_source_us == 0

    asyncio.run(_run())
