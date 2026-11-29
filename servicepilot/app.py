"""FastAPI app: JSON API + a single-page, mobile-friendly operations console."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, kb
from . import llm as llm_mod
from . import webhook as webhook_mod
from .agent import Agent
from .state import Store

STATIC = Path(__file__).parent / "static"


class NewMessage(BaseModel):
    channel: str = Field("whatsapp", pattern="^(email|whatsapp|sms)$")
    sender: str = Field(..., min_length=3, max_length=120)
    subject: str = Field("", max_length=200)
    body: str = Field(..., min_length=1, max_length=4000)
    run: bool = True


class Decision(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    discount_pct: float = 0
    note: str = Field("", max_length=300)
    message: str | None = Field(None, max_length=1500)


class Reply(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)


class Completion(BaseModel):
    hours: float = Field(..., gt=0, le=24)
    parts: list[tuple[str, float]] | None = None
    notes: str = Field("", max_length=500)


class Advance(BaseModel):
    hours: float = Field(..., gt=0, le=24 * 7)


def create_app(store: Store | None = None, llm=None, webhook=None) -> FastAPI:
    if store is None:
        store = Store(os.getenv("SERVICEPILOT_STATE", str(Path.cwd() / "var" / "state.json")))
    engine = llm if llm is not None else llm_mod.from_env()
    hook = webhook if webhook is not None else webhook_mod.from_env()
    agent = Agent(store, llm=engine, webhook=hook)
    app = FastAPI(title="ServicePilot", version=__version__,
                  description="AI operations agent for a small equipment & electrical maintenance firm.")
    app.state.agent = agent

    def _wrap(fn, *a, **k):
        try:
            with store.lock:
                return fn(*a, **k)
        except KeyError as e:
            raise HTTPException(404, f"not found: {e}")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__, "engine": engine.name, "model": getattr(engine, "model", ""),
                "live_llm": engine.live, "llm_note": engine.stats.last_error, "webhook": bool(hook),
                "clock": store.data["clock"], "firm": kb.firm()["name"]}

    @app.get("/api/state")
    def state():
        d = store.data
        return {k: d[k] for k in ("clock", "inbox", "tickets", "quotes", "invoices", "approvals", "outbox", "followups", "bookings", "technicians", "customers", "events")} | {
            "runs": [{k: r[k] for k in ("id", "kind", "subject", "status", "at", "ticket_id", "tool_calls", "ms", "engine", "outcome")} for r in d["runs"]]}

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        r = store.find("runs", run_id)
        if not r:
            raise HTTPException(404, "run not found")
        return r

    @app.post("/api/messages")
    def new_message(m: NewMessage):
        msg = _wrap(agent.new_message, m.channel, m.sender, m.body, m.subject)
        return {"message": msg, "run": _wrap(agent.handle_message, msg["id"]) if m.run else None}

    @app.post("/api/inbox/{message_id}/process")
    def process(message_id: str):
        return _wrap(agent.handle_message, message_id)

    @app.post("/api/inbox/process-all")
    def process_all():
        out = []
        for m in list(store.data["inbox"]):
            if not m.get("status"):
                out.append(_wrap(agent.handle_message, m["id"]))
        return {"runs": [{"id": r["id"], "subject": r["subject"], "outcome": r["outcome"]} for r in out]}

    @app.post("/api/inbox/{message_id}/reply")
    def info_reply(message_id: str, r: Reply):
        return _wrap(agent.add_customer_info, message_id, r.text)

    @app.post("/api/approvals/{approval_id}")
    def decide(approval_id: str, d: Decision):
        return _wrap(agent.decide, approval_id, d.decision, d.discount_pct, d.note, d.message)

    @app.post("/api/tickets/{ticket_id}/customer-reply")
    def customer_reply(ticket_id: str, r: Reply):
        return _wrap(agent.customer_reply, ticket_id, r.text)

    @app.post("/api/tickets/{ticket_id}/complete")
    def complete(ticket_id: str, c: Completion):
        return _wrap(agent.complete_job, ticket_id, c.hours, [list(p) for p in c.parts] if c.parts is not None else None, c.notes)

    @app.post("/api/clock/advance")
    def advance(a: Advance):
        with store.lock:
            store.advance(a.hours)
            store.save()
        return _wrap(agent.run_followups)

    @app.get("/api/summary")
    def summary():
        return _wrap(agent.owner_summary)

    @app.get("/api/price-list")
    def price_list():
        return kb.price_list()

    @app.get("/api/eval")
    def evaluation():
        from .evals import run_eval
        return [{k: v for k, v in r.items() if k != "rows"} for r in (run_eval(None, "dev"), run_eval(None, "holdout"))]

    @app.post("/api/reset")
    def reset():
        with store.lock:
            store.reset()
        return {"ok": True, "clock": store.data["clock"]}

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(PermissionError)
    def perm(_, exc):
        return JSONResponse({"detail": str(exc)}, status_code=403)

    return app
