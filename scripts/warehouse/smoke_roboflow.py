"""Reproducible C.1 smoke script for the isolated local Roboflow Inference service."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import ipaddress
import json
import math
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from inference_sdk import InferenceConfiguration, InferenceHTTPClient
from PIL import Image

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
TRUSTED_MODEL_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_.-]+)?$")
SENSITIVE_KEYS = ("api_key", "service_secret", "authorization", "token", "secret")


def validate_local_endpoint(endpoint: str) -> str:
    """Validate that endpoint is an explicit loopback HTTP URL with no embedded credentials."""
    parsed = urlparse(endpoint.strip())
    if parsed.scheme != "http":
        raise ValueError(f"Endpoint must use http:// for local loopback, got {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise ValueError("Endpoint URL must not contain embedded credentials")
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        try:
            addr = ipaddress.ip_address(host)
            if not addr.is_loopback:
                raise ValueError(f"Non-loopback endpoint rejected: {host!r}")
        except ValueError as exc:
            raise ValueError(f"External or untrusted endpoint rejected: {host!r}") from exc
    if parsed.port is None:
        raise ValueError("Endpoint must specify an explicit port (e.g. http://127.0.0.1:9001)")
    return f"{parsed.scheme}://{parsed.netloc}"


def validate_model_id(model_id: str) -> str:
    """Validate trusted model ID format."""
    cleaned = model_id.strip()
    if not cleaned or not TRUSTED_MODEL_ID_RE.match(cleaned):
        raise ValueError(f"Invalid or untrusted model_id: {model_id!r}")
    return cleaned


def redact_value(obj: Any, secrets: list[str]) -> Any:
    """Recursively redact sensitive keys and secret substrings."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if any(s in str(k).lower() for s in SENSITIVE_KEYS):
                out[k] = "[REDACTED]"
            else:
                out[k] = redact_value(v, secrets)
        return out
    if isinstance(obj, list):
        return [redact_value(item, secrets) for item in obj]
    if isinstance(obj, str):
        redacted = obj
        for secret in secrets:
            if secret:
                redacted = redacted.replace(secret, "[REDACTED]")
        return redacted
    return obj


def validate_response(payload: Any) -> dict[str, Any]:
    """Validate the object-detection response contract from Roboflow Inference."""
    if not isinstance(payload, dict):
        raise ValueError(f"Expected dict response, got {type(payload).__name__}")
    if "predictions" not in payload or not isinstance(payload["predictions"], list):
        raise ValueError("Response missing required 'predictions' list")
    image_meta = payload.get("image")
    if not isinstance(image_meta, dict) or "width" not in image_meta or "height" not in image_meta:
        raise ValueError("Response missing required 'image.width' / 'image.height'")
    img_w = int(image_meta["width"])
    img_h = int(image_meta["height"])
    if img_w <= 0 or img_h <= 0:
        raise ValueError(f"Invalid image dimensions in response: {img_w}x{img_h}")

    for idx, pred in enumerate(payload["predictions"]):
        if not isinstance(pred, dict):
            raise ValueError(f"Prediction[{idx}] is not an object")
        for key in ("x", "y", "width", "height", "confidence", "class"):
            if key not in pred:
                raise ValueError(f"Prediction[{idx}] missing required field {key!r}")
        for num_key in ("x", "y", "width", "height", "confidence"):
            val = float(pred[num_key])
            if not math.isfinite(val):
                raise ValueError(f"Prediction[{idx}].{num_key} is non-finite: {val}")
    return payload


def percentile(values: list[float], p: float) -> float | None:
    """Compute linear-interpolated percentile for a non-empty list."""
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 3)
    sorted_vals = sorted(values)
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(sorted_vals[int(k)], 3)
    return round(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f), 3)


def check_server_ready(endpoint: str, timeout: float) -> dict[str, Any]:
    """Verify server readiness via /info with redirects disabled."""
    with httpx.Client(follow_redirects=False, timeout=timeout) as http:
        resp = http.get(f"{endpoint}/info")
        if 300 <= resp.status_code < 400:
            raise RuntimeError(f"Redirect rejected from {endpoint}/info (HTTP {resp.status_code})")
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or "version" not in data:
            raise ValueError(f"Unexpected /info payload: {data!r}")
        return data


