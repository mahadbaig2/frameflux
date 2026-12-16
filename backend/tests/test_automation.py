"""Unit and API tests for Phase 7 signed webhooks, SSRF protection, and Prometheus metrics."""
from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.automation import deliver_webhook, sign_payload, validate_webhook_destination
from backend.app.main import app


def test_webhook_ssrf_validation() -> None:
    validate_webhook_destination("http://127.0.0.1:9999/hook")
    validate_webhook_destination("https://example.com/hook")
    with pytest.raises(ValueError):
        validate_webhook_destination("http://169.254.169.254/latest/meta-data")
    with pytest.raises(ValueError):
        validate_webhook_destination("http://example.com/hook")
    with pytest.raises(ValueError):
        validate_webhook_destination("ftp://127.0.0.1/hook")


def test_signed_webhook_retry_and_delivery() -> None:
    attempts = 0
    seen_headers: dict[str, str] = {}
    seen_body = b""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts, seen_headers, seen_body
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, text="retry")
        seen_headers = dict(request.headers)
        seen_body = request.content
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    res = asyncio.run(
        deliver_webhook(
            "http://127.0.0.1:9999/hook",
            {"event": "object_appeared"},
            secret="test-secret",
            max_attempts=3,
            transport=transport,
        )
    )
    assert res["status"] == "delivered"
    assert res["attempts"] == 2
    assert seen_headers["x-frameflux-signature"] == sign_payload("test-secret", seen_body)
    assert "x-frameflux-delivery-id" in seen_headers


def test_prometheus_metrics_endpoint() -> None:
    with TestClient(app) as client:
        r = client.get("/api/v1/metrics/prometheus")
        assert r.status_code == 200
        assert "frameflux_active_sessions" in r.text
        assert "frameflux_total_events" in r.text
