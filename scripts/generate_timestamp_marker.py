"""Generate and verify a deterministic synthetic timestamp + color marker MP4."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

MARKERS = (
    {"start_s": 0.0, "end_s": 2.0, "name": "red", "ffmpeg_color": "0xDC1E1E", "rgb": (220, 30, 30)},
    {"start_s": 2.0, "end_s": 4.0, "name": "green", "ffmpeg_color": "0x1EC81E", "rgb": (30, 200, 30)},
    {"start_s": 4.0, "end_s": 6.0, "name": "blue", "ffmpeg_color": "0x1E3CDC", "rgb": (30, 60, 220)},
    {"start_s": 6.0, "end_s": 8.0, "name": "yellow", "ffmpeg_color": "0xDCDC1E", "rgb": (220, 220, 30)},
    {"start_s": 8.0, "end_s": 10.0, "name": "cyan", "ffmpeg_color": "0x1EDCDC", "rgb": (30, 220, 220)},
)
FPS = 24
DURATION_S = 10.0
WIDTH = 640
HEIGHT = 360
TOLERANCE_S = 1.0 / FPS + 1e-4


def _build_ffmpeg_filter() -> str:
    inputs = ";".join(
        f"color=c={m['ffmpeg_color']}:s={WIDTH}x{HEIGHT}:r={FPS}:d=2.0[v{i}]"
        for i, m in enumerate(MARKERS)
    )
    concat = "".join(f"[v{i}]" for i in range(len(MARKERS))) + f"concat=n={len(MARKERS)}:v=1:a=0[cat]"
    overlay = (
        "[cat]drawbox=x=20:y=20:w=600:h=72:color=black@0.65:t=fill,"
        "drawtext=text='t=%{pts\\:flt}s  frame=%{n}':x=36:y=42:fontsize=28:fontcolor=white[outv]"
    )
    return f"{inputs};{concat};{overlay}"


def generate_via_ffmpeg(output_path: Path, use_docker: bool) -> tuple[str, dict]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    filter_complex = _build_ffmpeg_filter()
    ffmpeg_cmd_parts = [
        "ffmpeg", "-y",
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-r", str(FPS), "-movflags", "+faststart",
    ]
    if not use_docker and shutil.which("ffmpeg") and shutil.which("ffprobe"):
        ver = subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0]
        subprocess.run([*ffmpeg_cmd_parts, str(output_path)], check=True)
        probe_raw = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(output_path)],
            text=True,
        )
        return ver, json.loads(probe_raw)

    mount_dir = output_path.parent.resolve()
    container_file = f"/work/{output_path.name}"
    shell_cmd = (
        "apk add --no-cache -q ffmpeg font-dejavu && "
        "ffmpeg -version | head -n 1 > /work/.ffmpeg_ver.txt && "
        f"ffmpeg -y -filter_complex \"{filter_complex}\" -map \"[outv]\" "
        f"-c:v libx264 -preset medium -crf 18 -pix_fmt yuv420p -r {FPS} -movflags +faststart {container_file} && "
        f"ffprobe -v error -show_format -show_streams -of json {container_file} > /work/.ffprobe.json"
    )
    subprocess.run(
        ["docker", "run", "--rm", "-v", f"{mount_dir}:/work", "alpine:3.20", "sh", "-c", shell_cmd],
        check=True,
    )
    ver = (mount_dir / ".ffmpeg_ver.txt").read_text(encoding="utf-8").strip()
    probe = json.loads((mount_dir / ".ffprobe.json").read_text(encoding="utf-8"))
    (mount_dir / ".ffmpeg_ver.txt").unlink(missing_ok=True)
    (mount_dir / ".ffprobe.json").unlink(missing_ok=True)
    return ver, probe


def generate_via_pyav(output_path: Path) -> tuple[str, dict]:
    """Generate the deterministic synthetic marker MP4 using PyAV without requiring ffmpeg binary."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    target = output_path.with_suffix(".partial.mp4")
    try:
        with av.open(str(target), "w", options={"movflags": "+faststart"}) as output:
            stream = output.add_stream(
                "libx264",
                rate=FPS,
                options={
                    "preset": "medium",
                    "crf": "18",
                    "x264-params": f"keyint={FPS}:min-keyint={FPS}:scenecut=0",
                },
            )
            stream.codec_context.width = WIDTH
            stream.codec_context.height = HEIGHT
            stream.codec_context.pix_fmt = "yuv420p"
            stream.codec_context.gop_size = FPS
            total_frames = int(DURATION_S * FPS)
            for idx in range(total_frames):
                t_s = idx / FPS
                marker = next(m for m in MARKERS if m["start_s"] - 1e-6 <= t_s < m["end_s"])
                frame_rgb = np.empty((HEIGHT, WIDTH, 3), dtype=np.uint8)
                frame_rgb[:, :] = marker["rgb"]
                frame_rgb[20:92, 20:620] = (frame_rgb[20:92, 20:620].astype(np.float32) * 0.35).astype(np.uint8)
                cv2.putText(
                    frame_rgb,
                    f"t={t_s:.6f}s  frame={idx}",
                    (36, 68),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.85,
                    (255, 255, 255),
                    2,
                    cv2.LINE_AA,
                )
                vf = av.VideoFrame.from_ndarray(frame_rgb, format="rgb24")
                vf.pts = idx
                vf.time_base = Fraction(1, FPS)
                for pkt in stream.encode(vf):
                    output.mux(pkt)
            for pkt in stream.encode():
                output.mux(pkt)
        os.replace(target, output_path)
    finally:
        target.unlink(missing_ok=True)

    with av.open(str(output_path)) as probed:
        vs = probed.streams.video[0]
        duration_s = float(probed.duration / av.time_base) if probed.duration else DURATION_S
        probe = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": vs.codec_context.name,
                    "pix_fmt": vs.codec_context.pix_fmt,
                    "width": vs.codec_context.width,
                    "height": vs.codec_context.height,
                    "r_frame_rate": str(vs.average_rate or Fraction(FPS, 1)),
                }
            ],
            "format": {"duration": str(round(duration_s, 6))},
        }
    return f"PyAV {av.__version__} (libx264)", probe


