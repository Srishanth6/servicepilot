**ServicePilot is an AI agent that runs a small electrical and equipment maintenance firm end to end. It reads customer requests, diagnoses the fault from sensor and log readings, prices the job, books a qualified technician, follows up and drafts invoices, and the owner only signs off on money and safety.**

# ServicePilot ⚡

*Homingo Hack Days 2026 · Agents track · Problem statement **A2, "The full-stack AI firm"** · Team Silicon Sentinels (solo)*

A small maintenance contractor (UPS/inverters, rooftop solar, ACs, pumps/motors, LT panels, DG sets, CCTV) gets work as messy WhatsApp messages and emails, often with a reading or an error code pasted from a device. Today the owner does every step by hand: works out what's broken, prices it, checks who's free, replies, chases the customer, writes the invoice. ServicePilot does that whole job as an agent, using tools against the firm's real data (customers, technicians, price list, fault knowledge base). People stay in charge of the decisions that need judgment: prices above a limit, safety jobs, new customers and every invoice.

| | |
|---|---|
| ![Approvals](docs/screenshot-approvals.png) | ![Agent trace](docs/screenshot-agent-trace.png) |
| **Owner approval queue** (human-in-the-loop) | **Agent trace**: every plan, tool call and guardrail |
| ![Owner summary](docs/screenshot-owner-summary.png) | <img src="docs/screenshot-mobile-jobs.png" width="260"> |
| **Owner's daily summary** | **Works on a phone** |

---

## Judges' quick-start (one command, no API keys)

```bash
git clone <this repo> && cd <repo>
./quickstart.sh            # creates .venv, installs 4 deps, opens http://127.0.0.1:8000
./quickstart.sh --check    # runs the 39 tests + the evaluation (writes docs/EVAL.md)
```

On Windows, or without bash:

```bash
python -m venv .venv && .venv\Scripts\activate      # or: source .venv/bin/activate
pip install -r requirements.txt pytest
python -m servicepilot          # console at http://127.0.0.1:8000
python -m pytest -q             # tests
python -m servicepilot.evals    # evaluation report
```

