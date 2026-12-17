"""Publish an approved local video fixture to a local MediaMTX RTSP path."""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse, urlunparse

_URL_CREDS_RE = re.compile(r"(rtmps?|rtsps?)://([^/@:\s]+):([^/@\s]+)@", re.IGNORECASE)
_STATIC_DOCKER_SH = 'apk add --no-cache -q ffmpeg >/dev/null && exec "$@"'


def redact_url(url: str) -> str:
    """Redact userinfo credentials in an RTSP/RTMP URL while preserving host, port, and path."""
    parsed = urlparse(url)
    if parsed.username or parsed.password:
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = f":{parsed.port}" if parsed.port else ""
        return urlunparse(parsed._replace(netloc=f"***:***@{host}{port}"))
    return url


def redact_secrets(text: str, *urls: str) -> str:
    """Redact any RTSP/RTMP URL credentials and explicit passwords from arbitrary text."""
    redacted = _URL_CREDS_RE.sub(lambda m: f"{m.group(1)}://***:***@", text)
    for url in urls:
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.password:
            redacted = redacted.replace(parsed.password, "***")
        if parsed.username and parsed.password:
            redacted = redacted.replace(f"{parsed.username}:{parsed.password}@", "***:***@")
    return redacted


def rewrite_rtsp_url_for_docker(url: str) -> str:
    """Rewrite only loopback hostname (127.0.0.1 / localhost) to host.docker.internal."""
    parsed = urlparse(url)
    hostname = parsed.hostname
    if hostname not in ("127.0.0.1", "localhost"):
        return url
    auth = ""
    if parsed.username is not None or parsed.password is not None:
        user = parsed.username or ""
        if parsed.password is not None:
            auth = f"{user}:{parsed.password}@"
        else:
            auth = f"{user}@"
    port = f":{parsed.port}" if parsed.port else ""
    return urlunparse(parsed._replace(netloc=f"{auth}host.docker.internal{port}"))


def build_ffmpeg_args(
    input_path: str,
    rtsp_url: str,
    loop: bool,
    transcode: bool,
) -> list[str]:
    """Build discrete FFmpeg argument list without shell interpolation."""
    args = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-re"]
    if loop:
        args.extend(["-stream_loop", "-1"])
    args.extend(["-i", input_path, "-an"])
    if transcode:
        args.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "24"])
    else:
        args.extend(["-c:v", "copy"])
    args.extend(["-f", "rtsp", "-rtsp_transport", "tcp", rtsp_url])
    return args


def build_docker_command(
    input_path: Path,
    rtsp_url: str,
    loop: bool,
    transcode: bool,
) -> list[str]:
    """Build Docker command with read-only fixture mount and positional FFmpeg args."""
    mount_dir = input_path.parent.resolve()
    container_input = f"/work/{input_path.name}"
    container_url = rewrite_rtsp_url_for_docker(rtsp_url)
    ff_args = build_ffmpeg_args(container_input, container_url, loop, transcode)
    return [
        "docker",
        "run",
        "--rm",
        "--add-host=host.docker.internal:host-gateway",
        "-v",
        f"{mount_dir}:/work:ro",
        "alpine:3.20",
        "sh",
        "-c",
        _STATIC_DOCKER_SH,
        "_",
        *ff_args,
    ]


def run_publisher_command(cmd: list[str], rtsp_url: str) -> int:
    """Execute publisher command and redact any credentials in surfaced output or errors."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        print(f"Publisher failed to start: {redact_secrets(str(exc), rtsp_url)}", file=sys.stderr)
        return 1

    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            sys.stderr.write(redact_secrets(line, rtsp_url))
            sys.stderr.flush()
    except KeyboardInterrupt:
        proc.terminate()
    rc = proc.wait()
    if rc != 0:
        print(
            f"Publisher exited with code {rc} for {redact_url(rtsp_url)}",
            file=sys.stderr,
        )
    return rc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(".models/warehouse/timestamp_marker.mp4"))
    parser.add_argument("--rtsp-url", default="rtsp://ff_pub:ff_local_pub_dev@127.0.0.1:8554/warehouse-test")
    parser.add_argument("--expected-sha256", default=None)
    parser.add_argument("--loop", action="store_true", help="Loop fixture continuously (synthetic replay only)")
    parser.add_argument("--transcode", action="store_true", help="Transcode to H.264 instead of stream copy")
    parser.add_argument("--docker", action="store_true", help="Run FFmpeg inside alpine:3.20 container")
    args = parser.parse_args()

    if not args.input.is_file():
        raise SystemExit(f"Fixture not found: {args.input}")

    with args.input.open("rb") as fh:
        sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
    if args.expected_sha256 and sha256 != args.expected_sha256:
        raise SystemExit(f"SHA-256 mismatch for {args.input}: {sha256} != {args.expected_sha256}")

    safe_url = redact_url(args.rtsp_url)
    mode = "synthetic-replay-loop" if args.loop else "single-pass"
    codec_mode = "libx264-gop24" if args.transcode else "copy"
    print(f"Publishing {args.input} (sha256={sha256}, mode={mode}, video={codec_mode}) -> {safe_url}")

    if not args.docker and shutil.which("ffmpeg"):
        cmd = build_ffmpeg_args(str(args.input), args.rtsp_url, args.loop, args.transcode)
    else:
        cmd = build_docker_command(args.input, args.rtsp_url, args.loop, args.transcode)
    raise SystemExit(run_publisher_command(cmd, args.rtsp_url))


if __name__ == "__main__":
    main()
