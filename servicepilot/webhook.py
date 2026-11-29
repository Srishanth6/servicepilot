"""Optional n8n integration: emit agent events to an n8n Webhook node.

Set N8N_WEBHOOK_URL (e.g. http://localhost:5678/webhook/servicepilot). Each event is POSTed as
JSON with an idempotency key; failures are retried twice and never break the agent.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone

import httpx


class WebhookEmitter:
    def __init__(self, url: str, transport: httpx.BaseTransport | None = None, timeout: float = 4.0, retries: int = 2):
        self.url = url
        self.transport = transport
        self.timeout = timeout
        self.retries = retries
        self.log: list[dict] = []

    def emit(self, event: str, payload: dict) -> str:
        body = {"source": "servicepilot", "event": event, "payload": payload,
                "sent_at": datetime.now(timezone.utc).isoformat()}
        key = hashlib.sha256(json.dumps([event, payload], sort_keys=True, default=str).encode()).hexdigest()[:24]
        status = "failed"
        for attempt in range(self.retries + 1):
            try:
                with httpx.Client(timeout=self.timeout, transport=self.transport) as c:
                    r = c.post(self.url, json=body, headers={"Idempotency-Key": key})
                if r.status_code < 300:
                    status = "delivered"
                    break
                status = f"HTTP {r.status_code}"
            except httpx.HTTPError as e:
                status = f"error: {type(e).__name__}"
            time.sleep(0.2 * (attempt + 1))
        self.log.append({"event": event, "status": status, "key": key})
        return status


def from_env(transport: httpx.BaseTransport | None = None) -> WebhookEmitter | None:
    url = os.getenv("N8N_WEBHOOK_URL", "").strip()
    return WebhookEmitter(url, transport=transport) if url else None
