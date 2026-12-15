"""python -m benchmarks.detectors --model mobilenet-ssd (or rfdetr-nano / onnx)."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from vision.detection import ModelSpecification, create_detector
from vision.processing import FrameInput


def ort_predictor():
    import onnxruntime as ort
    import torch
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    session = ort.InferenceSession(".models/rfdetr-nano.onnx", options, providers=["CPUExecutionProvider"])
    mean = torch.tensor([0.485, 0.456, 0.406])[:, None, None]
    std = torch.tensor([0.229, 0.224, 0.225])[:, None, None]

    def predict(frame):
        rgb = torch.from_numpy(frame.rgb).permute(2, 0, 1).float() / 255
        batch = torch.nn.functional.interpolate(rgb[None], (384, 384), mode="bilinear", align_corners=False)
        boxes, logits = session.run(None, {"input": ((batch-mean)/std).numpy()})
        if not np.isfinite(boxes).all():
            raise ValueError("Invalid ONNX boxes")
        scores = 1 / (1 + np.exp(-logits.flatten()))
        return np.sort(scores[scores > 0.5])[-300:]

    return predict


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    import torch
    torch.set_num_threads(3)
    video = cv2.VideoCapture("public/demo.mp4")
    frames = []
    sid = uuid4()
    for i in range(30 + args.count):
        ok, bgr = video.read()
        if not ok:
            raise ValueError("Fixture too short")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        frames.append(FrameInput(rgb, rgb.shape[1], rgb.shape[0], i, i*40000, sid, sid))
    video.release()
    start = time.perf_counter()
    if args.model == "onnx":
        predict = ort_predictor()
    else:
        detector = create_detector(ModelSpecification(model_id=args.model, device="cpu", confidence_floor=0.5))

        def predict(frame):
            return detector.predict(frame).confidences

    load = time.perf_counter() - start
    times, counts = [], []
    for frame in frames:
        start = time.perf_counter()
        scores = predict(frame)
        times.append((time.perf_counter()-start)*1000)
        counts.append(len(scores))
    report = dict(model=args.model, load_s=load, first_ms=times[0], warmup=30,
                  p50_ms=np.median(times[30:]), p95_ms=np.percentile(times[30:],95),
                  fps=1000/np.mean(times[30:]), detections=counts[30:], ms=times[30:],
                  clip_sha256=hashlib.sha256(Path("public/demo.mp4").read_bytes()).hexdigest())
    Path(f".models/{args.model}.json").write_text(json.dumps(report, indent=2))
    print({k:v for k,v in report.items() if not isinstance(v,list)}, flush=True)
    if args.export:
        print(detector._model.export(output_dir=".models", verbose=False, fp16=False))


if __name__ == "__main__":
    run()
