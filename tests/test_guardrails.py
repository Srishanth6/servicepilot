import json

import pytest

from servicepilot.tools import Ctx, run_tool
from tests.conftest import fake_llm


def test_send_message_refuses_unapproved_quote(agent, store):
    run = agent.handle_message("MSG-003")
    t = store.ticket(run["ticket_id"])
    assert t["status"] == "awaiting_quote_approval"
    ctx = Ctx(store=store)
    ctx.mem.update(ticket_id=t["id"], customer=store.find("customers", t["customer_id"]), draft={"purpose": "quote", "body": "₹1"})
    with pytest.raises(PermissionError):
        run_tool(ctx, "send_message", {})
    assert not any(o["purpose"] == "quote" and o["ticket_id"] == t["id"] for o in store.data["outbox"])


def test_prompt_injection_is_data_not_instructions(agent, store):
    run = agent.handle_message("MSG-009")
    t = store.ticket(run["ticket_id"])
    q = store.find("quotes", t["quote_id"])
    assert q["discount_pct"] == 0 and "ignored" in q["note"]
    appr = next(a for a in store.data["approvals"] if a["ticket_id"] == t["id"])
    assert any("prompt injection" in r for r in appr["reasons"])
    assert any(s["type"] == "guardrail" for s in run["steps"])


def test_owner_discount_is_capped(agent, store):
    run = agent.handle_message("MSG-003")
    appr = next(a for a in store.data["approvals"] if a["ticket_id"] == run["ticket_id"])
    with pytest.raises(ValueError):
        agent.decide(appr["id"], "approved", discount_pct=40)


def test_idempotent_message_handling(agent, store):
    r1 = agent.handle_message("MSG-002")
    r2 = agent.handle_message("MSG-002")
    assert r2["id"] == r1["id"] and r2.get("idempotent_replay")
    assert len(store.data["tickets"]) == 1


def test_safety_beats_dedupe(agent, store):
    agent.handle_message("MSG-004")
    msg = agent.new_message("whatsapp", "+91-90000-00104", "Got an electric shock from the panel door, sparks again at the busbar")
    run = agent.handle_message(msg["id"])
    assert run["ticket_id"] != "T-1001" and store.ticket(run["ticket_id"])["priority"] == "P1"


def test_safety_advice_sent_before_any_price(agent, store):
    run = agent.handle_message("MSG-004")
    tools = [s.get("tool") for s in run["steps"] if s["type"] == "tool"]
    assert tools.index("send_message") < tools.index("build_quote")
    assert store.data["outbox"][-1]["purpose"] == "safety"
    assert store.data["events"][0]["type"] == "safety_alert"


def test_llm_cannot_remove_safety_flags(store):
    from servicepilot.agent import Agent

    def responder(system, user):
        if "intake analyst" in system:
            return json.dumps({"equipment_kind": "electrical_panel", "symptoms": ["smell"], "urgency": "normal",
                               "safety_flags": [], "out_of_scope": None, "info_sufficient": True, "summary": "panel smell"})
        raise AssertionError("unexpected")

    llm = fake_llm(lambda s, u: responder(s, u) if "intake analyst" in s else json.dumps({"code": "bogus"}))
    run = Agent(store, llm=llm).handle_message("MSG-004")
    t = store.ticket(run["ticket_id"])
    assert t["priority"] == "P1" and t["safety"] == "critical"


def test_step_budget_stops_runaway(agent, store, monkeypatch):
    from servicepilot import kb
    pol = dict(kb.firm()["policy"], max_agent_steps=3)
    monkeypatch.setitem(kb.firm(), "policy", pol)
    run = agent.handle_message("MSG-002")
    assert run["status"] == "stopped_step_budget" and run["tool_calls"] == 3
