"""The ServicePilot agent: plan -> act (tool) -> observe -> re-plan, with a full trace.

Control flow over money and safety is owned by a deterministic policy planner that
re-plans after every observation. The language model (when configured) contributes
understanding, diagnosis and drafting, each validated and with a rule fallback. This keeps
the agent auditable: every step, its reason, its inputs, its output and the engine that
produced it are recorded and shown in the UI.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

from . import kb
from .llm import LLMError, RuleEngine, record_fallback
from .state import Store
from .tools import Ctx, INSPECTION, _quote_lines, inr, run_tool

STEP = dict  # (tool, args, thought)


def _s(tool: str, thought: str, **args) -> STEP:
    return {"tool": tool, "args": args, "thought": thought}


class Planner:
    """Policy planner. ``initial`` gives the opening steps; ``replan`` reacts to each observation."""

    def initial(self, message_id: str) -> list[STEP]:
        return [
            _s("parse_intake", "Normalise the incoming message before anything else.", message_id=message_id),
            _s("lookup_customer", "Load who this is: equipment, AMC contract and past jobs change the answer."),
            _s("understand_request", "Classify equipment, urgency, safety and whether we can act on it."),
        ]

    def replan(self, ctx: Ctx, done: str, result: dict) -> tuple[list[STEP], str | None]:
        m = ctx.mem
        if done == "parse_intake":
            for st in ctx._plan:
                if st["tool"] == "lookup_customer":
                    st["args"] = {"sender": result["from"]}
            return [], None
        if done == "understand_request":
            u = result
            if u.get("out_of_scope"):
                return [_s("draft_message", f"Request is {u['out_of_scope']} work: outside our services, decline politely.", purpose="decline", area=u["out_of_scope"]),
                        _s("send_message", "A decline carries no price, so it can go without sign-off.")], "route: decline (out of scope)"
            if not u.get("info_sufficient"):
                return [_s("draft_message", "Not enough detail to diagnose or price: ask targeted questions.", purpose="clarify"),
                        _s("send_message", "Questions carry no price, safe to send.")], "route: clarify (insufficient information)"
            steps = []
            if not m.get("customer"):
                steps.append(_s("register_customer", "Unknown sender with a valid job: create a lead record.", sender=m["message"]["from"]))
            steps += [_s("extract_signals", "Pull readings and error codes from the sensor/log snippet."),
                      _s("diagnose_fault", "Rank likely faults against the knowledge base using symptoms + readings."),
                      _s("check_history", "Check memory for a repeat fault (rework) or an already-open ticket.")]
            return steps, "route: diagnose → quote → schedule"
        if done == "check_history":
            if result.get("duplicate_of"):
                m["ticket_id"] = result["duplicate_of"]
                return [_s("draft_message", "Same fault already has an open ticket: attach instead of duplicating.", purpose="attach", ticket=result["duplicate_of"]),
                        _s("send_message", "Acknowledgement only, safe to send.")], "route: attach to open ticket"
            return [_s("prioritise", "Set priority and SLA from safety, urgency and site criticality."),
                    _s("create_ticket", "Open the job ticket with diagnosis and checklist.")], None
        if done == "create_ticket":
            steps = []
            u = m["understanding"]
            t = ctx.store.ticket(m["ticket_id"])
            if t["safety"] == "critical":
                steps += [_s("draft_message", "Safety hazard: give isolation advice immediately, before any pricing.", purpose="safety", ticket=t["id"]),
                          _s("send_message", "Safety advice is never delayed for approval."),
                          _s("notify_owner", "Owner must know about a safety incident now.", event="safety_alert", ticket=t["id"], customer=t["customer"], flags=u["safety_flags"])]
            steps += [_s("build_quote", "Price the job from the price list."),
                      _s("find_slot", "Find a qualified technician within the SLA."),
                      _s("hold_slot", "Hold the slot so it is not double-booked."),
                      _s("policy_check", "Decide whether this quote needs the owner's sign-off.")]
            return steps, None
        if done == "policy_check":
            t = ctx.store.ticket(m["ticket_id"])
            q = ctx.store.find("quotes", t["quote_id"])
            facts = dict(purpose="quote", fault=t["fault_title"], total=inr(q["total"]), ticket=t["id"], slot=t["booking"], rework=bool(t["rework_of"]))
            if result["needs_approval"]:
                m["approval_reasons"] = result["reasons"]
                return [_s("draft_message", "Prepare the customer reply now so the owner approves the exact text.", **facts),
                        _s("request_approval", "Money decision outside policy: route to the owner (human-in-the-loop).", kind="quote", reasons=result["reasons"]),
                        _s("notify_owner", "Ping the owner that an approval is waiting.", event="approval_needed", ticket=t["id"], total=q["total"])], "route: owner approval required"
            return [_s("auto_approve", "Within policy: small job for an existing/AMC customer."),
                    _s("draft_message", "Write the quote reply.", **facts),
                    _s("send_message", "Approved quote: send it."),
                    _s("schedule_followup", "Remind the customer if they don't answer.", kind="quote_reminder", hours=kb.firm()["policy"]["followup_quote_hours"])], "route: auto-approved under policy"
        return [], None


class Agent:
    def __init__(self, store: Store, llm=None, webhook=None):
        self.store = store
        self.llm = llm or RuleEngine()
        self.webhook = webhook
        self.planner = Planner()

    # ------------------------------------------------------------------ core loop
    def _new_ctx(self) -> Ctx:
        ctx = Ctx(store=self.store, llm=self.llm, webhook=self.webhook)
        ctx._plan = []  # type: ignore[attr-defined]
        return ctx

    def _record(self, ctx: Ctx, **entry):
        entry["step"] = len(ctx.trace) + 1
        ctx.trace.append(entry)

    def _execute(self, ctx: Ctx, plan: list[STEP], kind: str, subject: str, replan: bool = True) -> dict:
        max_steps = kb.firm()["policy"]["max_agent_steps"]
        ctx._plan = plan  # type: ignore[attr-defined]
        self._record(ctx, type="plan", thought=f"Initial plan: {' → '.join(s['tool'] for s in plan)}")
        t_start = time.perf_counter()
        status, n_tools = "completed", 0
        while ctx._plan:
            if n_tools >= max_steps:
                self._record(ctx, type="guardrail", thought=f"Step budget of {max_steps} reached; stopping and flagging for the owner.")
                status = "stopped_step_budget"
                break
            st = ctx._plan.pop(0)
            try:
                result, ms = run_tool(ctx, st["tool"], st["args"])
                n_tools += 1
                self._record(ctx, type="tool", tool=st["tool"], args=_clean(st["args"]), thought=st["thought"],
                             result=_clean(result), ms=ms, engine=result.get("engine") if isinstance(result, dict) else None)
            except PermissionError as e:
                self._record(ctx, type="guardrail", tool=st["tool"], thought=str(e))
                status = "blocked_by_guardrail"
                continue
            except Exception as e:  # graceful failure: record, alert, stop this run
                self._record(ctx, type="error", tool=st["tool"], thought=f"{type(e).__name__}: {e}")
                status = "failed"
                self.store.event("agent_error", {"tool": st["tool"], "error": str(e), "subject": subject})
                break
            if replan:
                new, note = self.planner.replan(ctx, st["tool"], result)
                if new:
                    ctx._plan = new + ctx._plan
                if note or new:
                    self._record(ctx, type="plan", thought=(note + ": " if note else "Re-plan: ") + " → ".join(s["tool"] for s in new) if new else note)
        u = ctx.mem.get("understanding", {})
        if u.get("injection_flags"):
            self._record(ctx, type="guardrail", thought="Message contained instructions aimed at the agent (e.g. discount demands). Treated as data; no policy changed.")
        run = {
            "id": self.store.next_id("run", "RUN"), "kind": kind, "subject": subject, "status": status,
            "at": self.store.now.isoformat(), "ticket_id": ctx.mem.get("ticket_id"), "steps": ctx.trace,
            "tool_calls": n_tools, "ms": round((time.perf_counter() - t_start) * 1000, 1),
            "engine": self.llm.name, "model": getattr(self.llm, "model", ""),
            "outcome": self._outcome(ctx),
        }
        self.store.data["runs"].append(run)
        if run["ticket_id"]:
            t = self.store.find("tickets", run["ticket_id"])
            if t is not None:
                t.setdefault("runs", []).append(run["id"])
        self.store.save()
        return run

    def _outcome(self, ctx: Ctx) -> str:
        m = ctx.mem
        tid = m.get("ticket_id")
        if tid:
            t = self.store.find("tickets", tid)
            return f"{tid}: {t['status']}" if t else tid
        d = m.get("draft", {})
        return {"decline": "declined (out of scope)", "clarify": "asked customer for details"}.get(d.get("purpose"), "done")

    # ------------------------------------------------------------------ entry points
    def handle_message(self, message_id: str) -> dict:
        msg = self.store.find("inbox", message_id)
        if msg is None:
            raise KeyError(message_id)
        prev = self.store.data["processed"].get(message_id)
        if prev and msg.get("status") != "customer_replied":
            return {**self.store.find("runs", prev), "idempotent_replay": True}
        ctx = self._new_ctx()
        run = self._execute(ctx, self.planner.initial(message_id), "intake", message_id)
        self.store.data["processed"][message_id] = run["id"]
        purpose = ctx.mem.get("draft", {}).get("purpose")
        msg["status"] = "awaiting_info" if purpose == "clarify" else ("declined" if purpose == "decline" else "handled")
        msg["run_id"] = run["id"]
        self.store.save()
        return run

    def add_customer_info(self, message_id: str, text: str) -> dict:
        """Customer answered our clarifying questions: merge and re-run the agent."""
        msg = self.store.find("inbox", message_id)
        msg["body"] = msg["body"] + "\n\n[Customer reply] " + text
        msg["status"] = "customer_replied"
        return self.handle_message(message_id)

    def new_message(self, channel: str, sender: str, body: str, subject: str = "") -> dict:
        mid = f"MSG-{len(self.store.data['inbox']) + 1:03d}"
        while self.store.find("inbox", mid):
            mid = mid + "x"
        msg = {"id": mid, "channel": channel, "from": sender, "subject": subject, "body": body}
        self.store.data["inbox"].append(msg)
        self.store.save()
        return msg

    # ------------------------------------------------------------------ human in the loop
    def decide(self, approval_id: str, decision: str, discount_pct: float = 0, note: str = "", message: str | None = None) -> dict:
        a = self.store.find("approvals", approval_id)
        if a is None or a["status"] != "pending":
            raise ValueError("approval not found or already decided")
        pol = kb.firm()["policy"]
        discount_pct = float(discount_pct or 0)
        if discount_pct < 0 or discount_pct > pol["max_discount_pct"]:
            raise ValueError(f"discount must be between 0 and {pol['max_discount_pct']}%")
        t = self.store.ticket(a["ticket_id"])
        cust = self.store.find("customers", t["customer_id"])
        ctx = self._new_ctx()
        ctx.mem.update(customer=cust, ticket_id=t["id"], message=self.store.find("inbox", t["message_id"]))
        a.update(status=decision, decided=self.store.now.isoformat(), note=note, discount_pct=discount_pct)
        plan: list[STEP] = []
        if a["kind"] == "quote":
            q = self.store.find("quotes", a["ref"])
            if decision == "approved":
                if discount_pct:
                    fault = kb.fault_by_code(t["fault_code"]) if t["fault_code"] else INSPECTION
                    q.update(_quote_lines(fault, t["priority"], cust["amc"], bool(t["rework_of"]), discount_pct))
                q.update(status="approved", approved_by="owner")
                ctx.mem["quote_id"] = q["id"]
                facts = dict(purpose="quote", fault=t["fault_title"], total=inr(q["total"]), ticket=t["id"], slot=t["booking"], rework=bool(t["rework_of"]))
                if message:
                    ctx.mem["draft"] = {"purpose": "quote", "body": message}
                    plan.append(_s("send_message", "Owner approved and edited the text: send exactly that.", purpose="quote", body=message))
                elif discount_pct or not a.get("draft_message"):
                    plan += [_s("draft_message", "Amount changed at approval: redraft with the approved total.", **facts), _s("send_message", "Send the approved quote.")]
                else:
                    plan.append(_s("send_message", "Owner approved: send the pre-drafted quote.", purpose="quote", body=a["draft_message"]))
                plan.append(_s("schedule_followup", "Remind if no answer.", kind="quote_reminder", hours=pol["followup_quote_hours"]))
                plan.append(_s("notify_owner", "Log the decision for automations.", event="quote_approved", ticket=t["id"], total=q["total"]))
            else:
                q["status"] = "rejected"
                t["status"] = "quote_rejected"
                self._release(t)
                plan.append(_s("notify_owner", "Owner rejected: release slot, owner to re-scope.", event="quote_rejected", ticket=t["id"], note=note))
        else:
            inv = self.store.find("invoices", a["ref"])
            if decision == "approved":
                inv.update(status="approved", approved_by="owner")
                ctx.mem["invoice_id"] = inv["id"]
                plan += [_s("draft_message", "Write the invoice message.", purpose="invoice", ticket=t["id"], invoice=inv["id"], total=inr(inv["total"])),
                         _s("send_message", "Approved invoice: send it.", purpose="invoice"),
                         _s("schedule_followup", "Ask for feedback after the visit.", kind="feedback", hours=pol["followup_feedback_hours"]),
                         _s("notify_owner", "Revenue event for automations.", event="invoice_issued", ticket=t["id"], total=inv["total"])]
            else:
                inv["status"] = "rejected"
                t["status"] = "invoice_rejected"
                plan.append(_s("notify_owner", "Owner rejected the invoice: technician to correct.", event="invoice_rejected", ticket=t["id"], note=note))
        run = self._execute(ctx, plan, f"approval:{decision}", approval_id, replan=False)
        if a["kind"] == "invoice" and decision == "approved":
            inv = self.store.find("invoices", a["ref"])
            inv["status"] = "issued"
            t["status"] = "invoiced"
            cust["history"].append({"job": t["id"], "date": self.store.now.date().isoformat(), "summary": t["fault_title"],
                                    "fault": t["fault_code"], "amount": inv["total"]})  # memory write
            self.store.save()
        t["timeline"].append({"at": self.store.now.isoformat(), "what": f"owner {decision} {a['kind']} {a['ref']}" + (f" ({discount_pct:g}% discount)" if discount_pct else "")})
        self.store.save()
        return run

    def _release(self, t: dict) -> None:
        for b in self.store.data["bookings"]:
            if b["ticket"] == t["id"] and b["status"] in ("held", "confirmed"):
                b["status"] = "released"

    def customer_reply(self, ticket_id: str, text: str) -> dict:
        t = self.store.ticket(ticket_id)
        cust = self.store.find("customers", t["customer_id"])
        intent, engine = classify_reply(text, self.llm)
        ctx = self._new_ctx()
        ctx.mem.update(customer=cust, ticket_id=t["id"], message=self.store.find("inbox", t["message_id"]))
        self._record(ctx, type="tool", tool="classify_reply", args={"text": text[:200]}, thought="Understand the customer's answer.",
                     result={"intent": intent}, ms=0.0, engine=engine)
        plan: list[STEP] = []
        if intent == "accept" and t["status"] == "quote_sent":
            for b in self.store.data["bookings"]:
                if b["ticket"] == t["id"] and b["status"] == "held":
                    b["status"] = "confirmed"
            t["status"] = "scheduled"
            for f in self.store.data["followups"]:
                if f["ticket_id"] == t["id"] and f["kind"] == "quote_reminder" and f["status"] == "scheduled":
                    f["status"] = "cancelled"
            bk = t["booking"] or {}
            plan += [_s("draft_message", "Confirm the visit.", purpose="confirm", ticket=t["id"], tech=bk.get("tech", "our technician"), date=bk.get("date", ""), slot=bk.get("slot", "")),
                     _s("send_message", "Confirmation carries no new price.", purpose="confirm"),
                     _s("notify_owner", "Job booked.", event="job_scheduled", ticket=t["id"], tech=bk.get("tech_id"), date=bk.get("date"), slot=bk.get("slot"))]
        elif intent == "decline":
            t["status"] = "declined"
            self._release(t)
            plan += [_s("draft_message", "Acknowledge and release the slot.", purpose="declined_ack", ticket=t["id"]), _s("send_message", "No price involved.", purpose="declined_ack")]
        elif intent == "reschedule":
            plan += [_s("draft_message", "Ask for preferred times.", purpose="reschedule", ticket=t["id"]), _s("send_message", "No price involved.", purpose="reschedule")]
        else:
            plan += [_s("notify_owner", "Unclear reply: hand to the owner rather than guess.", event="needs_human", ticket=t["id"], text=text[:200])]
        t["timeline"].append({"at": self.store.now.isoformat(), "what": f"customer replied ({intent}): {text[:80]}"})
        return self._execute(ctx, plan, f"customer_reply:{intent}", ticket_id, replan=False)

    def complete_job(self, ticket_id: str, hours: float, parts: list | None = None, notes: str = "") -> dict:
        t = self.store.ticket(ticket_id)
        if t["status"] not in ("scheduled", "quote_sent"):
            raise ValueError(f"ticket {ticket_id} is {t['status']}; it must be scheduled to complete")
        cust = self.store.find("customers", t["customer_id"])
        q = self.store.find("quotes", t["quote_id"])
        fault = dict(kb.fault_by_code(t["fault_code"]) if t["fault_code"] else INSPECTION)
        fault["hours"] = float(hours)
        if parts is not None:
            pl = kb.price_list()["parts"]
            bad = [p[0] for p in parts if p[0] not in pl]
            if bad:
                raise ValueError(f"unknown part codes {bad}")
            fault["parts"] = [[p[0], float(p[1])] for p in parts]
        calc = _quote_lines(fault, t["priority"], cust["amc"], bool(t["rework_of"]), q.get("discount_pct", 0))
        iid = self.store.next_id("invoice", "INV")
        inv = {"id": iid, "ticket_id": t["id"], "customer_id": cust["id"], "status": "draft", "created": self.store.now.isoformat(),
               "notes": notes, "quote_total": q["total"], **calc}
        self.store.data["invoices"].append(inv)
        t.update(invoice_id=iid, status="completed", completed=self.store.now.isoformat())
        for b in self.store.data["bookings"]:
            if b["ticket"] == t["id"] and b["status"] in ("held", "confirmed"):
                b["status"] = "done"
        reasons = ["invoices always need owner sign-off"]
        var = (inv["total"] - q["total"]) / q["total"] * 100 if q["total"] else 0
        if var > 10:
            reasons.append(f"invoice exceeds quote by {var:.0f}%")
        ctx = self._new_ctx()
        ctx.mem.update(customer=cust, ticket_id=t["id"], invoice_id=iid, message=self.store.find("inbox", t["message_id"]))
        self._record(ctx, type="tool", tool="generate_invoice", args={"hours": hours, "parts": parts}, thought="Price actual work from the job sheet.",
                     result={"invoice_id": iid, "total": inv["total"], "quote_total": q["total"], "variance_pct": round(var, 1)}, ms=0.0, engine="rules")
        plan = [_s("request_approval", "Invoices always go to the owner.", kind="invoice", reasons=reasons)]
        t["timeline"].append({"at": self.store.now.isoformat(), "what": f"technician completed job ({hours} h). {notes}"[:160]})
        return self._execute(ctx, plan, "job_completed", ticket_id, replan=False)

    # ------------------------------------------------------------------ follow-ups & summary
    def run_followups(self) -> dict:
        ctx = self._new_ctx()
        plan: list[STEP] = []
        now = self.store.now
        for f in self.store.data["followups"]:
            if f["status"] != "scheduled" or datetime.fromisoformat(f["due"]) > now:
                continue
            t = self.store.ticket(f["ticket_id"])
            cust = self.store.find("customers", t["customer_id"])
            f["status"] = "done"
            if f["kind"] == "quote_reminder" and t["status"] == "quote_sent":
                q = self.store.find("quotes", t["quote_id"])
                ctx.mem.update(customer=cust, ticket_id=t["id"], message=self.store.find("inbox", t["message_id"]))
                plan += [_s("draft_message", f"Quote {q['id']} unanswered for {kb.firm()['policy']['followup_quote_hours']} h: remind.", purpose="followup_quote", ticket=t["id"], total=inr(q["total"])),
                         _s("send_message", "Reminder of an already-approved quote.", purpose="followup_quote", ticket_id=t["id"])]
                # run immediately so mem matches this ticket
                self._run_inline(ctx, plan); plan = []
            elif f["kind"] == "feedback":
                ctx.mem.update(customer=cust, ticket_id=t["id"], message=self.store.find("inbox", t["message_id"]))
                self._run_inline(ctx, [_s("draft_message", "Ask for a rating after the visit.", purpose="feedback", ticket=t["id"]),
                                       _s("send_message", "Feedback request.", purpose="feedback", ticket_id=t["id"])])
            else:
                f["status"] = "skipped"
        for t in self.store.data["tickets"]:
            if t["status"] in ("new", "awaiting_quote_approval", "quote_sent", "scheduled") and t.get("sla_due") and datetime.fromisoformat(t["sla_due"]) < now and not t.get("sla_alerted"):
                t["sla_alerted"] = True
                self._run_inline(ctx, [_s("notify_owner", f"{t['id']} passed its {t['priority']} SLA without completion.", event="sla_breach", ticket=t["id"], priority=t["priority"])])
        if not ctx.trace:
            self._record(ctx, type="plan", thought="No follow-ups due.")
        run = {"id": self.store.next_id("run", "RUN"), "kind": "followups", "subject": now.isoformat(), "status": "completed",
               "at": now.isoformat(), "ticket_id": None, "steps": ctx.trace, "tool_calls": sum(1 for s in ctx.trace if s["type"] == "tool"),
               "ms": 0.0, "engine": self.llm.name, "model": getattr(self.llm, "model", ""), "outcome": f"{sum(1 for s in ctx.trace if s.get('tool') == 'send_message')} messages, {sum(1 for s in ctx.trace if s.get('tool') == 'notify_owner')} alerts"}
        self.store.data["runs"].append(run)
        self.store.save()
        return run

    def _run_inline(self, ctx: Ctx, plan: list[STEP]) -> None:
        for st in plan:
            try:
                result, ms = run_tool(ctx, st["tool"], st["args"])
                self._record(ctx, type="tool", tool=st["tool"], args=_clean(st["args"]), thought=st["thought"], result=_clean(result), ms=ms, engine=result.get("engine"))
            except PermissionError as e:
                self._record(ctx, type="guardrail", tool=st["tool"], thought=str(e))

    def owner_summary(self) -> dict:
        d, now = self.store.data, self.store.now
        today = now.date().isoformat()
        tickets = d["tickets"]
        by_status: dict[str, int] = {}
        for t in tickets:
            by_status[t["status"]] = by_status.get(t["status"], 0) + 1
        issued = [i for i in d["invoices"] if i["status"] == "issued"]
        pipeline = [q for q in d["quotes"] if q["status"] in ("sent", "approved", "pending_approval")]
        util = []
        for tech in d["technicians"]:
            n = sum(1 for b in d["bookings"] if b["tech_id"] == tech["id"] and b["date"] == today and b["status"] in ("held", "confirmed", "done"))
            util.append({"tech": tech["name"], "booked_slots": n, "utilisation_pct": round(100 * n / len(kb.firm()["slots"]))})
        sla_risk = [t["id"] for t in tickets if t["status"] not in ("invoiced", "closed", "declined", "completed") and t.get("sla_due") and datetime.fromisoformat(t["sla_due"]) < now + timedelta(hours=2)]
        runs = [r for r in d["runs"]]
        facts = {
            "date": today, "requests_received": len(d["inbox"]),
            "requests_handled": sum(1 for m in d["inbox"] if m.get("status")),
            "tickets": len(tickets), "by_status": by_status,
            "pending_approvals": sum(1 for a in d["approvals"] if a["status"] == "pending"),
            "revenue_invoiced": sum(i["total"] for i in issued), "quote_pipeline": sum(q["total"] for q in pipeline),
            "safety_incidents": sum(1 for t in tickets if t["safety"] == "critical"),
            "sla_risk": sla_risk, "technicians": util,
            "messages_sent": len(d["outbox"]), "agent_runs": len(runs),
            "avg_tool_calls_per_run": round(sum(r["tool_calls"] for r in runs) / len(runs), 1) if runs else 0,
            "llm": {"engine": self.llm.name, "model": getattr(self.llm, "model", ""), **self.llm.stats.as_dict()},
        }
        narrative, engine = _summary_template(facts), "template"
        if self.llm.live:
            try:
                out = self.llm.complete_json("You are the operations agent of a small maintenance firm. Write a 3-sentence end-of-day brief for the owner using ONLY these numbers. JSON {\"brief\": str}.",
                                             str({k: v for k, v in facts.items() if k != "llm"}), max_tokens=220)
                txt = str(out.get("brief", "")).strip()
                nums = set(re.findall(r"\d[\d,]*", txt))
                allowed = set(re.findall(r"\d[\d,]*", str(facts))) | {f"{facts['revenue_invoiced']:,}", f"{facts['quote_pipeline']:,}"}
                if txt and nums <= allowed:
                    narrative, engine = txt, self.llm.name
                else:
                    record_fallback(self.llm, "brief contained numbers not in the facts")
            except LLMError as e:
                record_fallback(self.llm, e)
        return {**facts, "brief": narrative, "brief_engine": engine}


def _summary_template(f: dict) -> str:
    parts = [f"{f['requests_handled']} of {f['requests_received']} requests handled; {f['tickets']} tickets open or in progress."]
    parts.append(f"Invoiced today {inr(f['revenue_invoiced'])}; {inr(f['quote_pipeline'])} in quotes awaiting the customer or you.")
    tail = []
    if f["pending_approvals"]:
        tail.append(f"{f['pending_approvals']} approval(s) need you")
    if f["safety_incidents"]:
        tail.append(f"{f['safety_incidents']} safety incident(s) dispatched as P1")
    if f["sla_risk"]:
        tail.append(f"SLA risk: {', '.join(f['sla_risk'])}")
    parts.append(("; ".join(tail) + ".") if tail else "No approvals or SLA risks pending.")
    return " ".join(parts)


ACCEPT = re.compile(r"\b(yes|ok|okay|confirm(ed)?|go ahead|sure|done|haan|ha|fine|proceed|book it)\b", re.I)
DECLINE = re.compile(r"\b(no|cancel|not needed|don't|dont|too (costly|expensive)|nahi|later not)\b", re.I)
RESCHED = re.compile(r"\b(reschedule|another (time|day)|tomorrow|evening|change (the )?(time|slot)|not available|busy)\b", re.I)


def classify_reply(text: str, llm=None) -> tuple[str, str]:
    if RESCHED.search(text):
        rule = "reschedule"
    elif DECLINE.search(text):
        rule = "decline"
    elif ACCEPT.search(text):
        rule = "accept"
    else:
        rule = "unclear"
    if llm is not None and llm.live:
        try:
            out = llm.complete_json("Classify the customer's reply to a service quote. JSON {\"intent\": accept|decline|reschedule|unclear}.", text[:500], max_tokens=40)
            if out.get("intent") in ("accept", "decline", "reschedule", "unclear"):
                return out["intent"], llm.name
            record_fallback(llm, f"invalid intent {out.get('intent')!r}")
        except LLMError as e:
            record_fallback(llm, e)
    return rule, "rules"


def _clean(obj, depth: int = 0):
    """Trim large values for the trace."""
    if isinstance(obj, dict):
        return {k: _clean(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v, depth + 1) for v in obj[:8]]
    if isinstance(obj, str) and len(obj) > 600:
        return obj[:600] + "…"
    return obj