def ensure_timestamp_marker(output_path: Path = Path(".models/warehouse/timestamp_marker.mp4")) -> Path:
    """Ensure the synthetic timestamp marker fixture exists and passes boundary checks."""
    if not output_path.is_file():
        generate_via_pyav(output_path)
        verify_marker_boundaries(output_path)
    return output_path


def verify_marker_boundaries(video_path: Path) -> list[dict]:
    check_targets_s = [0.0, 1.958, 2.0, 3.958, 4.0, 5.958, 6.0, 7.958, 8.0, 9.958]
    results = []
    with av.open(str(video_path)) as container:
        stream = container.streams.video[0]
        frames = list(container.decode(video=0))
        for target_s in check_targets_s:
            expected_idx = min(len(frames) - 1, round(target_s * FPS))
            frame = frames[expected_idx]
            pts_s = float(frame.pts * stream.time_base)
            discrepancy_s = abs(pts_s - target_s)
            rgb = frame.to_ndarray(format="rgb24")
            center_rgb = tuple(int(v) for v in np.median(rgb[160:220, 280:360], axis=(0, 1)))
            expected_marker = next(m for m in MARKERS if m["start_s"] - 1e-6 <= target_s < m["end_s"])
            color_l1 = sum(abs(a - b) for a, b in zip(center_rgb, expected_marker["rgb"], strict=True))
            if discrepancy_s > TOLERANCE_S:
                raise AssertionError(f"Timestamp discrepancy {discrepancy_s:.5f}s > {TOLERANCE_S:.5f}s at {target_s}s")
            if color_l1 > 45:
                raise AssertionError(f"Marker color mismatch at {target_s}s: got {center_rgb}, expected {expected_marker['rgb']}")
            results.append({
                "target_s": target_s,
                "frame_index": expected_idx,
                "decoded_pts_s": round(pts_s, 6),
                "discrepancy_s": round(discrepancy_s, 6),
                "expected_marker": expected_marker["name"],
                "sampled_center_rgb": list(center_rgb),
                "color_l1_error": color_l1,
            })
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".models/warehouse/timestamp_marker.mp4"))
    parser.add_argument("--report", type=Path, default=Path(".models/warehouse/timestamp_marker_report.json"))
    parser.add_argument("--docker", action="store_true", help="Force Docker alpine:3.20 FFmpeg")
    parser.add_argument("--pyav", action="store_true", help="Generate deterministically via PyAV (no external ffmpeg)")
    args = parser.parse_args()

    if args.pyav or (not args.docker and not (shutil.which("ffmpeg") and shutil.which("ffprobe"))):
        ffmpeg_ver, probe = generate_via_pyav(args.output)
    else:
        ffmpeg_ver, probe = generate_via_ffmpeg(args.output, use_docker=args.docker)
    sha256 = hashlib.file_digest(args.output.open("rb"), "sha256").hexdigest()
    boundary_checks = verify_marker_boundaries(args.output)
    vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    report = {
        "artifact_path": str(args.output),
        "sha256": sha256,
        "ffmpeg_version": ffmpeg_ver,
        "codec": vstream["codec_name"],
        "pix_fmt": vstream["pix_fmt"],
        "width": int(vstream["width"]),
        "height": int(vstream["height"]),
        "r_frame_rate": vstream["r_frame_rate"],
        "duration_s": float(probe["format"]["duration"]),
        "tolerance_s": round(TOLERANCE_S, 6),
        "markers": MARKERS,
        "boundary_checks": boundary_checks,
        "note": "x264 bitstream checksums can vary across encoder/libx264 versions; timestamp and color checks validate functional parity.",
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"sha256": sha256, "duration_s": report["duration_s"], "checks": len(boundary_checks)}, indent=2))


if __name__ == "__main__":
    main()