def run_once(
    client: InferenceHTTPClient,
    image_path: Path,
    model_id: str,
    timeout: float,
) -> tuple[dict[str, Any], float]:
    """Execute one inference call with an explicit timeout guard."""
    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.infer, str(image_path), model_id=model_id)
        try:
            raw = future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            raise TimeoutError(f"Inference request exceeded timeout of {timeout:.2f}s") from exc
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    validated = validate_response(raw)
    return validated, elapsed_ms


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="C.1 local Roboflow Inference smoke check")
    parser.add_argument("--image", required=True, type=Path, help="Path to approved local JPEG/PNG fixture")
    parser.add_argument("--endpoint", default="http://127.0.0.1:9001", help="Loopback Inference server URL")
    parser.add_argument("--model-id", default="rfdetr-nano", help="Trusted model ID (e.g. rfdetr-nano)")
    parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout in seconds (> 0)")
    parser.add_argument("--confidence", type=float, default=0.25, help="Confidence threshold in [0.0, 1.0]")
    parser.add_argument("--warmup", type=int, default=0, help="Warmup requests before measured repeats")
    parser.add_argument("--repeat", type=int, default=1, help="Number of measured inference requests")
    parser.add_argument("--api-key-env", default="ROBOFLOW_API_KEY", help="Env var holding optional API key")
    parser.add_argument("--output", type=Path, default=None, help="Optional path for sanitized JSON report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.timeout <= 0:
        print("ERROR: --timeout must be > 0", file=sys.stderr)
        return 2
    if not (0.0 <= args.confidence <= 1.0):
        print("ERROR: --confidence must be in [0.0, 1.0]", file=sys.stderr)
        return 2
    if args.warmup < 0 or args.repeat < 1:
        print("ERROR: --warmup must be >= 0 and --repeat must be >= 1", file=sys.stderr)
        return 2

    image_path: Path = args.image
    if not image_path.is_file():
        print(f"ERROR: Fixture image not found: {image_path}", file=sys.stderr)
        return 2

    try:
        endpoint = validate_local_endpoint(args.endpoint)
        model_id = validate_model_id(args.model_id)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    with Image.open(image_path) as im:
        src_width, src_height = im.size
    fixture_sha256 = hashlib.sha256(image_path.read_bytes()).hexdigest()

    api_key = os.environ.get(args.api_key_env) or None
    secrets = [s for s in (api_key,) if s]

    try:
        server_info = check_server_ready(endpoint, timeout=min(args.timeout, 10.0))
        config = InferenceConfiguration(
            confidence_threshold=args.confidence,
            api_key_transport="header",
            client_downsizing_disabled=True,
            disable_active_learning=True,
            max_concurrent_requests=1,
            max_batch_size=1,
        )
        client = InferenceHTTPClient(api_url=endpoint, api_key=api_key)
        client.configure(config)

        for _ in range(args.warmup):
            run_once(client, image_path, model_id, args.timeout)

        round_trip_ms: list[float] = []
        server_time_ms: list[float] = []
        last_response: dict[str, Any] = {}
        for _ in range(args.repeat):
            last_response, rtt = run_once(client, image_path, model_id, args.timeout)
            round_trip_ms.append(rtt)
            if isinstance(last_response.get("time"), (int, float)):
                server_time_ms.append(float(last_response["time"]) * 1000.0)
    except Exception as exc:
        print(f"ERROR: {redact_value(str(exc), secrets)}", file=sys.stderr)
        return 1

    report = {
        "milestone": "C.1",
        "measurement_kind": "smoke",
        "endpoint": endpoint,
        "server_info": redact_value(server_info, secrets),
        "requested_model_id": model_id,
        "resolved_model": redact_value(last_response.get("resolved_model"), secrets),
        "confidence_threshold": args.confidence,
        "fixture": {
            "path": image_path.as_posix(),
            "sha256": fixture_sha256,
            "width": src_width,
            "height": src_height,
        },
        "warmup_calls": args.warmup,
        "sample_count": args.repeat,
        "timing_ms": {
            "http_round_trip": {
                "samples": [round(x, 3) for x in round_trip_ms],
                "p50": percentile(round_trip_ms, 50),
                "p95": percentile(round_trip_ms, 95),
                "mean": round(statistics.mean(round_trip_ms), 3),
            },
            "server_reported": {
                "samples": [round(x, 3) for x in server_time_ms],
                "p50": percentile(server_time_ms, 50),
                "p95": percentile(server_time_ms, 95),
                "mean": round(statistics.mean(server_time_ms), 3) if server_time_ms else None,
            },
        },
        "prediction_count": len(last_response["predictions"]),
        "sanitized_response": redact_value(last_response, secrets),
    }

    rendered = json.dumps(report, indent=2)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
