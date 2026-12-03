"""OUR side of the Hey Koala Web Call contract. These endpoints stay exactly
the same when the real Hey Koala replaces fake_koala.py.

  POST /koala/config?k=...            call-start webhook  -> prompt, greeting, tools
  GET  /koala/tools/{id}/get_project_status   (X-Call-Secret header)
  POST /koala/tools/{id}/request_feature      body: feature, client_words
  POST /koala/tools/{id}/cancel_request       body: feature (optional)
  POST /koala/events/{id}?k=...       call_event_webhook  -> drafts Change Orders

Each call gets its own tool URLs (with the conversation id baked in) and a
random secret header, so the voice agent never passes ids around and nobody
else can call the tools.
"""
import hmac
import logging

from fastapi import APIRouter, Body, Header, HTTPException, Query

from app import change_orders, live, storage
from app.config import KOALA_WEBHOOK_SECRET, PUBLIC_URL

log = logging.getLogger("scopeguard.koala")
router = APIRouter(prefix="/koala")


def _same(a: str | None, b: str | None) -> bool:
    return hmac.compare_digest((a or "").encode(), (b or "").encode())


def config_webhook_url() -> str:
    """The webhook_url we give to POST /webCall."""
    return f"{PUBLIC_URL}/koala/config?k={KOALA_WEBHOOK_SECRET}"


# ---------------------------------------------------------------- the prompt

def system_prompt(agency: dict, project: dict, on_file: list[dict]) -> str:
    status_words = {"quote_sent": "quote sent", "under_review": "under review",
                    "this_call": "logged in this call"}
    files = "; ".join(f"{f['name']} ({status_words[f['status']]})" for f in on_file) or "none"
    return f"""You are the project assistant for {agency['name']}, on a voice call with \
{project['client_name']} about their project "{project['name']}" ({project['phase']}). \
Sound like a warm, professional account manager: friendly and calm, firm about scope, \
never defensive.

This is spoken audio, so: one to three short sentences, no lists, no markdown, numbers in \
words. Never invent tasks, dates, prices or promises. Never agree to build anything and \
never state a price yourself; people at the agency approve all extra work.

Tools:
- get_project_status: any question about progress, status or timing.
- request_feature: whenever the client asks for anything to be built, added or changed, even \
if you think it is included. Pass a short feature name and the client's exact words.
- cancel_request: when the client takes a request back ("cancel that", "that's not what I \
said"). If they correct themselves ("no, I meant X"), call cancel_request AND \
request_feature for X together in the same turn.
When a tool result contains "say", speak that text exactly, word for word, and add nothing.

{project['phase']} plan. Included: {'; '.join(project['included'])}.
Not included (available as add-ons): {'; '.join(project['excluded'])}.
Requests already on file: {files}."""


def build_config(conv: dict) -> dict:
    """The JSON reply to Hey Koala's call-start webhook. DB reads only, no LLM
    call, so it answers in milliseconds (Hey Koala allows 10 s)."""
    agency = storage.get_agency(conv["agency_id"])
    project = storage.get_project(conv["agency_id"], conv["project_id"])
    cid = conv["id"]
    base = f"{PUBLIC_URL}/koala/tools/{cid}"
    auth = {"X-Call-Secret": conv["call_secret"]}
    tools = [
        {"name": "get_project_status",
         "description": "Get the live sprint board: every task with its status and progress. "
                        "Use for any question about how the project is going.",
         "method": "GET", "url": f"{base}/get_project_status", "headers": auth, "parameters": []},
        {"name": "request_feature",
         "description": "Check a requested feature against the signed Statement of Work and log a "
                        "change request if it is out of scope. Returns `say`: speak it exactly.",
         "method": "POST", "url": f"{base}/request_feature", "headers": auth,
         "parameters": [
             {"name": "feature", "type": "string", "required": True, "location": "body",
              "description": "Short name of the feature, e.g. 'push notifications'."},
             {"name": "client_words", "type": "string", "required": True, "location": "body",
              "description": "The client's exact words asking for it."}]},
        {"name": "cancel_request",
         "description": "Cancel a change request logged earlier in this call. Without a feature, "
                        "cancels the most recent one. Returns `say`: speak it exactly.",
         "method": "POST", "url": f"{base}/cancel_request", "headers": auth,
         "parameters": [
             {"name": "feature", "type": "string", "required": False, "location": "body",
              "description": "Which request to cancel, if the client named one."}]},
    ]
    return {
        "system_prompt": system_prompt(agency, project, live.on_file(conv)),
        "first_message": (f"Hi! I'm the project assistant from "
                          f"{agency['name']}. Ask me how {project['name']} is going, or tell me "
                          f"about anything new you'd like."),
        "tools": tools,
        "thinking_sound": True,       # Hey Koala's built-in filler while tools run
        "background_sound": False,
        "max_call_duration": 600,
        "call_event_webhook": {"webhook_url": f"{PUBLIC_URL}/koala/events/{cid}?k={conv['call_secret']}"},
        "metadata": {"conversation_id": cid},
    }