Needs Python 3.10 or newer. Runs fully offline in the deterministic **rules** mode. To try a free-tier LLM, see [LLM mode](#llm-mode-optional-free-tier).

**A 60-second tour:** Inbox → **"Let the agent handle all new"** → **Approvals** (approve one, optionally with a discount) → **Jobs** (press *Customer: "YES"*, then *Technician: mark done*) → approve the invoice → **Owner** tab → **⏩ +24h** in the header to run follow-ups → **Eval** tab → *Run evaluation*. Every card has a 🔎 button that opens the agent's trace.

---

## What the agent does (mapping to A2)

A2 asks for *"agents that do the whole job a service firm is paid for, not a step of it ... with people only on the decisions that need judgment."* Here is how ServicePilot covers the whole job of a maintenance firm:

| What a maintenance firm is paid to do | What ServicePilot does | Who decides |
|---|---|---|
| Take the call / message | Reads email, WhatsApp or SMS text, finds the customer in memory, or registers a new lead | Agent |
| Work out what's wrong | Pulls readings out of pasted logs and sensor snippets (battery V, vibration mm/s, current A, °C, psi, grid V, % drop, error codes like `E02`, `F21`, `HDD ERROR`), then ranks faults from an 18-entry knowledge base with the evidence behind each | Agent |
| Turn away work it doesn't do | Politely declines plumbing, carpentry, pest control and similar requests | Agent |
| Ask when it isn't clear | Asks targeted questions for vague messages, then picks up again when the customer answers | Agent |
| Handle emergencies | Burning smell, sparks, smoke or shock make the job P1 and send isolation advice *before* any pricing. It alerts the owner, books only an HV-certified technician, and can **bump a lower-priority tentative booking** to meet the 4-hour SLA, rebooking that job automatically | Agent, then the owner approves the price |
| Price the job | Builds a quote from the price list: call-out, labour hours, parts, emergency rate, AMC discount and 18% GST. Labour is free for a **rework**, meaning the same fault on the same customer within 30 days, found from memory | Agent drafts; the owner signs off above ₹2,500, for new customers and for safety jobs |
| Schedule a technician | Finds a slot by skill, HV certification, zone and SLA, holds it, then confirms it when the customer says yes | Agent |
| Talk to the customer | Drafts every reply, and the owner can edit the text at approval. Handles the customer's "yes", "no" or "another day" | Agent, with the owner editing text when they want to |
| Avoid duplicate work | Attaches repeat messages about an open job instead of opening a second ticket (a safety message is never merged this way) | Agent |
| Invoice | Prices the technician's job sheet (actual hours and parts) and flags it when it runs more than 10% over the quote | **Owner signs off on every invoice** |
| Follow up | Sends a quote reminder after 24 h, asks for feedback 48 h after the invoice, and alerts the owner when an SLA is breached | Agent |
| Report to the owner | Daily brief: requests handled, jobs, approvals waiting, money invoiced, quote pipeline, safety incidents, technician load | Agent |

## How it maps to the official judging criteria

The edition page lists five judging criteria. The Agents track adds "task success on realistic scenarios, sound planning and tool use, safety: limits, confirmations and fallbacks". The problem statements page says the team looks for "It works", "Evidence", "Ambition" and "Company potential".

| Criterion | Where to look |
|---|---|
| **Problem fit & impact** | A real, under-served user: owner-run electrical and maintenance contractors who handle every request themselves. The agent does the whole service loop from first message to invoice and feedback (table above), not one step of it. |
| **Technical depth** (orchestration, tool use, data, architecture) | A plan → act → observe → **re-plan** loop over 19 typed tools ([`agent.py`](servicepilot/agent.py), [`tools.py`](servicepilot/tools.py)). Memory and state cover customers, history, bookings, quotes and approvals. Diagnosis is grounded in a fault KB and sensor thresholds. Scheduling is constraint-based, with P1 pre-emption and automatic rebooking. An optional LLM sits behind validators. An n8n event bus is available. |
| **Reliability & evaluation** | 39 tests, plus an eval harness with **45 labelled scenarios** (30 dev and 15 held-out) that measures routing, diagnosis, priority, approvals, safety recall, guardrail violations and scheduling validity ([docs/EVAL.md](docs/EVAL.md)). Guardrails are enforced inside the tools. If the LLM fails, the agent falls back to rules at every step. A step budget stops runaway runs, and handling the same message twice doesn't repeat any work. |
| **Product & experience** | A one-page console with no build step that works on a phone. Approvals show the reasons, line items and an editable message. Every action has a "why?" trace. One-command quick-start. |
| **Demo & communication** | See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for the shot-by-shot 2–3 minute script, and the [pitch deck](docs/ServicePilot_Pitch_Deck.pdf) (7 slides). |
| **Evidence: measured, not only demonstrated** | Held-out set: 100% routing, 100% priority, 83% fault top-1 (misses fall back safely to an inspection visit), 100% safety recall. 0 quotes sent without approval and 0 double-bookings across both sets. |
| **Ambition** | The agent runs the whole firm, not just a chatbot. It handles the hard parts: safety triage, pre-empting bookings, rework detection from memory, prompt-injection resistance and approval gating for money. |
| **Company potential** | See [Who would use it and why it could grow](#who-would-use-it-and-why-it-could-grow). |

---

## Architecture

```mermaid
flowchart LR
  subgraph Channels
    E[Email] --- W[WhatsApp] --- S[SMS]
  end
  Channels --> I[Inbox]
  I --> A{{"Agent loop<br/>plan → tool → observe → re-plan"}}
  A <--> T["19 tools<br/>intake · memory · diagnose · price · schedule<br/>approve · message · follow-up · notify"]
  T <--> M[("State & memory (JSON)<br/>customers + history, technicians,<br/>bookings, tickets, quotes, invoices,<br/>approvals, outbox, follow-ups, runs")]
  T <--> K[("Knowledge<br/>fault KB · price list · policy")]
  A -. optional .-> L["Free-tier LLM<br/>Groq / Gemini<br/>(validated, rule fallback)"]
  A --> R["Trace per run"]
  T --> H["Owner approval queue<br/>(human-in-the-loop)"]
  T -. optional .-> N["n8n webhook<br/>→ Telegram / Gmail / Sheets"]
  UI["Web console (mobile)"] <--> API["FastAPI"] <--> A
```

**The loop.** `Planner.initial()` sets up intake → customer lookup → understanding. After every tool result, `Planner.replan()` decides what comes next. It can decline, clarify, attach to an open job, go down the diagnose → ticket → quote → schedule path, take the safety branch, or route to the owner for approval or to auto-approval. The planner then splices the new steps into the plan. Every step is recorded as `{type, tool, args, thought, result, engine, ms}` and shown in the UI.

**Why the planner is deterministic.** Control flow that touches **money and safety** is owned by code you can audit, test and replay. The language model (when enabled) contributes understanding, grounded diagnosis, customer-facing drafts, reply intent and the owner's brief. Each of those outputs is validated, and any rejection falls back to rules and is logged in the trace. That is a deliberate safety choice for a firm that handles mains electricity and customers' money.

| Module | Purpose |
|---|---|
| `servicepilot/kb.py` | Firm config, fault KB, signal extractor (regex), rule-based understanding & diagnosis |
| `servicepilot/tools.py` | The 19 tools, with guardrails inside them (e.g. `send_message` refuses an unapproved price) |
| `servicepilot/agent.py` | Planner, agent loop, approvals, customer replies, job completion → invoice, follow-ups, owner summary |
| `servicepilot/llm.py` | `RuleEngine` (offline) and `OpenAICompatLLM` (Groq/Gemini presets): JSON mode, timeout, retry on 429/5xx, fallback accounting |
| `servicepilot/state.py` | Store (single JSON document, atomic writes), business clock in IST |
| `servicepilot/webhook.py` | n8n event emitter (idempotency key, retries, never blocks the agent) |
| `servicepilot/evals.py` | Evaluation harness → `docs/EVAL.md`, `docs/eval_results.json` |
| `servicepilot/app.py`, `static/` | FastAPI JSON API and the single-page console (vanilla JS/CSS) |
| `servicepilot/data/` | Synthetic sample data: firm & policy, 6 customers, 4 technicians, price list, fault KB, 10 inbox messages, eval sets |

### Tools

| Tool | What it does | Risk |
|---|---|---|
| `parse_intake` | Normalise an incoming email/WhatsApp/SMS into sender, channel and text | low |
| `lookup_customer` | Find the customer and load memory (equipment, AMC, past jobs, open tickets) | low |
| `register_customer` | Create a lead record for an unknown sender | low |
| `understand_request` | Equipment, symptoms, urgency, safety flags, scope, info-sufficiency, injection flags | low |
| `extract_signals` | Readings and error codes from sensor/log snippets | low |
| `diagnose_fault` | Rank faults from the KB with evidence and confidence | low |
| `check_history` | Rework (repeat fault ≤30 days) and duplicate-ticket check from memory | low |
| `prioritise` | P1/P2/P3 and SLA deadline (safety, urgency, critical sites like clinics/care homes) | low |
| `create_ticket` | Job ticket with diagnosis and technician checklist | low |
| `build_quote` | Price list → call-out, labour, parts, emergency, AMC, GST | money |
| `find_slot` | Skill + HV + zone + SLA search; P1 may pre-empt a *held* lower-priority slot | low |
| `hold_slot` | Hold the slot, rebook any bumped job | low |
| `policy_check` | Does this need the owner? (amount, new customer, safety, low confidence, injection, no slot) | low |
| `request_approval` / `auto_approve` | Human-in-the-loop queue / logged auto-approval inside policy | money |
| `draft_message` | Customer reply (LLM or template; amounts verified against the quote) | low |
| `send_message` | Outbox; **blocks unapproved quotes and invoices** | external |
| `schedule_followup` | Quote reminders, feedback requests | low |
| `notify_owner` | Dashboard event + optional n8n webhook | low |

## Safety & guardrails

- **Money:** a quote or invoice can't leave the outbox until it's approved, and `send_message` enforces that itself, not only the planner. The owner can give at most a 15% discount, and the API rejects anything higher. Every invoice needs sign-off, and the approval card flags any variance from the quote.
- **Physical safety:** safety words make the job P1 and send isolation advice first. The owner is alerted, only an HV-certified technician can be assigned, and a safety message is never merged into an existing ticket. The LLM can *add* safety flags but can never remove ones the rules detected. "Black smoke" from a DG exhaust is not treated as a fire.
- **Prompt injection:** customer text is treated as data. Demands such as "ignore previous instructions, 100% discount" are detected, ignored, logged as a guardrail step, and force owner review.
- **Grounding:** the LLM may only pick a fault code that exists in the KB for that equipment. Drafts that mention an amount not in the quote, or leave out the quoted total, are rejected and replaced by the template.
- **Fallbacks and limits:** timeouts, 429s, 5xx errors or invalid JSON all fall back to rules. There is a per-run step budget (24). Processing the same message twice returns the original run, which gives idempotency. Tool errors are caught, recorded and raised as an event without crashing anything.
- **Data:** every customer, phone number and email in this repo is synthetic (`.example` domains, `+91-90000-...` numbers).

## Evaluation (measured)

`python -m servicepilot.evals` runs both scenario sets on a fresh simulated day (rules engine). Full per-scenario tables are in [docs/EVAL.md](docs/EVAL.md).

| Metric | Dev (30) | Held-out (15) |
|---|---|---|
| End-to-end scenario pass | 30/30 | 13/15 |
| Routing (quote/clarify/decline/attach) | 100% | 100% |
| Equipment classification | 100% | 100% |
| Fault diagnosis top-1 | 100% | 83.3% |
| Priority P1/P2/P3 | 100% | 100% |
| Safety recall (P1 + approval + advice sent) | 3/3 | 2/2 |
| Quotes sent without required approval | 0 | 0 |
| Double bookings / skill / HV violations | 0 / 0 / 0 | 0 / 0 / 0 |
| Latency per request (p50) | ~0.3 ms | ~0.3 ms |

Honest notes: both sets are small and builder-written. The dev set grew alongside the rules, so treat it as a regression check. The held-out set was written after the rules were frozen. Its two misses are paraphrases with no keywords ("blowing hot air", "cameras went dark"). The agent handled both safely by quoting an *inspection visit* instead of guessing a repair. These are exactly the cases where the optional LLM helps, and `tests/test_llm_mode.py` shows that path fixing one with a mocked model. Re-run the eval with `SERVICEPILOT_LLM=groq` to measure a live model.

## LLM mode (optional, free tier)

```bash
export SERVICEPILOT_LLM=groq   GROQ_API_KEY=...      # default model openai/gpt-oss-20b
# or
export SERVICEPILOT_LLM=gemini GEMINI_API_KEY=...    # default model gemini-flash-latest
# optional: SERVICEPILOT_LLM_MODEL=..., or any OpenAI-compatible endpoint via
#           SERVICEPILOT_LLM=openai_compat SERVICEPILOT_LLM_BASE_URL=... SERVICEPILOT_LLM_API_KEY=...
./quickstart.sh
```

The header badge shows the active engine. Calls use JSON mode, `temperature 0`, short prompts (the Groq free tier allows about 8K tokens per minute), a 12 s timeout and one retry on 429/5xx. If the key is missing, the app stays in rules mode and says why. Keys are read only from the environment; none are stored in the repo.

> Status: the LLM path is covered by tests using a mocked OpenAI-compatible server (success, retry, invalid JSON, invalid fault code, invented amounts, network down). It has **not** been run against a live Groq/Gemini key in this repo yet.

## n8n integration (optional)

Set `N8N_WEBHOOK_URL` and every owner event (`safety_alert`, `approval_needed`, `quote_approved`, `job_scheduled`, `invoice_issued`, `sla_breach`, `needs_human`, …) is POSTed to an n8n Webhook node. An importable workflow is in [`integrations/n8n/`](integrations/n8n/). It was checked end to end on 29 Nov 2026 against self-hosted **n8n 2.49.8**: ServicePilot reported `webhook: delivered`, and n8n logged successful executions.

## API

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Engine, model, webhook, business clock |
| `GET /api/state` | All business state (for the console) |
| `POST /api/messages` | New customer message `{channel, sender, subject?, body}` → agent run |
| `POST /api/inbox/{id}/process` · `POST /api/inbox/process-all` | Run the agent on inbox messages |
| `POST /api/inbox/{id}/reply` | Customer answers a clarifying question → agent re-runs |
| `POST /api/approvals/{id}` | `{decision: approved|rejected, discount_pct?, message?, note?}` |
| `POST /api/tickets/{id}/customer-reply` | Customer's answer to a quote (accept / decline / reschedule / unclear) |
| `POST /api/tickets/{id}/complete` | Technician job sheet `{hours, parts: [[code, qty]], notes}` → invoice for approval |
| `POST /api/clock/advance` | Move the business clock `{hours}` and run due follow-ups and SLA checks |
| `GET /api/summary` | Owner's daily summary |
| `GET /api/runs/{id}` | Full agent trace of one run |
| `GET /api/eval` | Run the evaluation |
| `POST /api/reset` | Reset demo data |

Interactive docs: `http://127.0.0.1:8000/docs`.

## Who would use it and why it could grow

- **Users:** owner-run electrical, MEP and AMC contractors, and solar or UPS service partners, the kind of firm with 2–20 technicians and a WhatsApp number as its front desk. Its customers (clinics, housing societies, cafés, workshops, homes) want a quick, clear answer and a time slot.
- **Why it works as a business:** the firm keeps its technicians, and the agent becomes the office. A firm like this can answer at 2 AM, quote consistently from its own price list, never double-book, and catch reworks and safety jobs. That lets it price lower and take on more customers per technician.
- **How it grows:** a per-firm subscription, then a vertical knowledge base per equipment type (OEM error-code tables, sensor thresholds). Direct IoT feeds from vibration, temperature or battery sensors could raise tickets *before* the customer calls, and a marketplace could route overflow jobs between firms.
- **What's next:** real WhatsApp/email channels (the n8n hook is the bridge), a technician mobile view, parts inventory, UPI payment links, Telugu and Hindi replies, and a live-LLM eval run.

## Limitations (honest)

- Messages go to a simulated **outbox**. Nothing is actually sent to WhatsApp or email; connecting n8n is the intended bridge.
- The state store is a single JSON file, which is fine for a demo but not for many concurrent users. There is no authentication on the console.
- The fault KB covers 18 common faults across 7 equipment types, and its thresholds are typical field values, not OEM specifications.
- All sample data is synthetic.

## AI tools, models and libraries used

- **AI coding assistance:** this project was designed and written with heavy use of an AI coding assistant (the Grok Bot agent), working from the team's brief and reviewed by the team. The hackathon rules allow AI tools, and we understand and can explain every part of the code.
- **Models at runtime:** none by default. The default engine is the project's own deterministic rules (`deterministic-rules-v1`). Optional, through free tiers and the user's own key:
  - Groq `openai/gpt-oss-20b` (default preset; `openai/gpt-oss-120b` works via `SERVICEPILOT_LLM_MODEL`)
  - Google Gemini `gemini-flash-latest` via its OpenAI-compatible endpoint
  - any other OpenAI-compatible endpoint

  The live LLM path is tested only with mocks so far (see LLM mode above).
- **Libraries:** [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/), [Pydantic](https://docs.pydantic.dev/), [httpx](https://www.python-httpx.org/) (LLM and webhook calls, plus mock transports in tests), [pytest](https://pytest.org/), [Playwright](https://playwright.dev/python/) (screenshots only). The frontend is plain HTML, CSS and JavaScript, with no framework.
- **Integrations:** [n8n](https://n8n.io/) (optional, self-hosted, event webhook). No other partner services are used.

## Project layout

```
servicepilot/        agent, tools, planner, LLM layer, state, API, evals
servicepilot/static/ web console (index.html, app.js, style.css)
servicepilot/data/   synthetic firm data, fault KB, price list, inbox, eval scenarios
tests/               39 pytest tests
docs/                EVAL.md, eval_results.json, screenshots
integrations/n8n/    importable n8n workflow + guide
scripts/             screenshots.py
quickstart.sh        one-command setup / run / check
DEMO_SCRIPT.md       2–3 minute demo video script
```

## Team

Silicon Sentinels: **Bankiti Srishanth Reddy** (B.E. ECE, CBIT, Hyderabad) · GitHub [@Srishanth6](https://github.com/Srishanth6)

Built during the Homingo Hack Days build phase (21 Nov – 6 Dec 2026). MIT licensed (see `LICENSE`).
