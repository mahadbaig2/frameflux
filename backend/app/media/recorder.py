"""Independent FFmpeg RTSP archive segment recorder and lifecycle manager."""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import AsyncSessionLocal
from backend.app.media.archive import (
    ArchiveError,
    publish_segment_atomically,
    quarantine_staging_file,
    record_coverage_gap,
)
from backend.app.media.contracts import ClockQuality, SourceAdmissionError
from backend.app.streams.rtsp import (
    RtspAdmissionPolicy,
    RtspSourceConfig,
    SourceConflictError,
    apply_credentials,
    compute_backoff_delay,
    resolve_secret_ref,
    sanitize_error,
    validate_rtsp_target,
)
from vision.contracts import SourceLifecycleState

logger = logging.getLogger("frameflux.recorder")

_STATIC_DOCKER_SH = 'apk add --no-cache -q ffmpeg >/dev/null && exec "$@"'
_SEGMENT_FILE_RE = re.compile(r"^(\d{6})\.mp4$")


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _rewrite_loopback_for_docker(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname not in ("127.0.0.1", "localhost"):
        return url
    auth = ""
    if parsed.username is not None or parsed.password is not None:
        user = parsed.username or ""
        auth = f"{user}:{parsed.password}@" if parsed.password is not None else f"{user}@"
    port = f":{parsed.port}" if parsed.port else ""
    return urlunparse(parsed._replace(netloc=f"{auth}host.docker.internal{port}"))


def build_recorder_ffmpeg_args(
    rtsp_url: str,
    output_pattern: str,
    *,
    segment_seconds: int = 60,
    read_timeout_us: int = 5_000_000,
) -> list[str]:
    """Build discrete FFmpeg arguments for TCP RTSP H.264 stream-copy segmentation."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-rtsp_transport",
        "tcp",
        "-timeout",
        str(read_timeout_us),
        "-i",
        rtsp_url,
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "copy",
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-segment_format",
        "mp4",
        "-reset_timestamps",
        "1",
        output_pattern,
    ]


def build_recorder_docker_command(
    staging_dir: Path,
    rtsp_url: str,
    *,
    segment_seconds: int = 60,
    read_timeout_us: int = 5_000_000,
    container_name: str | None = None,
) -> list[str]:
    """Build Docker fallback command with staging-only mount and positional args."""
    container_url = _rewrite_loopback_for_docker(rtsp_url)
    ff_args = build_recorder_ffmpeg_args(
        container_url,
        "/staging/%06d.mp4",
        segment_seconds=segment_seconds,
        read_timeout_us=read_timeout_us,
    )
    cmd = ["docker", "run", "--rm"]
    if container_name:
        cmd.extend(["--name", container_name])
    cmd.extend(
        [
            "--add-host=host.docker.internal:host-gateway",
            "-v",
            f"{staging_dir.resolve()}:/staging:rw",
            "alpine:3.20",
            "sh",
            "-c",
            _STATIC_DOCKER_SH,
            "_",
            *ff_args,
        ]
    )
    return cmd


@dataclass
class ArchiveRecorderRunner:
    """Independent FFmpeg archive segment recorder for one RTSP source."""

    source_id: UUID
    config: RtspSourceConfig
    policy: RtspAdmissionPolicy = field(default_factory=RtspAdmissionPolicy)
    segment_seconds: int = field(default_factory=lambda: settings.recording_segment_seconds)
    recordings_dir: Path = field(default_factory=lambda: settings.recordings_dir)
    staging_dir: Path = field(default_factory=lambda: settings.recordings_staging_dir)
    quarantine_dir: Path = field(default_factory=lambda: settings.recordings_quarantine_dir)
    min_free_bytes: int = field(default_factory=lambda: settings.recording_min_free_bytes)
    use_docker: bool | None = None
    db_factory: Callable[[], AsyncSession] = AsyncSessionLocal
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep
    utc_now: Callable[[], datetime] = lambda: datetime.now(UTC)

    state: SourceLifecycleState = SourceLifecycleState.IDLE
    epoch_id: UUID | None = None
    finalized_segments: int = 0
    failed_segments: int = 0
    reconnect_count: int = 0
    consecutive_failures: int = 0
    last_segment_at: datetime | None = None
    last_error: str | None = None
    _task: asyncio.Task[None] | None = None
    _proc: subprocess.Popen[bytes] | None = None
    _container_name: str | None = None
    _stopped: bool = False
    _secrets: tuple[str | None, str | None] = (None, None)

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            raise SourceConflictError(f"Recorder for source {self.source_id} is already active")
        self._stopped = False
        self._task = asyncio.create_task(self._run_loop(), name=f"recorder-{self.source_id}")

    async def stop(self, timeout_s: float = 5.0) -> None:
        self._stopped = True
        await self._terminate_process(timeout_s=timeout_s)
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self.state = SourceLifecycleState.STOPPED

    async def _terminate_process(self, timeout_s: float = 5.0) -> None:
        proc = self._proc
        cname = self._container_name
        if proc is None:
            return
        if proc.poll() is None:
            if cname:
                await asyncio.to_thread(
                    subprocess.run,
                    ["docker", "stop", "-t", "2", cname],
                    check=False,
                    capture_output=True,
                )
            else:
                try:
                    if proc.stdin:
                        proc.stdin.write(b"q\n")
                        proc.stdin.flush()
                except Exception:
                    pass
                proc.terminate()
            try:
                await asyncio.to_thread(proc.wait, timeout_s)
            except subprocess.TimeoutExpired:
                if cname:
                    await asyncio.to_thread(
                        subprocess.run,
                        ["docker", "rm", "-f", cname],
                        check=False,
                        capture_output=True,
                    )
                proc.kill()
                await asyncio.to_thread(proc.wait, 2.0)

    def _list_staged_segments(self, epoch_staging: Path) -> list[tuple[int, Path]]:
        items: list[tuple[int, Path]] = []
        if not epoch_staging.exists():
            return items
        for p in epoch_staging.iterdir():
            if not p.is_file():
                continue
            m = _SEGMENT_FILE_RE.match(p.name)
            if m:
                items.append((int(m.group(1)), p))
        items.sort(key=lambda x: x[0])
        return items

    async def _finalize_file(
        self,
        *,
        epoch_id: str,
        seg_idx: int,
        seg_path: Path,
        capture_start: datetime,
    ) -> datetime | None:
        clock_quality = (
            ClockQuality.SYNTHETIC_REPLAY
            if self.config.synthetic_replay
            else ClockQuality.RECEIVER_ESTIMATE
        )
        async with self.db_factory() as db:
            try:
                rec = await publish_segment_atomically(
                    db,
                    staging_path=seg_path,
                    recordings_dir=self.recordings_dir,
                    source_id=str(self.source_id),
                    epoch_id=epoch_id,
                    segment_index=seg_idx,
                    capture_start=capture_start,
                    clock_quality=clock_quality,
                    min_free_bytes=self.min_free_bytes,
                )
                self.finalized_segments += 1
                self.last_segment_at = _ensure_utc(rec.capture_end) if rec.capture_end else capture_start
                return self.last_segment_at
            except ArchiveError as exc:
                self.failed_segments += 1
                self.last_error = sanitize_error(str(exc), *self._secrets)
                quarantine_staging_file(seg_path, self.quarantine_dir)
                await record_coverage_gap(
                    db,
                    source_id=str(self.source_id),
                    epoch_id=epoch_id,
                    start_at=capture_start,
                    end_at=self.utc_now(),
                    reason=f"segment_probe_failed:{type(exc).__name__}",
                    canonical_key=f"gap:{self.source_id}:{epoch_id}:{seg_idx}",
                )
                return None

    async def _run_loop(self) -> None:
        try:
            while not self._stopped:
                self.state = (
                    SourceLifecycleState.RECONNECTING
                    if self.reconnect_count > 0
                    else SourceLifecycleState.CONNECTING
                )
                try:
                    validate_rtsp_target(self.config.url, self.policy)
                    username, password = resolve_secret_ref(self.config.secret_ref)
                except SourceAdmissionError as exc:
                    self.last_error = sanitize_error(str(exc))
                    self.state = SourceLifecycleState.OFFLINE
                    return

                parsed = urlparse(self.config.url)
                if username is None and password is None and (parsed.username or parsed.password):
                    self._secrets = (parsed.username, parsed.password)
                    auth_url = self.config.url
                else:
                    self._secrets = (username, password)
                    auth_url = apply_credentials(self.config.url, username, password)

                epoch_uuid = uuid4()
                self.epoch_id = epoch_uuid
                epoch_str = str(epoch_uuid)
                epoch_staging = self.staging_dir / str(self.source_id) / epoch_str
                epoch_staging.mkdir(parents=True, exist_ok=True)

                use_docker = (
                    self.use_docker
                    if self.use_docker is not None
                    else (shutil.which("ffmpeg") is None)
                )
                read_timeout_us = int(self.config.read_timeout_s * 1_000_000)
                if use_docker:
                    self._container_name = f"ff-rec-{epoch_str[:8]}"
                    cmd = build_recorder_docker_command(
                        epoch_staging,
                        auth_url,
                        segment_seconds=self.segment_seconds,
                        read_timeout_us=read_timeout_us,
                        container_name=self._container_name,
                    )
                else:
                    self._container_name = None
                    cmd = build_recorder_ffmpeg_args(
                        auth_url,
                        str(epoch_staging / "%06d.mp4"),
                        segment_seconds=self.segment_seconds,
                        read_timeout_us=read_timeout_us,
                    )

                epoch_start_utc = self.utc_now()
                next_capture_start = epoch_start_utc
                published_indices: set[int] = set()
                stderr_lines: list[str] = []

                try:
                    self._proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                    )
                except OSError as exc:
                    self.last_error = sanitize_error(str(exc), *self._secrets)
                    self.consecutive_failures += 1
                    self.reconnect_count += 1
                    self.state = SourceLifecycleState.RECONNECTING
                    await self.sleep_fn(compute_backoff_delay(self.consecutive_failures - 1))
                    continue

                async def _drain_stderr(lines_buf: list[str] = stderr_lines) -> None:
                    assert self._proc is not None and self._proc.stderr is not None
                    while True:
                        raw = await asyncio.to_thread(self._proc.stderr.readline)
                        if not raw:
                            break
                        line = sanitize_error(raw.decode("utf-8", errors="replace").strip(), *self._secrets)
                        if line:
                            lines_buf.append(line)
                            if len(lines_buf) > 20:
                                lines_buf.pop(0)
                            logger.warning("Recorder[%s]: %s", self.source_id, line)

                drain_task = asyncio.create_task(_drain_stderr())
                first_segment_seen = False
                epoch_mono = time.monotonic()

                try:
                    while not self._stopped:
                        staged = self._list_staged_segments(epoch_staging)
                        if staged and not first_segment_seen:
                            first_segment_seen = True
                            self.state = SourceLifecycleState.RUNNING
                            self.last_error = None
                            self.consecutive_failures = 0

                        # Any segment index strictly less than the highest staged index is closed by FFmpeg.
                        if len(staged) > 1:
                            for idx, path in staged[:-1]:
                                if idx in published_indices:
                                    continue
                                published_indices.add(idx)
                                end_ts = await self._finalize_file(
                                    epoch_id=epoch_str,
                                    seg_idx=idx,
                                    seg_path=path,
                                    capture_start=next_capture_start,
                                )
                                if end_ts is not None:
                                    next_capture_start = end_ts

                        if self._proc.poll() is not None:
                            break
                        await asyncio.sleep(0.25)

                    # Process exited or stop requested: wait stderr drain and finalize remaining closed segments
                    await drain_task
                    for idx, path in self._list_staged_segments(epoch_staging):
                        if idx in published_indices:
                            continue
                        published_indices.add(idx)
                        end_ts = await self._finalize_file(
                            epoch_id=epoch_str,
                            seg_idx=idx,
                            seg_path=path,
                            capture_start=next_capture_start,
                        )
                        if end_ts is not None:
                            next_capture_start = end_ts
                finally:
                    if not drain_task.done():
                        drain_task.cancel()
                        await asyncio.gather(drain_task, return_exceptions=True)
                    rc = self._proc.poll() if self._proc is not None else 0
                    self._proc = None
                    self._container_name = None

                if self._stopped:
                    break

                # Stream interrupted / publisher dropped -> record explicit gap and reconnect with backoff
                outage_end = self.utc_now()
                gap_reason = stderr_lines[-1] if stderr_lines else f"recorder_exited_rc_{rc}"
                self.last_error = sanitize_error(gap_reason, *self._secrets)
                if next_capture_start <= epoch_start_utc and (time.monotonic() - epoch_mono) > 0:
                    gap_start = epoch_start_utc
                else:
                    gap_start = next_capture_start

                async with self.db_factory() as db:
                    await record_coverage_gap(
                        db,
                        source_id=str(self.source_id),
                        epoch_id=epoch_str,
                        start_at=gap_start,
                        end_at=outage_end,
                        reason=self.last_error,
                        canonical_key=f"gap:outage:{self.source_id}:{epoch_str}",
                    )

                self.consecutive_failures += 1
                self.reconnect_count += 1
                self.state = (
                    SourceLifecycleState.OFFLINE
                    if self.consecutive_failures >= 3
                    else SourceLifecycleState.RECONNECTING
                )
                await self.sleep_fn(compute_backoff_delay(self.consecutive_failures - 1))
        except asyncio.CancelledError:
            await self._terminate_process(timeout_s=3.0)

    def status_dict(self) -> dict[str, Any]:
        return {
            "source_id": str(self.source_id),
            "state": self.state.value,
            "epoch_id": str(self.epoch_id) if self.epoch_id else None,
            "segment_seconds": self.segment_seconds,
            "finalized_segments": self.finalized_segments,
            "failed_segments": self.failed_segments,
            "reconnect_count": self.reconnect_count,
            "consecutive_failures": self.consecutive_failures,
            "last_segment_at": self.last_segment_at.isoformat() if self.last_segment_at else None,
            "last_error": self.last_error,
        }


class ArchiveRecorderManager:
    """Single-owner registry for independent RTSP archive recorders."""

    def __init__(self) -> None:
        self._runners: dict[str, ArchiveRecorderRunner] = {}
        self._lock = asyncio.Lock()

    def get(self, source_id: str) -> ArchiveRecorderRunner | None:
        return self._runners.get(source_id)

    def list_status(self) -> list[dict[str, Any]]:
        return [r.status_dict() for r in self._runners.values()]

    async def start_recording(
        self,
        source_id: UUID,
        config: RtspSourceConfig,
        *,
        segment_seconds: int | None = None,
        policy: RtspAdmissionPolicy | None = None,
    ) -> ArchiveRecorderRunner:
        key = str(source_id)
        async with self._lock:
            existing = self._runners.get(key)
            if existing is not None and existing._task is not None and not existing._task.done():
                raise SourceConflictError(f"Recorder for source {key} is already active")
            runner = ArchiveRecorderRunner(
                source_id=source_id,
                config=config,
                policy=policy or RtspAdmissionPolicy(),
                segment_seconds=segment_seconds or settings.recording_segment_seconds,
            )
            await runner.start()
            self._runners[key] = runner
            return runner

    async def stop_recording(self, source_id: str) -> bool:
        async with self._lock:
            runner = self._runners.pop(source_id, None)
        if runner is None:
            return False
        await runner.stop()
        return True

    async def shutdown_all(self) -> None:
        async with self._lock:
            runners = list(self._runners.values())
            self._runners.clear()
        for runner in runners:
            await runner.stop()


archive_recorder_manager = ArchiveRecorderManager()
