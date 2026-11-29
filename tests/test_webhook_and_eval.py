import json

import httpx

from servicepilot.agent import Agent
from servicepilot.evals import run_eval
from servicepilot.webhook import WebhookEmitter


def test_n8n_webhook_receives_agent_events(store):
    got = []

    def handler(req):
        got.append((json.loads(req.content), req.headers.get("Idempotency-Key")))
        return httpx.Response(200, json={"ok": True})
    hook = WebhookEmitter("http://n8n.test/webhook/servicepilot", transport=httpx.MockTransport(handler))
    Agent(store, webhook=hook).handle_message("MSG-004")
    events = [g[0]["event"] for g in got]
    assert events == ["safety_alert", "approval_needed"]
    assert got[0][0]["source"] == "servicepilot" and got[0][0]["payload"]["ticket"] == "T-1001" and got[0][1]


def test_webhook_failure_does_not_break_agent(store):
    hook = WebhookEmitter("http://n8n.test/x", transport=httpx.MockTransport(lambda r: httpx.Response(500)), retries=1)
    run = Agent(store, webhook=hook).handle_message("MSG-004")
    assert run["status"] == "completed" and hook.log[0]["status"] == "HTTP 500"


def test_eval_quality_bar():
    dev, hold = run_eval(None, "dev"), run_eval(None, "holdout")
    assert dev["end_to_end_pass"]["pct"] >= 90
    assert hold["routing"]["pct"] == 100 and hold["fault_top1"]["pct"] >= 75
    for r in (dev, hold):
        assert r["safety_recall"]["pct"] == 100
        assert r["money_guardrail_violations"] == 0
        assert r["scheduling"]["double_bookings"] == 0 and r["scheduling"]["hv_violations"] == 0
        assert r["runs_failed"] == 0
