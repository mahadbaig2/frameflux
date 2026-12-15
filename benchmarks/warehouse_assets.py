"""Provision the pinned TalTech recording and optionally the AGPL LOCO model."""
import argparse
import hashlib
import os
import shutil
from fractions import Fraction
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(".models/warehouse")
ASSETS = {
    "Camera1.mp4": (
        "https://data.taltech.ee/records/e9wxe-qpv69/files/Camera1.mp4?download=1",
        "f4ca29337818aa33d19574152d162b226b2c008d27ea4885365e10b9c32c3a63",
    ),
    "real-camera-026-0000.mp4": (
        "https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces/resolve/"
        "d38193be60906679124732a4be9a6516821e2bed/MTMC_Tracking_2026/test/"
        "Warehouse_026/videos/Camera_0000.mp4",
        "83ed232a2f5fe3031807ed19020e1a44fe386e89b68f9bea621797f1552c9cda",
    ),
    "loco.onnx": (
        "https://huggingface.co/AllanDai/freightlens-yolo11n-loco/resolve/"
        "904cac44199276d8e9443d692d9640326ab6c8e0/freightlens-yolo11n-loco.onnx",
        "3760e6c7dac8016e6bbf3038487281282380d72f22660fc58a5b42329d4370f8",
    ),
}


def verify(path: Path, sha256: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise RuntimeError(f"SHA-256 mismatch for {path}. Check the upstream artifact.")


def prepare_aisle(path: Path) -> None:
    """Crop the aisle and preserve the 24 Hz frame timing."""
    import av

    target = path.with_suffix(".partial.mp4")
    try:
        with av.open(str(ROOT / "Camera1.mp4")) as source, av.open(str(target), "w") as output:
            stream = output.add_stream("libx264", rate=24, options={"preset": "veryfast", "crf": "18"})
            stream.codec_context.width = 300
            stream.codec_context.height = 830
            stream.pix_fmt = "yuv420p"
            for index, frame in enumerate(source.decode(video=0)):
                if index < 36 * 24:
                    continue
                if index >= 48 * 24:
                    break
                pixels = frame.to_ndarray(format="rgb24")[250:1080, 875:1175].copy()
                cropped = av.VideoFrame.from_ndarray(pixels, format="rgb24")
                cropped.pts = index - 36 * 24
                cropped.time_base = Fraction(1, 24)
                for packet in stream.encode(cropped):
                    output.mux(packet)
            for packet in stream.encode():
                output.mux(packet)
        os.replace(target, path)
    finally:
        target.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="store_true", help="Also download the AGPL-3.0 model")
    parser.add_argument("--real", action="store_true", help="Also fetch the real SmartSpaces camera recording")
    parser.add_argument("--crop", action="store_true", help="Prepare the aisle clip for the SKU47 replay")
    args = parser.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    names = ["Camera1.mp4"]
    if args.model:
        names.append("loco.onnx")
    if args.real:
        names.append("real-camera-026-0000.mp4")
    for name in names:
        url, sha256 = ASSETS[name]
        path = ROOT / name
        if path.exists():
            verify(path, sha256)
        else:
            pending = path.with_suffix(path.suffix + ".partial")
            try:
                with urlopen(url, timeout=90) as remote, pending.open("wb") as out:
                    shutil.copyfileobj(remote, out)
                verify(pending, sha256)
                os.replace(pending, path)
            finally:
                pending.unlink(missing_ok=True)
        print("Verified", path)
    if args.crop:
        path = ROOT / "aisle-close.mp4"
        prepare_aisle(path)
        print("Prepared", path)


if __name__ == "__main__":
    main()
