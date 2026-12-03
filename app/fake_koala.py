"""FAKE Hey Koala: a stand-in for the real voice platform, for the practice run.

It plays Hey Koala's part using ONLY the public contract:
  1. create_web_call()  ~ POST /webCall. Stores the webhook_url, returns a room.
  2. On "join" it POSTs our webhook_url (/koala/config) and gets the
     system prompt, first message and tools, exactly like Hey Koala would.
  3. send_text()  ~ one spoken turn. Runs the conversation with an LLM, calls
     OUR tool URLs over HTTP (method/url/headers/parameters from the config),
     and speaks the tool's `say` text.
  4. hang_up()  ~ POSTs our call_event_webhook, including the transcript.

Real swap: delete this file. The browser joins a LiveKit room with the token
from the real POST /webCall, and Hey Koala does steps 2-4 itself.
Audio is handled in the browser (Web Speech API) for the practice run; this
loop only ever sees text.
"""
import json
import logging
import secrets
import threading
from urllib.parse import quote

import httpx

from app import llm_provider

log = logging.getLogger("scopeguard.fake_koala")

TOOL_TIMEOUT = 10        # seconds; real Hey Koala's limit is an open question
HISTORY_TURNS = 12       # keep the prompt small (Groq free tier: 8k tokens/min)
SORRY = "Sorry, could you repeat that?"

_rooms: dict[str, dict] = {}
_lock = threading.Lock()


def create_web_call(participant_name: str, participant_identity: str, webhook_url: str,
                    metadata: dict) -> dict:
    """~ POST /webCall. Then 'joins' immediately, which triggers the config webhook."""
    room_name = f"fake-room-{secrets.token_hex(4)}"
    resp = httpx.post(webhook_url, timeout=10, json={
        "room_name": room_name, "phone_number": "unknown", "metadata": metadata})
    resp.raise_for_status()
    config = resp.json()
    if config.get("allow") is False:
        raise PermissionError("config webhook refused the call")
    first = config.get("first_message", "")
    with _lock:
        _rooms[room_name] = {"config": config, "messages": [], "participant": participant_name,
                             "transcript": [{"role": "assistant", "text": first}] if first else []}
    return {"room_name": room_name, "token": "fake-livekit-token", "agent_name": "fake-koala",
            "first_message": first}


def _functions(tools: list[dict]) -> list[dict]:
    """Turn Hey Koala tool definitions into LLM function schemas."""
    out = []
    for t in tools:
        props, required = {}, []
        for p in t.get("parameters", []):
            props[p["name"]] = {"type": p.get("type", "string"), "description": p.get("description", "")}
            if p.get("required"):
                required.append(p["name"])
        out.append({"name": t["name"], "description": t.get("description", ""),
                    "parameters": {"type": "object", "properties": props, "required": required}})
    return out


def _call_tool(tool: dict, args: dict) -> dict:
    """Call one of OUR tool endpoints over HTTP, the way Hey Koala does."""
    url, params, body = tool["url"], {}, {}
    headers = dict(tool.get("headers") or {})
    for p in tool.get("parameters", []):
        name = p["name"]
        if name not in args or args[name] in (None, ""):
            continue
        where = p.get("location", "body")
        if where == "path":
            url = url.replace("{" + name + "}", quote(str(args[name])))
        elif where == "query":
            params[name] = args[name]
        elif where == "header":
            headers[name] = str(args[name])
        else:
            body[name] = args[name]
    method = tool.get("method", "POST").upper()
    try:
        r = httpx.request(method, url, params=params, headers=headers, timeout=TOOL_TIMEOUT,
                          json=body if method != "GET" else None)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log.warning("tool %s failed: %s", tool["name"], type(e).__name__)
        return {"error": "tool unavailable"}


def send_text(room_name: str, text: str) -> dict:
    """One client turn (text that the browser's speech-to-text produced).
    Returns {"reply": what the agent says, "tools": [names called]}."""
    with _lock:
        room = _rooms.get(room_name)
    if not room:
        raise KeyError("unknown room")
    config = room["config"]
    tools = {t["name"]: t for t in config.get("tools", [])}
    functions = _functions(config.get("tools", []))
    room["messages"].append({"role": "user", "content": text})
    room["transcript"].append({"role": "client", "text": text})

    reply, called = None, []
    for _round in range(3):
        history = room["messages"][-HISTORY_TURNS:]
        while history and history[0]["role"] == "tool":  # never start mid tool-exchange
            history = history[1:]
        try:
            out = llm_provider.chat_turn(config.get("system_prompt", ""), history, functions)
        except llm_provider.LLMError:
            reply = SORRY
            break
        if not out["tool_calls"]:
            reply = reply or out["text"] or SORRY
            break
        room["messages"].append({"role": "assistant", "content": out["text"] or None, "tool_calls": [
            {"id": tc["id"], "type": "function",
             "function": {"name": tc["name"], "arguments": json.dumps(tc["arguments"])}}
            for tc in out["tool_calls"]]})
        says = []
        for tc in out["tool_calls"]:
            tool = tools.get(tc["name"])
            result = _call_tool(tool, tc["arguments"]) if tool else {"error": "unknown tool"}
            called.append(tc["name"])
            room["messages"].append({"role": "tool", "tool_call_id": tc["id"],
                                     "content": json.dumps(result)[:2000]})
            if result.get("say"):
                says.append(result["say"])
        if says:
            # The system prompt tells the agent to speak `say` word for word. The fake
            # loop guarantees it; with real Hey Koala this rests on prompt adherence.
            reply = " ".join(([reply] if reply else []) + says)
            # Only a pure cancel gets another round (the client may have said
            # "no, I meant X" and the model didn't log X yet in the same turn).
            if set(tc["name"] for tc in out["tool_calls"]) != {"cancel_request"}:
                break
    reply = reply or SORRY
    room["messages"].append({"role": "assistant", "content": reply})
    room["transcript"].append({"role": "assistant", "text": reply})
    return {"reply": reply, "tools": called}


def hang_up(room_name: str) -> dict:
    """~ the call ends: POST our call_event_webhook with the transcript."""
    with _lock:
        room = _rooms.pop(room_name, None)
    if not room:
        return {"ok": False}
    hook = (room["config"].get("call_event_webhook") or {}).get("webhook_url")
    if not hook:
        return {"ok": False}
    try:
        r = httpx.post(hook, timeout=60, json={"event": "call_ended", "room_name": room_name,
                                               "transcript": room["transcript"]})
        return r.json()
    except Exception as e:
        log.warning("call_event_webhook failed: %s", type(e).__name__)
        return {"ok": False}
