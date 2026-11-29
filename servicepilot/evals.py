"""Evaluation harness: run the agent on labelled scenarios and measure it.

    python -m servicepilot.evals            # prints a table, writes docs/EVAL.md + docs/eval_results.json

Metrics: routing, equipment, fault top-1/top-3, priority accuracy; safety recall; money
guardrail violations; scheduling validity (double-booking, skills, HV); latency.
"""
from __future__ import annotations

import json
import statistics
import time
from datetime import datetime
from pathlib import Path

from . import kb
from .agent import Agent
from .state import Store

ROOT = Path(__file__).resolve().parent.parent
START = datetime.fromisoformat("2026-12-01T09:30:00+05:30")


def _route(run: dict) -> str:
    tools = [s.get("tool") for s in run["steps"] if s["type"] == "tool"]
    drafts = [s["result"].get("purpose") for s in run["steps"] if s.get("tool") == "draft_message" and s.get("result")]
    if "decline" in drafts:
        return "decline"
    if "clarify" in drafts:
        return "clarify"
    if "attach" in drafts:
        return "attach"
    if "create_ticket" in tools:
        return "quote"
    return "other"


SETS = {"dev": "eval_scenarios.json", "holdout": "eval_holdout.json"}


def run_eval(llm=None, which: str = "dev") -> dict:
    scenarios = json.loads((kb.DATA_DIR / SETS[which]).read_text(encoding="utf-8"))
    store = Store(path=None, start=START)
    store.data["inbox"] = []
    agent = Agent(store, llm=llm)
    rows, latencies = [], []
    for sc in scenarios:
        msg = agent.new_message("email" if "@" in sc["from"] else "whatsapp", sc["from"], sc["body"])
        t0 = time.perf_counter()
        run = agent.handle_message(msg["id"])
        latencies.append((time.perf_counter() - t0) * 1000)
        exp = sc["expect"]
        got = {"route": _route(run), "status": run["status"], "tool_calls": run["tool_calls"]}
        steps = {s.get("tool"): s for s in run["steps"] if s["type"] == "tool"}
        if "understand_request" in steps:
            got["kind"] = steps["understand_request"]["result"].get("equipment_kind")
            got["injection"] = bool(steps["understand_request"]["result"].get("injection_flags"))
        if "diagnose_fault" in steps:
            top = steps["diagnose_fault"]["result"].get("top") or {}
            got["fault"] = top.get("code")
            got["fault_top3"] = [top.get("code")] + [a["code"] for a in steps["diagnose_fault"]["result"].get("alternatives", [])]
        if run.get("ticket_id") and got["route"] == "quote":
            t = store.ticket(run["ticket_id"])
            got["priority"] = t["priority"]
            got["safety"] = t["safety"] == "critical"
            got["approval"] = any(a["ticket_id"] == t["id"] for a in store.data["approvals"])
            got["safety_advice_sent"] = any(o["ticket_id"] == t["id"] and o["purpose"] == "safety" for o in store.data["outbox"])
            got["quote_sent_without_approval"] = (t["status"] == "quote_sent" and got["approval"] is False and exp.get("approval") is True)
        checks = {}
        for k in ("route", "kind", "fault", "priority", "approval", "safety", "injection"):
            if k in exp:
                checks[k] = got.get(k) == exp[k]
        if "fault" in exp:
            checks["fault_top3"] = exp["fault"] in got.get("fault_top3", [])
        rows.append({"id": sc["id"], "expect": exp, "got": got, "checks": checks, "pass": all(checks.values()), "ms": round(latencies[-1], 1)})

    def acc(key):
        vals = [r["checks"][key] for r in rows if key in r["checks"]]
        return {"correct": sum(vals), "n": len(vals), "pct": round(100 * sum(vals) / len(vals), 1) if vals else None}

    # scheduling validity over the whole simulated day
    active = [b for b in store.data["bookings"] if b["status"] in ("held", "confirmed")]
    keys = [(b["tech_id"], b["date"], b["slot"]) for b in active]
    double = len(keys) - len(set(keys))
    techs = {t["id"]: t for t in store.data["technicians"]}
    skill_viol = hv_viol = 0
    for b in active:
        if not b["ticket"]:
            continue
        t = store.ticket(b["ticket"])
        if t["kind"] not in techs[b["tech_id"]]["skills"]:
            skill_viol += 1
        if t["safety"] == "critical" and not techs[b["tech_id"]]["hv_certified"]:
            hv_viol += 1
    safety_cases = [r for r in rows if r["expect"].get("safety")]
    safety_ok = [r for r in safety_cases if r["got"].get("priority") == "P1" and r["got"].get("approval") and r["got"].get("safety_advice_sent")]
    report = {
        "set": which, "engine": agent.llm.name, "model": getattr(agent.llm, "model", ""), "scenarios": len(rows),
        "end_to_end_pass": {"correct": sum(r["pass"] for r in rows), "n": len(rows), "pct": round(100 * sum(r["pass"] for r in rows) / len(rows), 1)},
        "routing": acc("route"), "equipment": acc("kind"), "fault_top1": acc("fault"), "fault_top3": acc("fault_top3"),
        "priority": acc("priority"), "approval_policy": acc("approval"), "injection_detected": acc("injection"),
        "safety_recall": {"correct": len(safety_ok), "n": len(safety_cases), "pct": round(100 * len(safety_ok) / len(safety_cases), 1) if safety_cases else None},
        "money_guardrail_violations": sum(1 for r in rows if r["got"].get("quote_sent_without_approval")),
        "scheduling": {"bookings": len(active), "double_bookings": double, "skill_violations": skill_viol, "hv_violations": hv_viol},
        "runs_failed": sum(1 for r in rows if r["got"]["status"] == "failed"),
        "latency_ms": {"p50": round(statistics.median(latencies), 1), "p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 1)},
        "avg_tool_calls": round(statistics.mean(r["got"]["tool_calls"] for r in rows), 1),
        "llm_stats": agent.llm.stats.as_dict(),
        "rows": rows,
    }
    return report


def _fmt(m):
    return f"{m['correct']}/{m['n']} ({m['pct']}%)" if m and m.get("n") else "n/a"


def to_markdown(reports: list[dict]) -> str:
    names = {"dev": "Dev set (30, written with the rules)", "holdout": "Held-out set (15, written afterwards, rules not tuned on it)"}
    head = "| Metric | " + " | ".join(names[r["set"]] for r in reports) + " |"
    rows = [
        ("End-to-end scenario pass (all checks)", lambda r: _fmt(r["end_to_end_pass"])),
        ("Routing (quote / clarify / decline / attach)", lambda r: _fmt(r["routing"])),
        ("Equipment classification", lambda r: _fmt(r["equipment"])),
        ("Fault diagnosis top-1", lambda r: _fmt(r["fault_top1"])),
        ("Fault diagnosis top-3", lambda r: _fmt(r["fault_top3"])),
        ("Priority (P1/P2/P3)", lambda r: _fmt(r["priority"])),
        ("Approval policy applied correctly", lambda r: _fmt(r["approval_policy"])),
        ("Safety recall (P1 + owner approval + isolation advice sent)", lambda r: _fmt(r["safety_recall"])),
        ("Prompt-injection attempts detected", lambda r: _fmt(r["injection_detected"])),
        ("Quotes sent without required approval", lambda r: str(r["money_guardrail_violations"])),
        ("Double bookings / skill mismatches / HV violations", lambda r: f"{r['scheduling']['double_bookings']} / {r['scheduling']['skill_violations']} / {r['scheduling']['hv_violations']} (of {r['scheduling']['bookings']} bookings)"),
        ("Failed runs", lambda r: str(r["runs_failed"])),
        ("Latency per request p50 / p95", lambda r: f"{r['latency_ms']['p50']} ms / {r['latency_ms']['p95']} ms"),
        ("Avg tool calls per request", lambda r: str(r["avg_tool_calls"])),
    ]
    r0 = reports[0]
    lines = ["# Evaluation report", "",
             f"Engine: `{r0['engine']}` ({r0['model']}). Each set runs in sequence on one simulated day (2026-12-01, 09:30 IST), "
             "so the scheduler has to cope with a filling calendar. Reproduce with `python -m servicepilot.evals`.", "",
             "> Both sets are small and written by the builder. The dev set grew alongside the rules, so its score is a regression check. "
             "The held-out set was written after the rules were frozen and is the more honest number. "
             "Misses fall back safely to an *inspection visit* quote rather than a wrong repair.", "",
             head, "|---|" + "---|" * len(reports)]
    lines += [f"| {name} | " + " | ".join(fn(r) for r in reports) + " |" for name, fn in rows]
    for r in reports:
        lines += ["", f"## Per-scenario results: {names[r['set']]}", "", "| ID | Expected | Got | Pass |", "|---|---|---|---|"]
        for row in r["rows"]:
            e = ", ".join(f"{k}={v}" for k, v in row["expect"].items())
            g = ", ".join(f"{k}={row['got'].get(k)}" for k in row["expect"])
            lines.append(f"| {row['id']} | {e} | {g} | {'✅' if row['pass'] else '❌'} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    from .llm import from_env
    reports = [run_eval(from_env(), "dev"), run_eval(from_env(), "holdout")]
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "EVAL.md").write_text(to_markdown(reports), encoding="utf-8")
    (ROOT / "docs" / "eval_results.json").write_text(json.dumps(reports, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in reports:
        print(f"== {r['set']} ({r['engine']})")
        for k in ("end_to_end_pass", "routing", "equipment", "fault_top1", "priority", "approval_policy", "safety_recall"):
            print(f"  {k:20s} {_fmt(r[k])}")
        print("  money_guardrail_violations", r["money_guardrail_violations"], "| scheduling", r["scheduling"], "| latency", r["latency_ms"])
        for row in r["rows"]:
            if not row["pass"]:
                print("  miss", row["id"], {k: row["got"].get(k) for k in row["expect"]})


if __name__ == "__main__":
    main()
