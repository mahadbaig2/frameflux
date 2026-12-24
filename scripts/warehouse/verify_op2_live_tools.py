"""Executable OP.2 FiftyOne / CVAT readiness check and live roundtrip harness.

Usage:
  python scripts/warehouse/verify_op2_live_tools.py --mode check --output .tmp-b/op2_live_readiness.json
  python scripts/warehouse/verify_op2_live_tools.py --mode roundtrip --manifest tests/fixtures/warehouse/manifest.json --work-dir .tmp-b/op2_live
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.media.timestamps import decode_frame_at_offset  # noqa: E402
from ml.datasets.preprocessing import extract_samples_from_fixture  # noqa: E402
from ml.datasets.validation import (  # noqa: E402
    LiveToolUnavailableError,
    export_coco_cvat_roundtrip,
    probe_live_tool_readiness,
    run_live_cvat_roundtrip,
    run_live_fiftyone_roundtrip,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("check", "roundtrip"),
        default="check",
        help="check: inspect host readiness; roundtrip: execute live FiftyOne/CVAT handoff.",
    )
    parser.add_argument(
        "--tool",
        choices=("all", "fiftyone", "cvat"),
        default="all",
        help="Which live tool(s) to run in --mode roundtrip (default: all).",
    )
    parser.add_argument(
        "--require-live",
        action="store_true",
        help="Exit non-zero in --mode check if live FiftyOne or CVAT is not provisioned.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("tests/fixtures/warehouse/manifest.json"),
        help="Fixture manifest used to build the small approved packet for --mode roundtrip.",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path(".tmp-b/op2_live_roundtrip"),
        help="Scratch directory for exported/reimported artifacts.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional JSON output path for the readiness/roundtrip report.",
    )
    args = parser.parse_args(argv)

    readiness = probe_live_tool_readiness()
    report: dict[str, object] = {"readiness": readiness.to_dict()}

    if args.mode == "check":
        payload = json.dumps(report, indent=2, sort_keys=True)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
        print(payload)
        if args.require_live and readiness.local_json_roundtrip_only:
            return 2
        return 0

    run_fo = args.tool in ("all", "fiftyone")
    run_cvat = args.tool in ("all", "cvat")
    if (run_fo and not readiness.live_fiftyone_ready) or (run_cvat and not readiness.live_cvat_ready):
        report["error"] = (
            "Live FiftyOne/CVAT services are not provisioned: "
            + ", ".join(readiness.missing_items)
        )
        payload = json.dumps(report, indent=2, sort_keys=True)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
        print(payload, file=sys.stderr)
        return 2

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    samples = []
    for fixture in manifest["fixtures"]:
        if Path(fixture["local_path"]).is_file():
            samples.extend(extract_samples_from_fixture(fixture, num_samples=3))
    if not samples:
        print("No locally provisioned approved fixtures found for roundtrip.", file=sys.stderr)
        return 2

    export_dir = args.work_dir / "export"
    export_coco_cvat_roundtrip(samples, export_dir)
    coco_json = export_dir / "annotations_coco_cvat.json"

    fo_ok = True
    cvat_ok = True
    try:
        if run_fo:
            fo_ok, fo_errors, _ = run_live_fiftyone_roundtrip(
                coco_json, samples, args.work_dir / "fiftyone"
            )
            report["fiftyone_roundtrip"] = {"passed": fo_ok, "errors": fo_errors}
        if run_cvat:
            from PIL import Image  # type: ignore[import-not-found]

            cvat_dir = args.work_dir / "cvat"
            frames_dir = cvat_dir / "frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            for sample in samples:
                frame_path = frames_dir / f"{sample.sample_id.replace(':', '_')}.jpg"
                if not frame_path.is_file() and Path(sample.media_path).is_file():
                    decoded = decode_frame_at_offset(
                        Path(sample.media_path),
                        sample.recording_offset_us,
                        origin_pts_us=sample.origin_pts_us,
                    )
                    Image.fromarray(decoded.rgb).save(frame_path, format="JPEG")
            cvat_ok, cvat_errors, _ = run_live_cvat_roundtrip(
                coco_json, samples, cvat_dir
            )
            report["cvat_roundtrip"] = {"passed": cvat_ok, "errors": cvat_errors}
    except LiveToolUnavailableError as exc:
        print(f"Live tool unavailable: {exc}", file=sys.stderr)
        return 2

    payload = json.dumps(report, indent=2, sort_keys=True)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    print(payload)
    return 0 if (fo_ok and cvat_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
