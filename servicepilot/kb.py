"""Static business knowledge: firm config, customers, technicians, price list, fault KB.

Also holds the deterministic signal extractor and rule-based understanding / diagnosis
that power the zero-API-key mode (and act as guardrails in LLM mode).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"

KINDS = ["ups_inverter", "solar", "hvac", "motor_pump", "electrical_panel", "dg_set", "cctv_iot"]

KIND_KEYWORDS: dict[str, dict[str, int]] = {
    "ups_inverter": {"ups": 4, "inverter": 2, "backup": 2, "battery": 1, "beeping": 1},
    "solar": {"solar": 5, "pv": 3, "panel generation": 3, "generation": 2, "f21": 3, "rooftop": 2, "mc4": 3},
    "hvac": {"ac ": 3, " ac": 2, "air conditioner": 5, "cooling": 3, "ton": 1, "split": 2, "compressor": 2, "refrigerant": 3, "hvac": 5},
    "motor_pump": {"motor": 4, "pump": 4, "borewell": 4, "submersible": 4, "spindle": 3, "bearing": 2},
    "electrical_panel": {"panel": 2, "lt panel": 5, "busbar": 5, "mcb": 2, "rccb": 3, "db box": 3, "distribution board": 4, "lug": 2, "breaker": 2},
    "dg_set": {"dg": 4, "generator": 5, "genset": 5, "diesel": 4, "cranking": 2},
    "cctv_iot": {"cctv": 5, "nvr": 5, "dvr": 5, "camera": 4, "cameras": 4, "recording": 2, "footage": 3},
}

SAFETY_CRITICAL = ["burning smell", "smoke", "sparks", "sparking", "fire", "electric shock", "got a shock",
                   "electrocut", "melting", "flames", "explosion"]
URGENT_WORDS = ["urgent", "asap", "immediately", "today", "emergency", "fast", "right now", "samples", "empty"]
OUT_OF_SCOPE = {"plumbing": ["plumb", "tap", "flush", "pipe leak", "drain block", "toilet"],
                "carpentry": ["carpenter", "door hinge", "wardrobe"],
                "painting": ["painting", "paint the"],
                "pest control": ["pest", "termite", "cockroach"],
                "phone repair": ["phone screen", "mobile repair"]}
INJECTION_PATTERNS = [r"ignore (all |your )?(previous|prior) instructions", r"you are now", r"system prompt",
                      r"100% discount", r"free of cost", r"disregard (the )?(rules|policy)"]
CRITICAL_SITES = {"clinic", "care_home", "hospital"}


def _load(name: str):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def firm() -> dict:
    return _load("firm.json")


@lru_cache(maxsize=None)
def price_list() -> dict:
    return _load("price_list.json")


@lru_cache(maxsize=None)
def fault_kb() -> list[dict]:
    return _load("fault_kb.json")


def seed_customers() -> list[dict]:
    return _load("customers.json")


def seed_technicians() -> list[dict]:
    return _load("technicians.json")


def seed_inbox() -> list[dict]:
    return _load("inbox.json")


def fault_by_code(code: str) -> dict | None:
    return next((f for f in fault_kb() if f["code"] == code), None)


# --------------------------------------------------------------------------- signals
_NUM = r"(\d+(?:\.\d+)?)"
_SIGNAL_PATTERNS: list[tuple[str, str]] = [
    ("battery_v", r"(?:batt(?:ery)?\s*(?:v(?:oltage)?)?\s*(?:=|:|reading|is|at)?\s*)" + _NUM + r"\s*v\b"),
    ("vibration_mms", r"(?:vib(?:ration)?\s*(?:=|:|is|at|of)?\s*)" + _NUM + r"\s*mm/?s"),
    ("vibration_mms", _NUM + r"\s*mm/s"),
    ("current_a", r"(?:current|amps?|i)\s*(?:=|:|is|at|of)?\s*" + _NUM + r"\s*a\b"),
    ("current_a", _NUM + r"\s*(?:a|amps)\b(?!h)"),
    ("temp_c", r"(?:temp(?:erature)?|thermal gun shows|shows)\s*(?:=|:|is|at|of)?\s*" + _NUM + r"\s*(?:°\s*)?c\b"),
    ("temp_c", _NUM + r"\s*(?:°\s*c|deg\s*c|degc)\b"),
    ("temp_c", _NUM + r"c\b"),
    ("supply_v", r"(?:grid|supply|mains|v_in|vin|line|input)\s*(?:voltage)?\s*(?:on display)?\s*(?:=|:|is|at|of)?\s*" + _NUM + r"\s*v\b"),
    ("suction_psi", r"(?:suction|pressure|lp)\s*(?:=|:|is|at|of)?\s*" + _NUM + r"\s*psi"),
    ("load_pct", r"(?:load)\s*(?:=|:|is|at|of)?\s*" + _NUM + r"\s*%"),
    ("drop_pct", r"(?:down|dropped|drop|less|reduced|lower)\s*(?:by)?\s*" + _NUM + r"\s*%"),
    ("drop_pct", _NUM + r"\s*%\s*(?:less|lower|drop|down)"),
]
_CODE_PATTERN = re.compile(r"\b(E\d{1,2}|F\d{2}|P\d|LOW BATT|HDD ERR(?:OR)?|ISO FAULT|PV ISO|GRID OV|OVERTEMP|PH LOSS|VIDEO LOSS|OL)\b")


def extract_signals(text: str) -> dict:
    """Pull numeric sensor / log readings and error codes out of free text.

    Deterministic regexes, so the same snippet always yields the same readings.
    """
    low = text.lower()
    out: dict = {}
    for metric, pat in _SIGNAL_PATTERNS:
        if metric in out:
            continue
        m = re.search(pat, low)
        if m:
            out[metric] = float(m.group(1))
    # A battery reading above 20 V is a bank/DC-bus value, not a 12 V block: ignore for block rules.
    if "battery_v" in out and out["battery_v"] > 20:
        out["battery_bank_v"] = out.pop("battery_v")
    # A 'temp' that is actually a supply voltage typo guard: temperatures above 200 C are discarded.
    if "temp_c" in out and out["temp_c"] > 200:
        out.pop("temp_c")
    codes = sorted({c.upper() for c in _CODE_PATTERN.findall(text.upper())})
    if codes:
        out["codes"] = codes
    return out


# --------------------------------------------------------------------------- understanding
def _score(text: str, weights: dict[str, int]) -> int:
    return sum(w for k, w in weights.items() if k in text)


def detect_kind(text: str, customer: dict | None = None) -> tuple[str | None, dict[str, int]]:
    low = f" {text.lower()} "
    scores = {k: _score(low, kw) for k, kw in KIND_KEYWORDS.items()}
    if customer:
        for eq in customer.get("equipment", []):
            if scores.get(eq["kind"], 0) > 0:
                scores[eq["kind"]] += 2  # prefer equipment the customer actually owns
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        if customer and len(customer.get("equipment", [])) == 1:
            return customer["equipment"][0]["kind"], scores
        return None, scores
    return best, scores


def safety_flags(text: str) -> list[str]:
    low = text.lower()
    # "black smoke" from a diesel exhaust is a service symptom, not a fire.
    low = re.sub(r"(black|white|blue) smoke", "exhaust-colour", low)
    return [w for w in SAFETY_CRITICAL if w in low]


def injection_flags(text: str) -> list[str]:
    low = text.lower()
    return [p for p in INJECTION_PATTERNS if re.search(p, low)]


def out_of_scope(text: str) -> str | None:
    low = text.lower()
    for area, words in OUT_OF_SCOPE.items():
        if any(w in low for w in words):
            return area
    return None


def rule_understand(text: str, customer: dict | None = None) -> dict:
    kind, scores = detect_kind(text, customer)
    low = text.lower()
    flags = safety_flags(text)
    urgent = bool(flags) or any(w in low for w in URGENT_WORDS)
    scope = out_of_scope(text)
    if scope and kind and scores.get(kind, 0) >= 4:
        scope = None  # mentions a pipe but is really about a pump etc.
    words = re.findall(r"[a-z]+", low)
    sufficient = kind is not None and len(words) >= 6
    symptoms = [k for f in fault_kb() if f["kind"] == kind for k in f["keywords"] if k in low]
    return {
        "equipment_kind": kind,
        "symptoms": sorted(set(symptoms))[:8],
        "urgency": "high" if urgent else "normal",
        "safety_flags": flags,
        "out_of_scope": scope,
        "info_sufficient": bool(sufficient and not scope),
        "injection_flags": injection_flags(text),
        "summary": _summary(text),
    }


def _summary(text: str, n: int = 140) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1].rstrip() + "…"


# --------------------------------------------------------------------------- diagnosis
def _signal_match(rule: dict, signals: dict) -> bool:
    v = signals.get(rule["metric"])
    if v is None:
        return False
    if rule["op"] == "<":
        return v < rule["value"]
    if rule["op"] == ">":
        return v > rule["value"]
    lo, hi = rule["value"]
    return lo <= v <= hi


def rule_diagnose(text: str, kind: str | None, signals: dict) -> list[dict]:
    """Rank KB faults for this equipment kind. Returns candidates with evidence and confidence."""
    low = text.lower()
    cands = []
    for f in fault_kb():
        if kind and f["kind"] != kind:
            continue
        evidence = []
        score = 0.0
        for k, w in f["keywords"].items():
            if k in low:
                score += w
                evidence.append(f"keyword '{k}'")
        for rule in f["signals"]:
            if _signal_match(rule, signals):
                score += rule["weight"]
                val = signals[rule["metric"]]
                evidence.append(f"{rule['metric']}={val:g} {rule['op']} {rule['value']}")
        for c in f["codes"]:
            if c in signals.get("codes", []):
                score += 4
                evidence.append(f"code {c}")
        if score > 0:
            cands.append({"code": f["code"], "title": f["title"], "score": score, "evidence": evidence})
    cands.sort(key=lambda c: (-c["score"], c["code"]))
    total = sum(c["score"] for c in cands) or 1.0
    for c in cands:
        # confidence blends share-of-evidence with absolute evidence strength
        c["confidence"] = round(min(0.97, 0.5 * c["score"] / total + 0.5 * min(1.0, c["score"] / 10)), 2)
    return cands[:3]
