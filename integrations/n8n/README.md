# n8n integration (optional)

ServicePilot can push every owner-facing event to an n8n **Webhook** node, so the firm can fan
alerts out to Telegram, Gmail, Slack or a Google Sheet without touching the agent.

Events: `safety_alert`, `approval_needed`, `quote_approved`, `quote_rejected`, `job_scheduled`,
`invoice_issued`, `invoice_rejected`, `sla_breach`, `needs_human`.

Body sent to n8n:

```json
{"source": "servicepilot", "event": "safety_alert",
 "payload": {"ticket": "T-1004", "customer": "Precision Tools Workshop", "flags": ["burning smell", "sparks"]},
 "sent_at": "2026-12-01T04:00:00+00:00"}
```

Each POST carries an `Idempotency-Key` header, is retried twice, and a failure never stops the agent
(the trace shows `webhook: delivered`, `HTTP 500`, and so on).

## Try it locally

1. Start n8n (self-hosted, free), e.g. `npx n8n` or Docker.
2. Import `servicepilot-events.workflow.json` (*Workflows → Import from file*) and publish/activate it.
   It has a Webhook node at `/webhook/servicepilot` and a Code node that turns each event into a
   one-line owner notification. Attach your own Telegram/Gmail/Sheets node after it.
3. Run ServicePilot with `N8N_WEBHOOK_URL=http://localhost:5678/webhook/servicepilot ./quickstart.sh`.
4. Process the "sparks in LT panel" message: n8n shows two successful executions
   (`safety_alert`, `approval_needed`).

Tested on 29 Nov 2026 against self-hosted n8n 2.49.8 (`npm install n8n`, imported with
`n8n import:workflow`, published, 3/3 webhook executions succeeded). The unit tests use a mock
transport, so they don't need n8n running.
