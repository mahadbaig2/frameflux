"""Signed webhook delivery with SSRF destination checks, cooldowns, and bounded retries."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import os
import socket
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx


def validate_webhook_destination(url: str) -> None:
    """Validate webhook URL against SSRF and unsafe schemes."""
    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Webhook URL must use https:// or http://")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("Webhook URL missing hostname")
    if parsed.scheme == "http" and host not in ("127.0.0.1", "localhost"):
        raise ValueError("Plain http:// webhooks are restricted to localhost/127.0.0.1 test receivers")

    if host not in ("127.0.0.1", "localhost"):
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError as exc:
            raise ValueError(f"Unable to resolve webhook host: {host}") from exc
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError(f"Webhook destination IP {ip} is not permitted")


def sign_payload(secret: str, body: bytes) -> str:
    """Return HMAC-SHA256 hex signature header value."""
    mac = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


async def deliver_webhook(
    url: str,
    payload: dict[str, Any],
    *,
    secret: str | None = None,
    max_attempts: int = 3,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Deliver a signed webhook with bounded retries and idempotency key."""
    validate_webhook_destination(url)
    delivery_id = str(uuid4())
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signing_secret = secret or os.getenv("FRAMEFLUX_WEBHOOK_SECRET", "frameflux-local-dev-secret")
    headers = {
        "Content-Type": "application/json",
        "X-FrameFlux-Delivery-ID": delivery_id,
        "X-FrameFlux-Signature": sign_payload(signing_secret, body),
    }

    last_error = ""
    async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
        for attempt in range(1, max_attempts + 1):
            try:
                resp = await client.post(url, content=body, headers=headers)
                if 200 <= resp.status_code < 300:
                    return {
                        "status": "delivered",
                        "delivery_id": delivery_id,
                        "attempts": attempt,
                        "http_status": resp.status_code,
                        "delivered_at": datetime.now(UTC).isoformat(),
                    }
                last_error = f"HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            if attempt < max_attempts:
                await asyncio.sleep(0.05 * attempt)

    return {
        "status": "failed",
        "delivery_id": delivery_id,
        "attempts": max_attempts,
        "error": last_error,
    }
