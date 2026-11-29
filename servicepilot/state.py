"""Persistent business state + agent memory (a single JSON document).

Small on purpose: a real deployment would swap this for Postgres, but a JSON file keeps the
judges' quick-start dependency-free and makes the whole state inspectable.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import kb

IST = timezone(timedelta(hours=5, minutes=30))


def default_start() -> datetime:
    env = os.getenv("SERVICEPILOT_START")
    if env:
        return datetime.fromisoformat(env).astimezone(IST)
    now = datetime.now(IST)
    return now.replace(hour=9, minute=30, second=0, microsecond=0)


class Store:
    def __init__(self, path: str | Path | None = None, start: datetime | None = None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        if self.path and self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.reset(start)

    # ------------------------------------------------------------------ lifecycle
    def reset(self, start: datetime | None = None) -> None:
        start = (start or default_start()).astimezone(IST)
        base = start.date()
        techs = kb.seed_technicians()
        bookings = []
        for t in techs:
            for b in t.pop("busy", []):
                day = (base + timedelta(days=b["day_offset"])).isoformat()
                bookings.append({"tech_id": t["id"], "date": day, "slot": b["slot"], "ticket": None,
                                 "label": b["job"], "status": "confirmed"})
        self.data = {
            "clock": start.isoformat(),
            "customers": kb.seed_customers(),
            "technicians": techs,
            "inbox": kb.seed_inbox(),
            "bookings": bookings,
            "tickets": [], "quotes": [], "invoices": [], "approvals": [],
            "outbox": [], "followups": [], "runs": [], "events": [],
            "processed": {},  # message id -> run id (idempotency)
            "counters": {"ticket": 1000, "quote": 0, "invoice": 0, "approval": 0, "run": 0, "msg": 100, "customer": 900},
        }
        self.save()

    def save(self) -> None:
        if not self.path:
            return
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)

    def snapshot(self) -> dict:
        return copy.deepcopy(self.data)

    # ------------------------------------------------------------------ helpers
    @property
    def now(self) -> datetime:
        return datetime.fromisoformat(self.data["clock"])

    def advance(self, hours: float) -> datetime:
        self.data["clock"] = (self.now + timedelta(hours=hours)).isoformat()
        return self.now

    def next_id(self, kind: str, prefix: str) -> str:
        self.data["counters"][kind] += 1
        return f"{prefix}-{self.data['counters'][kind]:04d}"

    def find(self, coll: str, id_: str, key: str = "id") -> dict | None:
        return next((x for x in self.data[coll] if x.get(key) == id_), None)

    def event(self, kind: str, payload: dict) -> dict:
        ev = {"at": self.now.isoformat(), "type": kind, **payload}
        self.data["events"].append(ev)
        return ev

    def ticket(self, tid: str) -> dict:
        t = self.find("tickets", tid)
        if not t:
            raise KeyError(f"unknown ticket {tid}")
        return t
