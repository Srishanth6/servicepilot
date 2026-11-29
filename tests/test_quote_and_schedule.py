from servicepilot import kb
from servicepilot.tools import _quote_lines


def test_quote_math_matches_price_list():
    f = kb.fault_by_code("hvac_dirty_filter")
    q = _quote_lines(f, "P3", amc=False, rework=False)
    # 499 call-out + 1 h x 650 + 450 filter = 1599; GST 18% = 287.82 -> 1887
    assert q["subtotal"] == 1599 and q["gst"] == 287.82 and q["total"] == 1887


def test_amc_emergency_and_rework_rules():
    f = kb.fault_by_code("panel_hotspot")
    normal = _quote_lines(f, "P3", amc=False, rework=False)
    emerg = _quote_lines(f, "P1", amc=True, rework=False)
    assert emerg["lines"][0]["unit"] == 499 * 1.5 and emerg["lines"][1]["unit"] == 650 * 1.5
    assert emerg["amc_discount"] == round(emerg["lines"][1]["amount"] * 0.10, 2)
    rw = _quote_lines(f, "P3", amc=False, rework=True)
    assert rw["lines"][1]["amount"] == 0 and rw["total"] < normal["total"]


def test_all_bookings_valid_after_full_inbox(agent, store):
    for m in list(store.data["inbox"]):
        agent.handle_message(m["id"])
    active = [b for b in store.data["bookings"] if b["status"] in ("held", "confirmed")]
    keys = [(b["tech_id"], b["date"], b["slot"]) for b in active]
    assert len(keys) == len(set(keys)), "double booking"
    techs = {t["id"]: t for t in store.data["technicians"]}
    for b in active:
        if b["ticket"]:
            t = store.ticket(b["ticket"])
            assert t["kind"] in techs[b["tech_id"]]["skills"]
            if t["safety"] == "critical":
                assert techs[b["tech_id"]]["hv_certified"]


def test_p1_safety_job_bumps_held_lower_priority_slot(agent, store):
    agent.handle_message("MSG-002")  # pump job holds Ravi 11:00 (P2)
    run = agent.handle_message("MSG-004")  # sparks in LT panel: needs HV-certified Ravi inside 4 h
    hold = next(s for s in run["steps"] if s.get("tool") == "hold_slot")["result"]
    assert hold["held"] and hold["tech_id"] == "T1" and hold["slot"] == "11:00"
    assert hold["rebooked"]["ticket"] == "T-1001"
    pump = store.ticket("T-1001")
    assert pump["booking"] and (pump["booking"]["tech_id"], pump["booking"]["slot"]) != ("T1", "11:00")
    assert store.ticket("T-1002")["priority"] == "P1"
