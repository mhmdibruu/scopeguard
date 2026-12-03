# SWAP_TO_REAL.md: moving from the practice stand-ins to AWS Bedrock + Hey Koala

The practice build used **Groq** as a stand-in for Bedrock, and **browser speech plus a "fake
Koala" loop** as a stand-in for the Hey Koala Web Call API. Each stand-in sits behind one
seam, so the swap is limited to the files below. Line numbers are as of the end of the practice run.

> Anything marked **(confirm at check-in)** is not in the Hey Koala docs we have. Don't
> guess it; ask at the 9:45 "Intro to Hey Koala" talk.

---

## 0. Before writing code (at check-in)

- [ ] **AWS:** region, how credentials are provided (keys / role / workshop account), and the exact **model ID** enabled in the Bedrock console (copy it, don't guess it). Also ask what the throttling quota is.
- [ ] **Hey Koala:** API base URL and `X-API-Key`. Ask the open questions from the build prompt §3: can `llm_config` use Bedrock, does `call_event_webhook` include the transcript, can the browser get live transcripts, what's the tool-call timeout, and is barge-in on by default?
- [ ] Public HTTPS URL: `ngrok http 8001` or `cloudflared tunnel --url http://localhost:8001`.

---

## 1. Brain: Groq → AWS Bedrock (Converse API)

**Only `app/llm_provider.py` changes**, plus config and requirements. The three AI jobs
(`classify_request`, `draft_change_orders`, `extract_sow`), their prompts, tool schemas,
validation, retry-with-nudge and all mock modes stay as they are.

| File · lines | Today (Groq) | Change to (Bedrock) |
|---|---|---|
| `requirements.txt` | `openai` | add `boto3` (keep `openai` only if you keep Groq as a fallback) |
| `.env` / `app/config.py` L22–26 | `GROQ_API_KEY`, `GROQ_MODEL`, `LLM_MODE` defaults to `groq` | add `AWS_REGION`, `BEDROCK_MODEL_ID` (and keys if not using a role). `LLM_MODE` defaults to `bedrock` when a model ID is set |
| `app/llm_provider.py` L17 | imports `GROQ_*` | import `AWS_REGION`, `BEDROCK_MODEL_ID` |
| `app/llm_provider.py` L30–39 `_groq()` | OpenAI client pointed at Groq | `boto3.client("bedrock-runtime", region_name=AWS_REGION, config=botocore.config.Config(read_timeout=12, retries={"max_attempts": 0}))` |
| `app/llm_provider.py` L42–56 `_raw_tool_call()` | `chat.completions.create(..., tools=[...], tool_choice={function})` | `client.converse(modelId=BEDROCK_MODEL_ID, system=[{"text": system}], messages=[{"role": "user", "content": [{"text": ...}]}], toolConfig={"tools": [{"toolSpec": {"name": tool["name"], "description": tool["description"], "inputSchema": {"json": tool["parameters"]}}}], "toolChoice": {"tool": {"name": tool["name"]}}}, inferenceConfig={"temperature": 0.2})`, then return the `input` of the first `toolUse` block in `resp["output"]["message"]["content"]` (already a dict, so no `json.loads`) |
| `app/llm_provider.py` L50 | `reasoning_effort=effort` | Converse has no such parameter. Drop it, or pass the model-specific field via `additionalModelRequestFields` if the chosen model supports one |
| `app/llm_provider.py` L91–116 `structured_call()` | appends the nudge as a second `user` message | Converse needs alternating roles: **merge the nudge into the previous user message's content list** instead of adding a new message |
| `app/llm_provider.py` L81–89 `_rate_limit_wait()` | reads HTTP 429 + `retry-after` | catch `botocore.exceptions.ClientError` with code `ThrottlingException` and back off about 1 s (there's no retry-after header) |
| `app/llm_provider.py` L276–339 `chat_turn()` | the fake Koala's chat LLM | **Keep it, ported to Converse** (`toolChoice: {"auto": {}}`, OpenAI-style messages → Converse `toolUse`/`toolResult` blocks). It becomes the **typed-chat stage backup**, since Hey Koala only handles voice (see §2.4) |

**Warm-up:** make one throwaway `converse` call at server start (or just before going on
stage). The first Groq call was about 3 s cold, against about 1 s warm.

**Test:** `scripts/test_live.py`, `test_change_orders.py` and `test_onboarding.py` run unchanged against Bedrock.

---

## 2. Voice: browser speech + fake Koala → Hey Koala Web Call API

### 2.1 Unchanged (this was the point of building the Hey Koala shape)

- `app/koala.py`: `/koala/config`, the three per-call tool endpoints, `/koala/events/{id}`. Exactly what Hey Koala will call.
- `app/live.py`, `app/change_orders.py`, `app/storage.py`, `app/matching.py`, `app/onboarding.py`, and the agency dashboard.

### 2.2 Config

| File · lines | Change |
|---|---|
| `.env` / `app/config.py` L20 `PUBLIC_URL` | set it to the public HTTPS tunnel URL (Hey Koala calls our webhook and tools from the internet) |
| `.env` / `app/config.py` L32 `KOALA_WEBHOOK_SECRET` | **set a fixed value in `.env`.** Today it's random per server start, so a restart mid-call would break the webhook URL that Hey Koala already holds |
| `.env` (new) | `KOALA_API_URL`, `KOALA_API_KEY` (server-side only; never sent to the browser) |

### 2.3 Backend: start and end of a call (`app/main.py`)

| Lines | Today | Change to |
|---|---|---|
| L14 | imports `fake_koala` | import nothing from it (keep the file only if you want the offline mode) |
| L254–270 `start_call()` | `fake_koala.create_web_call(...)` returns `first_message` | `httpx.post(f"{KOALA_API_URL}/webCall", headers={"X-API-Key": KOALA_API_KEY}, json={"participant_name": ..., "participant_identity": ..., "webhook_url": config_webhook_url(), "metadata": {"conversation_id": cid}, "noise_cancellation": ...})`. Store `room_name` (`storage.set_room_name`) and return `{conversation_id, token, room_name}` to the browser. The LiveKit **server URL** the browser connects to is **(confirm at check-in)**. No `first_message` here: Hey Koala speaks it |
| L273–285 `call_say()` | text → `fake_koala.send_text` | not used for voice. Keep it for the **typed backup**, routed to the Bedrock `chat_turn` loop with the same tools |
| L297–305 `call_end()` | `fake_koala.hang_up()` posts the call-event webhook | remove `fake_koala.hang_up` (the browser disconnects the LiveKit room, and Hey Koala fires `call_event_webhook` itself). **Keep** `change_orders.finalize_conversation()` on L304 as the backup trigger; it's idempotent |

### 2.4 `app/koala.py`: small edits only

| Lines | Change |
|---|---|
| L37–61 `system_prompt()` | No code change, but **test hard**: "when a tool returns `say`, speak it exactly" now depends on Hey Koala's LLM obeying, not on our code (the fake loop guaranteed it). Listen for paraphrased prices and "I'll log it" on duplicates |
| L64–106 `build_config()` | add `llm_config` **if** Hey Koala supports a Bedrock provider **(confirm at check-in)**: `{"provider": "bedrock", "config": {"model": "<id>", "temperature": 0.3}}`. Keep `thinking_sound: True` (L100); it replaces our spoken filler |
| L153–169 `call_event()` | adapt to the **real payload shape**: event name and transcript field name **(confirm at check-in)**. Today it accepts any end-like event and a `transcript` list of `{role, text}` |
| L138–144 `tool_request_feature()` | **Hang-up race** (PROMPT_FEEDBACK #18): a `request_feature` tool call can be in flight when the client hangs up. Either let the tool still log for about 5 s after `ended_at`, or delay finalizing in `call_event()` by a few seconds |

### 2.5 Browser (`app/web/client.html`)

| Lines | Today | Change to |
|---|---|---|
| `<head>` | none | `<script src="https://cdn.jsdelivr.net/npm/livekit-client/dist/livekit-client.umd.min.js"></script>` (the one allowed CDN; also keep a local copy in `app/web/` in case venue Wi-Fi blocks the CDN) |
| L157 (Start) | gets `first_message` | gets `token` (+ LiveKit URL), then `room = new LivekitClient.Room(); await room.connect(url, token); await room.localParticipant.setMicrophoneEnabled(true);`, and on `RoomEvent.TrackSubscribed` attach audio tracks with `track.attach()` |
| L244–362 (voice block) | Web Speech recognition and speech synthesis, filler phrases, tap-to-interrupt | delete it. Hey Koala does speech-to-text, text-to-speech, barge-in and the thinking sound. The mic button becomes **mute/unmute** (`setMicrophoneEnabled`). Live captions via LiveKit transcription events **only if** Hey Koala publishes them **(confirm at check-in)**. Otherwise show the logged tags (polled) and the transcript after the call |
| L182 (`sendText`) | posts to `/say` | **typed backup only** (Bedrock loop) |
| L233 (End) | posts `/end` | `await room.disconnect()`, then post `/end` (the backup finalize) |
| Logged tags / Undo | returned by `/say` | poll them (add `GET /api/client/{token}/calls/{id}` returning `_logged_tags`) because voice turns no longer pass through our `/say` |

### 2.6 Delete or keep

- `app/fake_koala.py`: delete it, **or keep it for offline rehearsals** (it needs only the LLM).
- `scripts/test_voice_wiring.py`: tests the Web Speech path; retire it once LiveKit is in.
- `scripts/test_e2e.py`: still valid for the typed backup.

---

## 3. Order of work at the hackathon (about 2.5 h)

1. Bedrock in `llm_provider.py` and the warm-up call. Run the three test scripts (30 min).
2. Tunnel up; set `PUBLIC_URL` and a fixed `KOALA_WEBHOOK_SECRET`. Curl `/koala/config` from outside (10 min).
3. `start_call()` → real `/webCall`. Browser joins with `livekit-client` and you hear the greeting (45 min).
4. Speak the §10 demo script; check that tool calls arrive in the server log and that `say` is spoken word for word (30 min).
5. Typed backup: `chat_turn()` on Bedrock behind `/say` (20 min).
6. Fix the hang-up race; adapt `call_event()` to the real payload (15 min).
