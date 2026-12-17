"""RTSP source admission, credential redaction, PyAV decoding, and isolated lifecycle."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import multiprocessing as mp
import os
import random
import re
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from typing import Any, Literal
from urllib.parse import urlparse, urlunparse
from uuid import UUID, uuid4

import av
import numpy as np
from pydantic import BaseModel, Field

from backend.app.media.contracts import (
    ClockQuality,
    FramePacket,
    FrameSource,
    SourceAdmissionError,
    SourceCancelledError,
    SourceEndOfStream,
    SourceInvalidFrameError,
    SourceTransientError,
    StreamProbeResult,
)
from vision.contracts import SourceLifecycleState, TimeBase

logger = logging.getLogger("frameflux.rtsp")

_URL_CREDS_RE = re.compile(r"(rtmps?|rtsps?)://([^/@:\s]+):([^/@\s]+)@", re.IGNORECASE)
_METADATA_HOSTS = frozenset({"169.254.169.254", "metadata.google.internal", "100.100.100.200"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class SourceConflictError(RuntimeError):
    """Raised when starting an RTSP source that already has an active owner."""


def redact_rtsp_url(url: str) -> str:
    """Redact userinfo credentials in an RTSP URL while preserving host, port, and path."""
    parsed = urlparse(url)
    if parsed.username or parsed.password:
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = f":{parsed.port}" if parsed.port else ""
        return urlunparse(parsed._replace(netloc=f"***:***@{host}{port}"))
    return url


def sanitize_error(message: str, *secrets: str | None) -> str:
    """Remove any RTSP credentials or secret substrings from diagnostic messages."""
    cleaned = _URL_CREDS_RE.sub(lambda m: f"{m.group(1)}://***:***@", str(message))
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "***")
    return cleaned[:500]


def resolve_secret_ref(secret_ref: str | None) -> tuple[str | None, str | None]:
    """Resolve username/password from an approved secret reference.

    Supported formats:
    - None: no credentials
    - ``env:VAR_NAME``: reads ``VAR_NAME`` from environment (``user:pass`` or JSON)
    - ``dev_mediamtx_reader``: local development loopback fixture credential reference
    """
    if not secret_ref:
        return None, None
    raw_val: str | None = None
    if secret_ref == "dev_mediamtx_reader":
        raw_val = os.getenv("FRAMEFLUX_MEDIAMTX_READ_CREDENTIALS", "ff_read:ff_local_read_dev")
    elif secret_ref.startswith("env:"):
        env_key = secret_ref[4:].strip()
        if not env_key:
            raise SourceAdmissionError("Empty env secret reference")
        raw_val = os.getenv(env_key)
        if raw_val is None:
            raise SourceAdmissionError(f"Secret reference '{secret_ref}' is not set")
    else:
        env_key = f"FRAMEFLUX_RTSP_SECRET_{re.sub(r'[^A-Za-z0-9_]', '_', secret_ref).upper()}"
        raw_val = os.getenv(env_key)
        if raw_val is None:
            raise SourceAdmissionError(f"Unknown secret reference '{secret_ref}'")

    raw_val = raw_val.strip()
    if raw_val.startswith("{"):
        data = json.loads(raw_val)
        return data.get("username"), data.get("password")
    if ":" in raw_val:
        user, password = raw_val.split(":", 1)
        return user, password
    return raw_val, None


def apply_credentials(url: str, username: str | None, password: str | None) -> str:
    """Inject resolved credentials into an RTSP URL only at connection time."""
    if username is None and password is None:
        return url
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port else ""
    auth = f"{username or ''}:{password}@" if password is not None else f"{username or ''}@"
    return urlunparse(parsed._replace(netloc=f"{auth}{host}{port}"))


@dataclass(frozen=True, slots=True)
class RtspAdmissionPolicy:
    """Network admission policy for RTSP sources."""

    allowed_ports: tuple[int, ...] = (554, 8554)
    loopback_ports: tuple[int, ...] = (8554,)
    allow_loopback_fixture: bool = True
    allowed_cidrs: tuple[str, ...] = ()
    allowed_hosts: tuple[str, ...] = ()


class RtspSourceConfig(BaseModel):
    """Typed configuration for an RTSP source."""

    url: str = Field(min_length=8, max_length=500)
    secret_ref: str | None = Field(default=None, max_length=120)
    connect_timeout_s: float = Field(default=5.0, ge=0.5, le=30.0)
    read_timeout_s: float = Field(default=5.0, ge=0.5, le=30.0)
    probe_timeout_s: float = Field(default=10.0, ge=1.0, le=30.0)
    synthetic_replay: bool = False
    rotation_override: Literal[0, 90, 180, 270] | None = None


def validate_rtsp_target(
    url: str,
    policy: RtspAdmissionPolicy | None = None,
    resolver: Callable[[str, int], list[Any]] | None = None,
) -> tuple[str, int, tuple[str, ...]]:
    """Validate RTSP scheme, port, host, and resolved destination IPs."""
    pol = policy or RtspAdmissionPolicy()
    parsed = urlparse(url)
    if parsed.scheme.lower() != "rtsp":
        raise SourceAdmissionError(f"Unsupported scheme '{parsed.scheme}'; only rtsp:// is permitted")

    host = parsed.hostname
    if not host:
        raise SourceAdmissionError("RTSP URL must include a valid host")

    port = parsed.port if parsed.port is not None else 554
    if port not in pol.allowed_ports:
        raise SourceAdmissionError(f"RTSP port {port} is not in allowed ports {pol.allowed_ports}")

    lower_host = host.lower()
    if lower_host in _METADATA_HOSTS:
        raise SourceAdmissionError(f"Metadata host '{host}' is forbidden")

    resolve_fn = resolver or (lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM))
    try:
        infos = resolve_fn(host, port)
    except OSError as exc:
        raise SourceAdmissionError(f"DNS resolution failed for RTSP host '{host}'") from exc
    if not infos:
        raise SourceAdmissionError(f"No addresses resolved for RTSP host '{host}'")

    allowed_nets = [ipaddress.ip_network(c, strict=False) for c in pol.allowed_cidrs]
    allowed_host_set = {h.lower() for h in pol.allowed_hosts}
    resolved_ips: list[str] = []

    for info in infos:
        addr_str = info[4][0].split("%", 1)[0]
        ip = ipaddress.ip_address(addr_str)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise SourceAdmissionError(f"Resolved address {addr_str} is not permitted")
        if str(ip) == "169.254.169.254":
            raise SourceAdmissionError("Cloud metadata IP is forbidden")

        if ip.is_loopback:
            if not (
                pol.allow_loopback_fixture
                and lower_host in _LOOPBACK_HOSTS
                and port in pol.loopback_ports
            ):
                raise SourceAdmissionError(f"Loopback destination {host}:{port} is not permitted")
        else:
            host_ok = lower_host in allowed_host_set
            cidr_ok = any(ip in net for net in allowed_nets)
            if not (host_ok or cidr_ok):
                raise SourceAdmissionError(
                    f"Destination {host} ({addr_str}) is outside approved camera hosts/subnets"
                )
        if addr_str not in resolved_ips:
            resolved_ips.append(addr_str)

    return host, port, tuple(resolved_ips)


def _normalize_rotation(raw_rot: Any) -> Literal[0, 90, 180, 270]:
    if raw_rot is None:
        return 0
    try:
        deg = int(raw_rot) % 360
    except (TypeError, ValueError):
        return 0
    if deg in (0, 90, 180, 270):
        return deg  # type: ignore[return-value]
    return 0


def _extract_stream_rotation(stream: Any, frame: Any) -> Literal[0, 90, 180, 270]:
    rot = getattr(frame, "rotation", None)
    if rot:
        return _normalize_rotation(rot)
    meta = getattr(stream, "metadata", None) or {}
    if "rotate" in meta:
        return _normalize_rotation(meta["rotate"])
    return 0


class RtspFrameSource(FrameSource):
    """PyAV-based RTSP FrameSource with TCP transport, PTS conversion, and epoch tracking."""

    def __init__(
        self,
        source_id: UUID,
        url: str,
        *,
        secret_ref: str | None = None,
        policy: RtspAdmissionPolicy | None = None,
        resolver: Callable[[str, int], list[Any]] | None = None,
        connect_timeout_s: float = 5.0,
        read_timeout_s: float = 5.0,
        max_width: int = 3840,
        max_height: int = 2160,
        discontinuity_gap_us: int = 10_000_000,
        synthetic_replay: bool = False,
        rotation_override: Literal[0, 90, 180, 270] | None = None,
        container_factory: Callable[..., Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        utc_now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.source_id = source_id
        self.url = url
        self.secret_ref = secret_ref
        self.policy = policy or RtspAdmissionPolicy()
        self.resolver = resolver
        self.connect_timeout_s = connect_timeout_s
        self.read_timeout_s = read_timeout_s
        self.max_width = max_width
        self.max_height = max_height
        self.discontinuity_gap_us = discontinuity_gap_us
        self.synthetic_replay = synthetic_replay
        self.rotation_override = rotation_override
        self._container_factory = container_factory or av.open
        self._clock = clock
        self._utc_now = utc_now

        self._container: Any = None
        self._video_stream: Any = None
        self._decode_iter: Any = None
        self._closed = False
        self._secrets: tuple[str | None, str | None] = (None, None)

        self.epoch_id: UUID = uuid4()
        self.seq: int = 0
        self.origin_pts_us: int | None = None
        self.last_pts_us: int | None = None
        self._epoch_start_monotonic: float = self._clock()
        self.codec_name: str | None = None
        self.stream_fps: float | None = None

    def _start_new_epoch(self, origin_pts_us: int | None = None) -> None:
        self.epoch_id = uuid4()
        self.seq = 0
        self.origin_pts_us = origin_pts_us
        self.last_pts_us = None
        self._epoch_start_monotonic = self._clock()

    def open(self) -> None:
        self._closed = False
        validate_rtsp_target(self.url, self.policy, resolver=self.resolver)
        username, password = resolve_secret_ref(self.secret_ref)
        parsed = urlparse(self.url)
        if username is None and password is None and (parsed.username or parsed.password):
            self._secrets = (parsed.username, parsed.password)
            auth_url = self.url
        else:
            self._secrets = (username, password)
            auth_url = apply_credentials(self.url, username, password)

        options = {
            "rtsp_transport": "tcp",
            "stimeout": str(int(self.connect_timeout_s * 1_000_000)),
        }
        try:
            container = self._container_factory(
                auth_url,
                options=options,
                timeout=(self.connect_timeout_s, self.read_timeout_s),
            )
            video_streams = getattr(container.streams, "video", [])
            if not video_streams:
                container.close()
                raise SourceTransientError("RTSP stream has no video track")
            stream = video_streams[0]
            self._container = container
            self._video_stream = stream
            self._decode_iter = container.decode(stream)
            codec_ctx = getattr(stream, "codec_context", None)
            self.codec_name = getattr(codec_ctx, "name", None)
            avg_rate = getattr(stream, "average_rate", None)
            self.stream_fps = float(avg_rate) if avg_rate else None
            self._start_new_epoch(origin_pts_us=None)
        except SourceAdmissionError:
            raise
        except SourceTransientError:
            raise
        except Exception as exc:
            safe_msg = sanitize_error(str(exc), *self._secrets)
            raise SourceTransientError(f"RTSP open failed: {safe_msg}") from None

    def read(self) -> FramePacket | None:
        if self._closed:
            raise SourceCancelledError("RtspFrameSource is closed")
        if self._decode_iter is None or self._video_stream is None:
            raise SourceTransientError("RtspFrameSource is not open")

        try:
            frame = next(self._decode_iter)
        except StopIteration:
            raise SourceEndOfStream("RTSP stream ended") from None
        except (TimeoutError, EOFError, OSError) as exc:
            safe_msg = sanitize_error(str(exc), *self._secrets)
            raise SourceTransientError(f"RTSP read failed: {safe_msg}") from None
        except av.error.InvalidDataError as exc:
            safe_msg = sanitize_error(str(exc), *self._secrets)
            raise SourceInvalidFrameError(f"Corrupt video frame: {safe_msg}") from None
        except av.error.FFmpegError as exc:
            safe_msg = sanitize_error(str(exc), *self._secrets)
            raise SourceTransientError(f"RTSP transport/decode failure: {safe_msg}") from None
        except Exception as exc:
            safe_msg = sanitize_error(str(exc), *self._secrets)
            raise SourceTransientError(f"RTSP unexpected error: {safe_msg}") from None

        if self._closed:
            raise SourceCancelledError("RtspFrameSource closed during read")

        received_mono = self._clock()
        capture_at = self._utc_now()

        # Derive epoch-relative PTS in integer microseconds using exact stream time_base.
        pts_missing = frame.pts is None
        time_base = getattr(frame, "time_base", None) or getattr(self._video_stream, "time_base", None)
        if not pts_missing and time_base is not None:
            raw_pts_us = round(Fraction(frame.pts) * Fraction(time_base) * 1_000_000)
            if self.origin_pts_us is None:
                self.origin_pts_us = raw_pts_us
            rel_pts_us = raw_pts_us - self.origin_pts_us
            if rel_pts_us < 0 or (
                self.last_pts_us is not None
                and (rel_pts_us < self.last_pts_us or (rel_pts_us - self.last_pts_us) > self.discontinuity_gap_us)
            ):
                self._start_new_epoch(origin_pts_us=raw_pts_us)
                rel_pts_us = 0
            self.last_pts_us = rel_pts_us
            frame_time_base = TimeBase.LIVE_RELATIVE
        else:
            pts_missing = True
            elapsed_us = max(0, round((received_mono - self._epoch_start_monotonic) * 1_000_000))
            if self.last_pts_us is not None and elapsed_us <= self.last_pts_us:
                elapsed_us = self.last_pts_us + 1
            rel_pts_us = elapsed_us
            self.last_pts_us = rel_pts_us
            frame_time_base = TimeBase.ARRIVAL

        # Convert to RGB24 once and apply rotation once.
        try:
            rgb = frame.to_ndarray(format="rgb24")
        except Exception as exc:
            raise SourceInvalidFrameError(f"RGB conversion failed: {sanitize_error(str(exc), *self._secrets)}") from None

        if (
            not isinstance(rgb, np.ndarray)
            or rgb.dtype != np.uint8
            or rgb.ndim != 3
            or rgb.shape[2] != 3
        ):
            raise SourceInvalidFrameError("Decoded frame is not HxWx3 uint8 RGB")

        h, w = rgb.shape[:2]
        if w <= 0 or h <= 0 or w > self.max_width or h > self.max_height:
            raise SourceInvalidFrameError(f"Frame dimensions {w}x{h} outside allowed bounds")

        rotation = (
            self.rotation_override
            if self.rotation_override is not None
            else _extract_stream_rotation(self._video_stream, frame)
        )
        if rotation != 0:
            from vision.processing import rotate_frame

            rgb = rotate_frame(rgb, rotation)
            h, w = rgb.shape[:2]

        self.seq += 1
        clock_quality = ClockQuality.SYNTHETIC_REPLAY if self.synthetic_replay else ClockQuality.RECEIVER_ESTIMATE
        return FramePacket(
            source_id=self.source_id,
            epoch_id=self.epoch_id,
            seq=self.seq,
            source_pts_us=rel_pts_us,
            capture_at=capture_at,
            clock_quality=clock_quality,
            frame_rgb=rgb,
            width=w,
            height=h,
            rotation=rotation,
            received_monotonic=received_mono,
            time_base=frame_time_base,
            pts_missing=pts_missing,
            origin_pts_us=self.origin_pts_us,
        )

    def close(self) -> None:
        self._closed = True
        if self._container is not None:
            try:
                self._container.close()
            except Exception:
                pass
            self._container = None
        self._video_stream = None
        self._decode_iter = None


def _decoder_worker_main(
    pipe: Any,
    stop_event: Any,
    source_id_str: str,
    url: str,
    secret_ref: str | None,
    policy: RtspAdmissionPolicy,
    connect_timeout_s: float,
    read_timeout_s: float,
    synthetic_replay: bool,
    rotation_override: Literal[0, 90, 180, 270] | None,
) -> None:
    """Isolated child process running blocking PyAV RTSP decode."""
    src = RtspFrameSource(
        source_id=UUID(source_id_str),
        url=url,
        secret_ref=secret_ref,
        policy=policy,
        connect_timeout_s=connect_timeout_s,
        read_timeout_s=read_timeout_s,
        synthetic_replay=synthetic_replay,
        rotation_override=rotation_override,
    )
    try:
        src.open()
        pipe.send(("opened", {"codec": src.codec_name, "fps": src.stream_fps}))
        while not stop_event.is_set():
            try:
                pkt = src.read()
                if pkt is not None:
                    pipe.send(("packet", pkt))
            except SourceInvalidFrameError as exc:
                pipe.send(("invalid", str(exc)))
                continue
    except SourceEndOfStream as exc:
        try:
            pipe.send(("eof", str(exc)))
        except Exception:
            pass
    except (SourceAdmissionError, SourceTransientError, SourceCancelledError) as exc:
        try:
            pipe.send(("error", (type(exc).__name__, str(exc))))
        except Exception:
            pass
    except Exception as exc:
        try:
            pipe.send(("error", (type(exc).__name__, sanitize_error(str(exc)))))
        except Exception:
            pass
    finally:
        src.close()
        try:
            pipe.close()
        except Exception:
            pass


def _probe_worker_main(
    pipe: Any,
    url: str,
    secret_ref: str | None,
    policy: RtspAdmissionPolicy,
    timeout_s: float,
    synthetic_replay: bool,
) -> None:
    t0 = time.monotonic()
    src = RtspFrameSource(
        source_id=uuid4(),
        url=url,
        secret_ref=secret_ref,
        policy=policy,
        connect_timeout_s=min(timeout_s, 5.0),
        read_timeout_s=min(timeout_s, 5.0),
        synthetic_replay=synthetic_replay,
    )
    try:
        src.open()
        pkt = src.read()
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        pipe.send(
            StreamProbeResult(
                ok=True,
                codec=src.codec_name,
                width=pkt.width if pkt else None,
                height=pkt.height if pkt else None,
                fps=round(src.stream_fps, 2) if src.stream_fps else None,
                clock_quality=pkt.clock_quality if pkt else ClockQuality.UNKNOWN,
                error=None,
                latency_ms=round(elapsed_ms, 2),
            )
        )
    except Exception as exc:
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        pipe.send(
            StreamProbeResult(
                ok=False,
                error=sanitize_error(str(exc)),
                latency_ms=round(elapsed_ms, 2),
            )
        )
    finally:
        src.close()
        try:
            pipe.close()
        except Exception:
            pass


def probe_rtsp_stream(
    url: str,
    *,
    secret_ref: str | None = None,
    policy: RtspAdmissionPolicy | None = None,
    timeout_s: float = 10.0,
    synthetic_replay: bool = False,
) -> StreamProbeResult:
    """Bounded admin connection-test probe executed in an isolated child process."""
    pol = policy or RtspAdmissionPolicy()
    validate_rtsp_target(url, pol)
    resolve_secret_ref(secret_ref)

    ctx = mp.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_probe_worker_main,
        args=(child_conn, url, secret_ref, pol, timeout_s, synthetic_replay),
        daemon=True,
    )
    t0 = time.monotonic()
    proc.start()
    child_conn.close()
    try:
        if parent_conn.poll(timeout_s):
            return parent_conn.recv()
        proc.kill()
        return StreamProbeResult(
            ok=False,
            error=f"RTSP probe timed out after {timeout_s:.1f}s",
            latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
        )
    finally:
        parent_conn.close()
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=2)


class RtspDecoderProcess:
    """Supervised isolated child process for blocking RTSP decode."""

    def __init__(
        self,
        source_id: UUID,
        url: str,
        *,
        secret_ref: str | None = None,
        policy: RtspAdmissionPolicy | None = None,
        connect_timeout_s: float = 5.0,
        read_timeout_s: float = 5.0,
        synthetic_replay: bool = False,
        rotation_override: Literal[0, 90, 180, 270] | None = None,
    ) -> None:
        self._ctx = mp.get_context("spawn")
        self._pipe, child_conn = self._ctx.Pipe(duplex=False)
        self._stop_event = self._ctx.Event()
        self._process = self._ctx.Process(
            target=_decoder_worker_main,
            args=(
                child_conn,
                self._stop_event,
                str(source_id),
                url,
                secret_ref,
                policy or RtspAdmissionPolicy(),
                connect_timeout_s,
                read_timeout_s,
                synthetic_replay,
                rotation_override,
            ),
            daemon=True,
        )
        self._process.start()
        child_conn.close()

    def is_alive(self) -> bool:
        return self._process.is_alive()

    def recv(self, poll_timeout_s: float = 0.2) -> tuple[str, Any] | None:
        if not self._pipe.poll(poll_timeout_s):
            if not self._process.is_alive():
                raise SourceTransientError("RTSP decoder child exited unexpectedly")
            return None
        try:
            return self._pipe.recv()
        except (EOFError, OSError) as exc:
            raise SourceTransientError("RTSP decoder pipe closed") from exc

    def stop(self, grace_timeout_s: float = 1.5) -> None:
        self._stop_event.set()
        if self._process.is_alive():
            self._process.join(timeout=grace_timeout_s)
        if self._process.is_alive():
            self._process.terminate()
            self._process.join(timeout=1.0)
        if self._process.is_alive():
            self._process.kill()
            self._process.join(timeout=1.0)
        try:
            self._pipe.close()
        except Exception:
            pass


def compute_backoff_delay(
    attempt: int,
    *,
    base_s: float = 1.0,
    cap_s: float = 30.0,
    rng: Callable[[float, float], float] = random.uniform,
) -> float:
    """Compute jittered exponential backoff capped at 30 seconds."""
    raw = min(cap_s, base_s * (2 ** max(0, attempt)))
    jittered = rng(0.5 * raw, raw)
    return min(cap_s, max(0.0, jittered))


@dataclass
class RtspSourceRunner:
    """Asynchronous lifecycle owner for one configured RTSP source."""

    source_id: UUID
    config: RtspSourceConfig
    policy: RtspAdmissionPolicy = field(default_factory=RtspAdmissionPolicy)
    on_packet: Callable[[FramePacket], Awaitable[None] | None] | None = None
    on_state_change: Callable[[SourceLifecycleState, str | None], Awaitable[None] | None] | None = None
    reader_factory: Callable[[], Any] | None = None
    clock: Callable[[], float] = time.monotonic
    utc_now: Callable[[], datetime] = lambda: datetime.now(UTC)
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep
    rng: Callable[[float, float], float] = random.uniform
    stable_reset_s: float = 10.0
    offline_after_failures: int = 3
    backoff_base_s: float = 1.0
    backoff_cap_s: float = 30.0

    state: SourceLifecycleState = SourceLifecycleState.IDLE
    epoch_id: UUID | None = None
    latest_packet: FramePacket | None = None
    received_frames: int = 0
    decoded_frames: int = 0
    skipped_frames: int = 0
    dropped_frames: int = 0
    invalid_frames: int = 0
    reconnect_count: int = 0
    consecutive_failures: int = 0
    last_frame_at: datetime | None = None
    last_frame_monotonic: float | None = None
    last_error: str | None = None
    _task: asyncio.Task[None] | None = None
    _active_reader: Any = None
    _stopped: bool = False
    _frame_event: asyncio.Event = field(default_factory=asyncio.Event)

    async def _set_state(self, new_state: SourceLifecycleState, error: str | None = None) -> None:
        self.state = new_state
        if error is not None:
            self.last_error = sanitize_error(error)
        elif new_state == SourceLifecycleState.RUNNING:
            self.last_error = None
        if self.on_state_change is not None:
            res = self.on_state_change(new_state, self.last_error)
            if asyncio.iscoroutine(res):
                await res

    def consume_latest(self) -> FramePacket | None:
        """Pop the single bounded latest packet for downstream processing."""
        pkt = self.latest_packet
        self.latest_packet = None
        return pkt

    def _offer_packet(self, pkt: FramePacket) -> None:
        self.received_frames += 1
        self.decoded_frames += 1
        self.epoch_id = pkt.epoch_id
        self.last_frame_at = pkt.capture_at
        self.last_frame_monotonic = pkt.received_monotonic
        if self.latest_packet is not None:
            self.dropped_frames += 1
        self.latest_packet = pkt
        self._frame_event.set()

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            raise SourceConflictError(f"RTSP source {self.source_id} is already active")
        self._stopped = False
        self._task = asyncio.create_task(self._run_loop(), name=f"rtsp-{self.source_id}")

    async def stop(self) -> None:
        self._stopped = True
        reader = self._active_reader
        if reader is not None:
            try:
                await asyncio.to_thread(self._stop_reader, reader)
            except Exception:
                pass
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self._set_state(SourceLifecycleState.STOPPED)

    @staticmethod
    def _stop_reader(reader: Any) -> None:
        if hasattr(reader, "stop"):
            reader.stop()
        elif hasattr(reader, "close"):
            reader.close()

    def _create_reader(self) -> Any:
        if self.reader_factory is not None:
            return self.reader_factory()
        return RtspDecoderProcess(
            source_id=self.source_id,
            url=self.config.url,
            secret_ref=self.config.secret_ref,
            policy=self.policy,
            connect_timeout_s=self.config.connect_timeout_s,
            read_timeout_s=self.config.read_timeout_s,
            synthetic_replay=self.config.synthetic_replay,
            rotation_override=self.config.rotation_override,
        )

    async def _run_loop(self) -> None:
        try:
            while not self._stopped:
                await self._set_state(
                    SourceLifecycleState.RECONNECTING
                    if self.reconnect_count > 0
                    else SourceLifecycleState.CONNECTING
                )
                try:
                    validate_rtsp_target(self.config.url, self.policy)
                    resolve_secret_ref(self.config.secret_ref)
                except SourceAdmissionError as exc:
                    await self._set_state(SourceLifecycleState.OFFLINE, str(exc))
                    return

                reader = await asyncio.to_thread(self._create_reader)
                self._active_reader = reader
                stable_since: float | None = None
                try:
                    if isinstance(reader, FrameSource):
                        await asyncio.to_thread(reader.open)
                        await self._set_state(SourceLifecycleState.RUNNING)
                        while not self._stopped:
                            try:
                                pkt = await asyncio.to_thread(reader.read)
                            except SourceInvalidFrameError as exc:
                                self.invalid_frames += 1
                                self.skipped_frames += 1
                                logger.warning("Skipping invalid RTSP frame for %s: %s", self.source_id, exc)
                                continue
                            if pkt is None:
                                continue
                            if stable_since is None:
                                stable_since = self.clock()
                            elif (self.clock() - stable_since) >= self.stable_reset_s:
                                self.consecutive_failures = 0
                            self._offer_packet(pkt)
                            if self.on_packet is not None:
                                res = self.on_packet(pkt)
                                if asyncio.iscoroutine(res):
                                    await res
                    else:
                        # Isolated RtspDecoderProcess
                        while not self._stopped:
                            msg = await asyncio.to_thread(reader.recv, 0.2)
                            if msg is None:
                                continue
                            kind, payload = msg
                            if kind == "opened":
                                await self._set_state(SourceLifecycleState.RUNNING)
                            elif kind == "packet":
                                pkt = payload
                                if stable_since is None:
                                    stable_since = self.clock()
                                elif (self.clock() - stable_since) >= self.stable_reset_s:
                                    self.consecutive_failures = 0
                                self._offer_packet(pkt)
                                if self.on_packet is not None:
                                    res = self.on_packet(pkt)
                                    if asyncio.iscoroutine(res):
                                        await res
                            elif kind == "invalid":
                                self.invalid_frames += 1
                                self.skipped_frames += 1
                            elif kind == "eof":
                                raise SourceEndOfStream(str(payload))
                            elif kind == "error":
                                err_type, err_msg = payload
                                if err_type == "SourceAdmissionError":
                                    raise SourceAdmissionError(err_msg)
                                raise SourceTransientError(err_msg)
                except asyncio.CancelledError:
                    raise
                except SourceAdmissionError as exc:
                    await self._set_state(SourceLifecycleState.OFFLINE, str(exc))
                    return
                except (SourceTransientError, SourceEndOfStream) as exc:
                    if self._stopped:
                        break
                    self.consecutive_failures += 1
                    self.reconnect_count += 1
                    next_state = (
                        SourceLifecycleState.OFFLINE
                        if self.consecutive_failures >= self.offline_after_failures
                        else SourceLifecycleState.RECONNECTING
                    )
                    await self._set_state(next_state, str(exc))
                    delay = compute_backoff_delay(
                        self.consecutive_failures - 1,
                        base_s=self.backoff_base_s,
                        cap_s=self.backoff_cap_s,
                        rng=self.rng,
                    )
                    await self.sleep_fn(delay)
                finally:
                    self._active_reader = None
                    await asyncio.to_thread(self._stop_reader, reader)
        except asyncio.CancelledError:
            pass

    def status_dict(self) -> dict[str, Any]:
        return {
            "source_id": str(self.source_id),
            "state": self.state.value,
            "epoch_id": str(self.epoch_id) if self.epoch_id else None,
            "received_frames": self.received_frames,
            "decoded_frames": self.decoded_frames,
            "skipped_frames": self.skipped_frames,
            "dropped_frames": self.dropped_frames,
            "invalid_frames": self.invalid_frames,
            "reconnect_count": self.reconnect_count,
            "consecutive_failures": self.consecutive_failures,
            "last_frame_at": self.last_frame_at.isoformat() if self.last_frame_at else None,
            "last_error": self.last_error,
            "queue_depth": 1 if self.latest_packet is not None else 0,
        }


class RtspSourceManager:
    """Single-owner registry for active RTSP source lifecycles."""

    def __init__(self) -> None:
        self._runners: dict[str, RtspSourceRunner] = {}
        self._lock = asyncio.Lock()

    def get(self, source_id: str) -> RtspSourceRunner | None:
        return self._runners.get(source_id)

    def list_status(self) -> list[dict[str, Any]]:
        return [r.status_dict() for r in self._runners.values()]

    async def start_source(
        self,
        source_id: UUID,
        config: RtspSourceConfig,
        *,
        policy: RtspAdmissionPolicy | None = None,
        on_packet: Callable[[FramePacket], Awaitable[None] | None] | None = None,
        on_state_change: Callable[[SourceLifecycleState, str | None], Awaitable[None] | None] | None = None,
        converge: bool = False,
    ) -> RtspSourceRunner:
        key = str(source_id)
        async with self._lock:
            existing = self._runners.get(key)
            if existing is not None and existing._task is not None and not existing._task.done():
                if converge:
                    return existing
                raise SourceConflictError(f"RTSP source {key} is already active")
            runner = RtspSourceRunner(
                source_id=source_id,
                config=config,
                policy=policy or RtspAdmissionPolicy(),
                on_packet=on_packet,
                on_state_change=on_state_change,
            )
            await runner.start()
            self._runners[key] = runner
            return runner

    async def stop_source(self, source_id: str) -> bool:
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


rtsp_source_manager = RtspSourceManager()
