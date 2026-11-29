def _approval_for(c, ticket_id):
    st = c.get("/api/state").json()
    return next(a for a in st["approvals"] if a["ticket_id"] == ticket_id and a["status"] == "pending")


def test_health_and_ui(client):
    h = client.get("/api/health").json()
    assert h["ok"] and h["engine"] == "rules" and not h["live_llm"]
    assert "ServicePilot" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


def test_full_job_lifecycle(client):
    runs = client.post("/api/inbox/process-all").json()["runs"]
    assert len(runs) == 10
    st = client.get("/api/state").json()
    t = next(x for x in st["tickets"] if x["customer"] == "Café Monsoon" and x["fault_code"] == "hvac_gas_leak")
    # 1. owner approves with a 5% discount -> quote re-priced, redrafted and sent
    a = _approval_for(client, t["id"])
    r = client.post(f"/api/approvals/{a['id']}", json={"decision": "approved", "discount_pct": 5})
    assert r.status_code == 200 and r.json()["status"] == "completed"
    st = client.get("/api/state").json()
    q = next(x for x in st["quotes"] if x["id"] == t["quote_id"])
    assert q["status"] == "sent" and q["discount_pct"] == 5 and q["total"] < a["total"]
    assert any(o["purpose"] == "quote" and o["ticket_id"] == t["id"] and f"₹{q['total']:,}" in o["body"] for o in st["outbox"])
    # 2. customer says yes -> booking confirmed
    r = client.post(f"/api/tickets/{t['id']}/customer-reply", json={"text": "Yes please go ahead"}).json()
    assert r["kind"] == "customer_reply:accept"
    st = client.get("/api/state").json()
    assert next(x for x in st["tickets"] if x["id"] == t["id"])["status"] == "scheduled"
    assert any(b["ticket"] == t["id"] and b["status"] == "confirmed" for b in st["bookings"])
    # 3. technician completes with an extra kg of gas -> invoice needs approval (variance flagged)
    r = client.post(f"/api/tickets/{t['id']}/complete", json={"hours": 3.5, "parts": [["REF-R32-KG", 3], ["LEAK-REPAIR", 1]]})
    assert r.status_code == 200
    a2 = _approval_for(client, t["id"])
    assert a2["kind"] == "invoice" and any("exceeds quote" in x for x in a2["reasons"])
    # 4. owner approves invoice -> issued, sent, feedback scheduled, memory updated
    client.post(f"/api/approvals/{a2['id']}", json={"decision": "approved"})
    st = client.get("/api/state").json()
    inv = next(x for x in st["invoices"] if x["ticket_id"] == t["id"])
    assert inv["status"] == "issued"
    cust = next(c for c in st["customers"] if c["name"] == "Café Monsoon")
    assert cust["history"][-1]["job"] == t["id"]
    s = client.get("/api/summary").json()
    assert s["revenue_invoiced"] == inv["total"] and s["brief"]
    # 5. two days later the follow-up engine asks for feedback and reminds unanswered quotes
    fu = client.post("/api/clock/advance", json={"hours": 48}).json()
    purposes = [x["result"].get("purpose") for x in fu["steps"] if x.get("tool") == "draft_message"]
    assert "feedback" in purposes and "followup_quote" in purposes
    assert any(x.get("tool") == "notify_owner" for x in fu["steps"])  # SLA breach alerts for untouched approvals


def test_clarify_then_customer_answers(client):
    client.post("/api/inbox/MSG-007/process")
    st = client.get("/api/state").json()
    assert next(m for m in st["inbox"] if m["id"] == "MSG-007")["status"] == "awaiting_info"
    r = client.post("/api/inbox/MSG-007/reply", json={"text": "It's our UPS in Kukatpally, beeping with E02 LOW BATT, battery 11.0V"}).json()
    assert r["ticket_id"] and "awaiting_quote_approval" in r["outcome"]


def test_reject_releases_slot(client):
    run = client.post("/api/inbox/MSG-006/process").json()
    a = _approval_for(client, run["ticket_id"])
    client.post(f"/api/approvals/{a['id']}", json={"decision": "rejected", "note": "re-scope"})
    st = client.get("/api/state").json()
    assert not any(b["ticket"] == run["ticket_id"] and b["status"] in ("held", "confirmed") for b in st["bookings"])


def test_new_message_validation_and_errors(client):
    assert client.post("/api/messages", json={"channel": "fax", "sender": "x@y.z", "body": "hi"}).status_code == 422
    assert client.post("/api/approvals/A-9999", json={"decision": "approved"}).status_code == 400
    assert client.get("/api/runs/RUN-9999").status_code == 404
    r = client.post("/api/messages", json={"channel": "email", "sender": "new@lead.example", "body": "Our CCTV NVR shows HDD ERROR and no recording"}).json()
    assert r["run"]["status"] == "completed"
    st = client.get("/api/state").json()
    assert any(c["id"].startswith("C-") and c["email"] == "new@lead.example" for c in st["customers"])


def test_state_persists_to_disk(client, tmp_path):
    client.post("/api/inbox/MSG-002/process")
    from servicepilot.state import Store
    again = Store(path=client.store.path)
    assert len(again.data["tickets"]) == 1