# ---------------------------------------------------------------- endpoints

@router.post("/config")
def koala_config(payload: dict = Body(...), k: str = Query("")):
    if not _same(k, KOALA_WEBHOOK_SECRET):
        return {"allow": False}
    cid = (payload.get("metadata") or {}).get("conversation_id")
    conv = storage.get_conversation(int(cid)) if str(cid or "").isdigit() else None
    if not conv or conv["ended_at"]:
        return {"allow": False}
    if payload.get("room_name"):
        storage.set_room_name(conv["id"], payload["room_name"])
    return build_config(conv)


def _call(conversation_id: int, secret: str | None, *, open_only: bool = True) -> dict:
    conv = storage.get_conversation(conversation_id)
    if not conv or not _same(secret, conv["call_secret"]):
        raise HTTPException(403, "bad call credentials")
    if open_only and conv["ended_at"]:
        raise HTTPException(409, "call already ended")
    return conv


@router.get("/tools/{conversation_id}/get_project_status")
def tool_status(conversation_id: int, x_call_secret: str | None = Header(None)):
    _call(conversation_id, x_call_secret, open_only=False)
    return live.project_status(conversation_id)


@router.post("/tools/{conversation_id}/request_feature")
def tool_request_feature(conversation_id: int, body: dict = Body(default={}),
                         x_call_secret: str | None = Header(None)):
    _call(conversation_id, x_call_secret)
    return live.request_feature(conversation_id, str(body.get("feature") or ""),
                                str(body.get("client_words") or body.get("feature") or ""))


@router.post("/tools/{conversation_id}/cancel_request")
def tool_cancel_request(conversation_id: int, body: dict = Body(default={}),
                        x_call_secret: str | None = Header(None)):
    _call(conversation_id, x_call_secret)
    return live.cancel_request(conversation_id, body.get("feature"))


@router.post("/events/{conversation_id}")
def call_event(conversation_id: int, payload: dict = Body(default={}), k: str = Query("")):
    """Hey Koala's call_event_webhook. We don't yet know its exact payload, so:
    store a transcript if one is included, and finalize on any end-like event."""
    conv = _call(conversation_id, k, open_only=False)
    event = str(payload.get("event") or payload.get("type") or "call_ended").lower()
    transcript = payload.get("transcript")
    if isinstance(transcript, list) and not conv["ended_at"]:
        storage.save_conversation_lists(conversation_id, transcript=[
            {"role": str(t.get("role", "")), "text": str(t.get("text") or t.get("content") or "")}
            for t in transcript if isinstance(t, dict)])
    if any(w in event for w in ("end", "hang", "complete", "finish")):
        result = change_orders.finalize_conversation(conversation_id)
        log.info("call %s ended: %d change orders", conversation_id, len(result["created"]))
        return {"ok": True, "change_orders": len(result["created"]),
                "already_finalized": result["already_finalized"]}
    return {"ok": True, "ignored_event": event}
