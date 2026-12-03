# ScopeGuard

**An AI project assistant that software agencies give to their clients.**
Clients talk to it about their project. It answers status questions from the live sprint board,
politely refuses work outside the signed Statement of Work, and turns those requests into
Change Orders that land on the agency PM's desk, ready to approve and quote.

> *The PM never took the call, and the agency didn't give away a week of free work.*

**Status:** working prototype, built in a day as a rehearsal for the ForgeX 2026 hackathon. It runs
on **Groq** (or a fully offline keyword mock) plus the browser's speech APIs, with FastAPI and SQLite.
The AI and voice layers each sit behind one seam, designed for a swap to **AWS Bedrock** and the
**Hey Koala** voice API (see [below](#stand-ins-and-the-swap-to-bedrock--hey-koala)).

![Client conversation](docs/screenshots/03_client_conversation.png)

## The problem

Software agencies lose margin to scope creep a little at a time: "just one small thing" said on a
client call, never written down, never billed. ScopeGuard catches those moments and turns each one
into a priced Change Order. A human always approves the price; the AI never quotes one.

## What it does

| | |
|---|---|
| **Client page** (`/c/<private-link>`) | Shows the agency's name, progress milestones, "Your plan" (included / add-ons) and "Your requests". Has a voice assistant (with typed chat as a backup). |
| **Status questions** | "How's the app going?" → read from the sprint board, never invented. |
| **Out-of-scope requests** | "Can you add GPS tracking?" → "That's outside your Phase 1 plan, so I've logged a change request for GPS tracking…" (it repeats the name back so mishearings get caught). |
| **Corrections** | "No wait, I meant push notifications" → cancels and re-logs. Every logged tag also has an **Undo** button. |
| **Duplicates** | Asking again → "You've already requested it, and a quote of three thousand forty dollars has been sent to you." |
| **Change Orders** | After the call: feature, why it's out of scope (citing the SOW), hours, **cost = hours × rate (computed in code)**, and the client's own words. |
| **Agency dashboard** | Change Orders arrive live as pink *While you were out* slips. **Approve & send quote** → the client page flips to "Quote sent · $X". |
| **Onboarding** | Upload the SOW PDF (or paste it) → the AI extracts included/excluded → the agency reviews → a private client link. |
| **Multi-tenant** | One product, one database, many agencies. Each agency sees only its own projects and Change Orders. |

| Agency inbox | Approved | Onboarding |
|---|---|---|
| ![](docs/screenshots/04_agency_slip.png) | ![](docs/screenshots/05_agency_approved.png) | ![](docs/screenshots/02_onboarding_review.png) |

## Run it locally

Requires Python 3.11+ (3.12 tested) on Windows, macOS or Linux. Use Chrome or Edge for voice.

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # add your key, or leave it empty for keyword mock mode
python -m app.seed --reset        # two demo agencies; prints the client links
python -m uvicorn app.main:app --port 8001
```

Open <http://127.0.0.1:8001>, the demo launcher (it lists both agencies and a sample client link).
Real clients never see that page; they only get their private link.

> No `--reload`: inside OneDrive/Dropbox folders it can silently serve stale code. Restart the server after edits.

## Tests

```bash
python scripts/test_live.py            # live tools: scope, duplicates, cancel, retry, fail-soft
python scripts/test_change_orders.py   # post-call drafting + every safety net (incl. a misbehaving AI)
python scripts/test_onboarding.py      # PDF/paste extraction, grounding checks, error cases
python scripts/test_e2e.py             # the demo script over HTTP (server running, fresh data)
python scripts/test_voice_wiring.py    # voice loop with a fake microphone (needs Playwright + Edge)
```

Set `LLM_MODE=mock` to run the first three with no API key.

## How it works

The voice agent holds the conversation, but every decision that costs money goes through three
tools on our server. Inside them the LLM only **labels**; **code** checks the labels against what's
really on file and writes the exact sentence the agent speaks. Details: [ARCHITECTURE.md](ARCHITECTURE.md).
Design system: [DESIGN.md](DESIGN.md).

## Stand-ins and the swap to Bedrock + Hey Koala

The hackathon stack (AWS Bedrock + Hey Koala) needs on-site credentials, so this build uses
stand-ins behind clean seams:

| Production | Practice stand-in | Seam |
|---|---|---|
| AWS Bedrock (Converse + tool use) | Groq `openai/gpt-oss-120b`, or a keyword mock | `app/llm_provider.py` |
| Hey Koala Web Call API (LiveKit) | `app/fake_koala.py` + the browser's Web Speech API | `app/koala.py` is already the real Hey Koala contract |

[SWAP_TO_REAL.md](SWAP_TO_REAL.md) lists every file and line that changes.

## Roadmap

Agency login (Supabase magic links) · emailed quotes · one phone number per agency via Hey Koala ·
Jira/Linear import · Supabase Realtime · per-agency branding.

## Why this becomes a company

Agencies lose margin to scope creep, a little at a time: "just one small thing" said on a call, never
written down, never billed. ScopeGuard sits on the client relationship, catches every one of those
moments and turns it into a quotable Change Order, while making clients feel *more* looked after.
Priced per active project per month, it pays for itself with one recovered Change Order.
