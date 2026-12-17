"""Publish an approved local video fixture to a local MediaMTX RTSP path."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse, urlunparse


def redact_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.username or parsed.password:
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        return urlunparse(parsed._replace(netloc=f"***:***@{host}{port}"))
    return url


def build_ffmpeg_args(
    input_path: str,
    rtsp_url: str,
    loop: bool,
    transcode: bool,
) -> list[str]:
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

    sha256 = hashlib.file_digest(args.input.open("rb"), "sha256").hexdigest()
    if args.expected_sha256 and sha256 != args.expected_sha256:
        raise SystemExit(f"SHA-256 mismatch for {args.input}: {sha256} != {args.expected_sha256}")

    safe_url = redact_url(args.rtsp_url)
    mode = "synthetic-replay-loop" if args.loop else "single-pass"
    codec_mode = "libx264-gop24" if args.transcode else "copy"
    print(f"Publishing {args.input} (sha256={sha256}, mode={mode}, video={codec_mode}) -> {safe_url}")

    if not args.docker and shutil.which("ffmpeg"):
        cmd = build_ffmpeg_args(str(args.input), args.rtsp_url, args.loop, args.transcode)
        raise SystemExit(subprocess.run(cmd, check=False).returncode)

    mount_dir = args.input.parent.resolve()
    container_input = f"/work/{args.input.name}"
    container_url = args.rtsp_url.replace("127.0.0.1", "host.docker.internal").replace("localhost", "host.docker.internal")
    ff_args = build_ffmpeg_args(container_input, container_url, args.loop, args.transcode)
    shell_cmd = "apk add --no-cache -q ffmpeg && exec " + " ".join(
        f'"{a}"' if " " in a else a for a in ff_args
    )
    docker_cmd = [
        "docker", "run", "--rm", "--add-host=host.docker.internal:host-gateway",
        "-v", f"{mount_dir}:/work:ro",
        "alpine:3.20", "sh", "-c", shell_cmd,
    ]
    raise SystemExit(subprocess.run(docker_cmd, check=False).returncode)


if __name__ == "__main__":
    main()
