import json

import httpx

from servicepilot import llm as llm_mod
from servicepilot.agent import Agent
from tests.conftest import fake_llm


def smart(system, user):
    if "intake analyst" in system:
        return json.dumps({"equipment_kind": "hvac", "symptoms": ["blowing hot air", "not chilling"], "urgency": "normal",
                           "safety_flags": [], "out_of_scope": None, "info_sufficient": True, "summary": "AC blowing hot air"})
    if "senior maintenance engineer" in system:
        return "```json\n" + json.dumps({"code": "hvac_gas_leak", "confidence": 0.74, "reason": "hot air and no cooling suggest refrigerant loss"}) + "\n```"
    if "warm, professional" in system:
        facts = json.loads(user)["facts"]
        return json.dumps({"body": f"Hello! We think it's a refrigerant leak. Estimate {facts.get('total', '')} incl. GST. Reply YES to book."})
    return json.dumps({})


def test_from_env_defaults_to_rules_and_never_crashes_without_key(monkeypatch):
    monkeypatch.delenv("SERVICEPILOT_LLM", raising=False)
    assert llm_mod.from_env().name == "rules"
    monkeypatch.setenv("SERVICEPILOT_LLM", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("SERVICEPILOT_LLM_API_KEY", raising=False)
    eng = llm_mod.from_env()
    assert eng.name == "rules" and "no API key" in eng.stats.last_error


def test_from_env_builds_groq_preset(monkeypatch):
    monkeypatch.setenv("SERVICEPILOT_LLM", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "x")
    eng = llm_mod.from_env()
    assert eng.live and eng.base_url == "https://api.groq.com/openai/v1" and eng.model == "openai/gpt-oss-20b"


def test_llm_path_improves_paraphrase_the_rules_miss(store):
    msg_text = "Aircon blowing hot air, not chilling the room at all since morning"
    # rules alone: no confident fault -> inspection visit
    a_rules = Agent(store)
    m = a_rules.new_message("email", "hello@cafemonsoon.example", msg_text)
    r = a_rules.handle_message(m["id"])
    assert store.ticket(r["ticket_id"])["fault_code"] is None
    # with the (mocked) LLM: grounded pick from the KB candidates
    llm = fake_llm(smart)
    a = Agent(store, llm=llm)
    m2 = a.new_message("email", "rao.home@example.com", "Our split AC: " + msg_text)
    r2 = a.handle_message(m2["id"])
    t = store.ticket(r2["ticket_id"])
    assert t["fault_code"] == "hvac_gas_leak" and t["confidence"] == 0.74
    diag = next(s for s in r2["steps"] if s.get("tool") == "diagnose_fault")
    assert diag["engine"] == "mock"
    appr = next(x for x in store.data["approvals"] if x["ticket_id"] == t["id"])
    q = store.find("quotes", t["quote_id"])
    assert f"₹{q['total']:,}" in appr["draft_message"]


def test_bad_llm_outputs_fall_back_to_rules(store):
    def bad(system, user):
        if "intake analyst" in system:
            return "sorry I cannot answer"  # not JSON
        if "senior maintenance engineer" in system:
            return json.dumps({"code": "made_up_fault"})
        return json.dumps({"body": "Estimate ₹99 only!"})  # amount not in the quote
    llm = fake_llm(bad)
    run = Agent(store, llm=llm).handle_message("MSG-003")
    steps = {s.get("tool"): s for s in run["steps"] if s["type"] == "tool"}
    assert steps["understand_request"]["engine"] == "rules" and "fallback" in steps["understand_request"]["result"]["note"]
    assert steps["diagnose_fault"]["result"]["top"]["code"] == "hvac_gas_leak"
    assert steps["draft_message"]["engine"] == "template"
    assert "₹99" not in store.data["approvals"][-1]["draft_message"]
    assert llm.stats.fallbacks >= 3


def test_rate_limit_is_retried_then_succeeds(store):
    state = {"n": 0}

    def flaky(system, user):
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(429, json={"error": "rate limited"})
        return smart(system, user)
    llm = fake_llm(flaky, retries=1)
    out = llm.complete_json("You are the intake analyst", "x")
    assert out["equipment_kind"] == "hvac" and llm.stats.calls == 2


def test_network_failure_never_breaks_a_run(store):
    def boom(request):
        raise httpx.ConnectError("offline")
    eng = llm_mod.OpenAICompatLLM(name="groq", base_url="http://x/v1", model="m", api_key="k", retries=0, transport=httpx.MockTransport(boom))
    run = Agent(store, llm=eng).handle_message("MSG-002")
    assert run["status"] == "completed" and store.ticket(run["ticket_id"])["fault_code"] == "motor_bearing_wear"
