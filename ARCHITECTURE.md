# ScopeGuard architecture

## The one-paragraph version

One FastAPI app and one database serve every agency; tenants are separated by `agency_id` on
every row and in every query. A voice agent (Hey Koala in production) runs the conversation. Our
backend **shapes** it with a call-start webhook (prompt, greeting, tools) and **decides** everything
that costs money through three HTTP tools. Inside those tools an LLM (AWS Bedrock in production)
labels the request, and **code** enforces the rules and writes the exact sentence the agent speaks.
When the call ends, a second LLM job drafts Change Orders, again behind code safety nets, and the
agency PM approves them on a live dashboard.

```
Client page /c/<token> ──Talk──▶ FastAPI ──POST /webCall──▶ Hey Koala (STT · LLM · TTS over LiveKit)
     ▲  │                           ▲  ▲                          │
     │  └── joins LiveKit room ─────┼──┼──────────────────────────┤
     │                              │  └── POST /koala/config ◀────┤  prompt, greeting, tools (DB only, <10 s)
     │                              └───── tool calls ◀────────────┤  get_project_status / request_feature / cancel_request
     │                              ◀───── call_event_webhook ◀────┘  on hang-up → draft Change Orders
     │                         FastAPI ── LLM (classify · draft · extract) ── SQLite (storage adapter)
Agency dashboard /agency/<slug> ◀── polls every 3 s
```

**Practice-run stand-ins:** Groq replaces Bedrock behind `app/llm_provider.py`. `app/fake_koala.py`
plays Hey Koala using only its public contract (it calls our webhook and tool URLs over HTTP), and
the browser's Web Speech API handles audio. See `SWAP_TO_REAL.md`.

## Components

| File | Role |
|---|---|
| `app/main.py` | Pages, agency API, client API (start / say / undo / end a call), onboarding API |
| `app/koala.py` | **Our side of the Hey Koala contract**: config webhook, per-call tools, call-event webhook |
| `app/live.py` | Tool behaviour during a call: status, request a feature, cancel. Code writes `say` |
| `app/change_orders.py` | After the call: drafts Change Orders with all the safety nets; idempotent |
| `app/onboarding.py` | SOW PDF/paste → extracted scope → grounding checks → project + client link |
| `app/llm_provider.py` | **The only file that talks to an LLM.** Three jobs, each forced through a JSON-schema tool; retry once, then fail soft; keyword mock with no key |
| `app/matching.py` | Plain-code fuzzy matching of feature names (duplicates, cancellations, grounding) |
| `app/storage.py` | **The only file that knows the database.** SQLite now, Supabase later |
| `app/fake_koala.py` | Practice-only stand-in for Hey Koala |
| `app/web/*` | No-build HTML/CSS/JS in the "Phone Message Pad" design (`DESIGN.md`) |

## Data model (multi-tenant)

`agencies` (rate, brand) → `projects` (SOW text, included/excluded JSON, secret `client_token`) →
`tasks`, `conversations` (per-call secret, room name, transcript, flagged, cancelled) →
`change_orders` (hours, cost, reason, client quote, pending/approved).
Every table carries `agency_id`; every agency query filters by it. The client is identified only
by an unguessable link token (128 bits), and never chooses or sees an agency.

## Three AI jobs, three prompts

| Job | When | Effort | Output (tool schema) |
|---|---|---|---|
| `classify_request` | live, inside `request_feature` | low (fast) | per feature: `in_scope` / `out_of_scope` / `already_requested` + cited SOW line |
| `draft_change_orders` | once, after hang-up | medium | per feature: reason, hours, the client's quote |
| `extract_sow` | onboarding | medium | project, client, phase, included[], excluded[] |

## Safety nets: the AI labels, code decides

- **Scope:** a verdict must cite a real SOW line; an "in scope" with no backing line becomes out of scope.
- **Duplicates:** checked by code against real Change Orders and this call's log, never just by the model. When code overrides the model, **code writes the spoken sentence** ("already requested, a quote of … has been sent").
- **Cancellations:** "no, I meant X" / "cancel that" / the Undo button. Cancelled requests can never become Change Orders.
- **Money:** `cost = hours × agency rate` in code. Hours are clamped to 1–400 and rounded to the nearest half hour; the model never sees or sets prices.
- **Honesty:** every Change Order must match a logged request (invented ones are dropped), and its quote must be words the client actually said.
- **Resilience:** invalid model output → one retry with a nudge. Rate limit → wait for `retry-after`. Still failing → "Sorry, could you repeat that?" live, or a Change Order flagged "please review the hours" after the call. A logged request is never lost.
- **Idempotency:** `ended_at` is set atomically, so the hang-up webhook and the End button can't both draft.
- **Client-safe output:** the client API is an allow-list. It never returns hours, internal reasons, or unapproved prices.
- **Onboarding:** extracted items not found in the SOW text are flagged "Check this" before saving.

## Security notes

- The Hey Koala API key stays server-side. The config webhook URL carries a shared secret; each call's tool URLs carry the conversation id plus a random per-call secret header.
- A client can only touch conversations of the project their token belongs to; agencies can only read and approve their own rows (cross-tenant requests get 404, not 403, so nothing leaks).
- `.env` is git-ignored and loaded with override; keys are never logged.

## Not built yet (on purpose)

Agency login (Supabase magic links), billing, emailing quotes, a phone number per agency via
Hey Koala, Jira/Linear task import, per-tenant Change Order numbering, Supabase Realtime in place of polling.
