"""LLM adapter: the ONLY file that talks to an AI model.

Today: Groq (OpenAI-compatible API) or a keyword-based mock.
At the hackathon: swap `_raw_tool_call()` to AWS Bedrock's Converse API.
Nothing outside this file knows which provider is used.

Every AI job asks the model to fill in a "tool" (a JSON-schema form) instead
of writing free text, and we validate what comes back. If it's invalid we
retry ONCE with a nudge; if that fails too we raise LLMError and the caller
fails soft ("Sorry, could you repeat that?") instead of crashing the call.
"""
import json
import logging
import time

from app import matching
from app.config import GROQ_API_KEY, GROQ_MODEL, LLM_MODE

log = logging.getLogger("scopeguard.llm")


class LLMError(Exception):
    """The model didn't give us a usable structured answer (after one retry)."""


# =====================================================================
# Provider plumbing (this is the part that changes for Bedrock)
# =====================================================================

_client = None


def _groq():
    global _client
    if _client is None:
        from openai import OpenAI
        _client = OpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1",
                         timeout=12, max_retries=0)
    return _client


def _raw_tool_call(system: str, messages: list[dict], tool: dict, effort: str) -> dict:
    """Send one request that FORCES the model to call `tool`; return its
    arguments as a dict. Raises on any problem."""
    resp = _groq().chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "system", "content": system}, *messages],
        tools=[{"type": "function", "function": tool}],
        tool_choice={"type": "function", "function": {"name": tool["name"]}},
        reasoning_effort=effort,      # "low" for live turns, keeps them fast
        temperature=0.2,
    )
    calls = resp.choices[0].message.tool_calls or []
    if not calls:
        raise ValueError("model did not call the tool")
    return json.loads(calls[0].function.arguments)


def _validate(value, schema: dict, path: str = "$") -> None:
    """Tiny JSON-schema checker for the subset we use. Raises ValueError."""
    types = schema.get("type")
    types = types if isinstance(types, list) else [types]
    py = {"object": dict, "array": list, "string": str, "number": (int, float),
          "integer": int, "boolean": bool, "null": type(None)}
    if not any(isinstance(value, py[t]) for t in types if t):
        raise ValueError(f"{path}: expected {types}, got {type(value).__name__}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                raise ValueError(f"{path}: missing '{key}'")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                _validate(value[key], sub, f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            _validate(item, schema["items"], f"{path}[{i}]")


def _rate_limit_wait(e: Exception) -> float | None:
    """If `e` is a rate-limit error, how many seconds the provider asks us to wait."""
    if getattr(e, "status_code", None) != 429:
        return None
    try:
        return float(e.response.headers.get("retry-after", 2))
    except Exception:
        return 2.0


def structured_call(system: str, user: str, tool: dict, effort: str = "low",
                    max_wait: float = 3.0) -> dict:
    """Ask for `tool` to be filled in; validate; retry once.
    - bad answer (invalid JSON / schema): retry with a nudge message
    - rate limited: wait what the provider asks (if <= max_wait), then retry
    - other errors (network...): plain retry"""
    messages = [{"role": "user", "content": user}]
    for attempt in (1, 2):
        try:
            args = _raw_tool_call(system, messages, tool, effort)
            _validate(args, tool["parameters"])
            return args
        except ValueError as e:  # the model's answer was unusable
            log.warning("%s attempt %d: bad answer: %s", tool["name"], attempt, e)
            messages = messages + [{"role": "user", "content":
                f"Your last answer was not a valid call to {tool['name']} ({e}). "
                f"Call {tool['name']} now with arguments that match its schema exactly."}]
        except Exception as e:  # provider/network problem; short message, no secrets
            wait = _rate_limit_wait(e)
            log.warning("%s attempt %d: %s%s", tool["name"], attempt, type(e).__name__,
                        f" (rate limited, retry in {wait:.1f}s)" if wait is not None else "")
            if wait is not None:
                if wait > max_wait or attempt == 2:
                    break
                time.sleep(wait)
    raise LLMError(f"{tool['name']} failed")


def use_mock() -> bool:
    return LLM_MODE == "mock"


# =====================================================================
# AI job 1 (LIVE, fast): classify one request against the SOW
# =====================================================================

CLASSIFY_TOOL = {
    "name": "record_scope_decision",
    "description": "Record the scope verdict for each feature the client asked for.",
    "parameters": {
        "type": "object",
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "description": "One entry per distinct feature requested. Empty if none.",
                "items": {
                    "type": "object",
                    "required": ["feature_name", "verdict", "sow_item", "existing_request"],
                    "properties": {
                        "feature_name": {"type": "string",
                                         "description": "Short plain name, 2-6 words, e.g. 'Push notifications'."},
                        "verdict": {"type": "string",
                                    "enum": ["in_scope", "out_of_scope", "already_requested"]},
                        "sow_item": {"type": ["string", "null"],
                                     "description": "Exact text of the matching INCLUDED or EXCLUDED line, or null."},
                        "existing_request": {"type": ["string", "null"],
                                             "description": "Exact name from ON FILE if it is the same feature, else null."},
                    },
                },
            }
        },
    },
}

CLASSIFY_SYSTEM = """You are the scope checker for a software agency. A client is on a call \
about their project. Decide, for each feature they are asking for, whether the signed \
Statement of Work already covers it.

Rules:
- in_scope: only if an INCLUDED line clearly covers it. Put that line in sow_item.
- already_requested: it is the same feature as something in ON FILE. Put that exact name \
in existing_request.
- out_of_scope: everything else, including features the SOW never mentions. If an \
EXCLUDED line matches, put it in sow_item.
- One sentence can contain several features: return one item per feature.
- Questions about progress, greetings or chit-chat are not feature requests. Return no items.
Always answer by calling record_scope_decision."""


def classify_request(feature: str, client_words: str, included: list[str],
                     excluded: list[str], on_file: list[str]) -> list[dict]:
    """Returns [{feature_name, verdict, sow_item, existing_request}].
    The AI only LABELS; live.py validates the labels and writes what to say."""
    if use_mock():
        return _mock_classify(feature, client_words, included, excluded, on_file)
    user = (f"INCLUDED: {json.dumps(included)}\n"
            f"EXCLUDED: {json.dumps(excluded)}\n"
            f"ON FILE: {json.dumps(on_file)}\n"
            f"Feature as summarised by the assistant: {feature!r}\n"
            f"Client's exact words: {client_words!r}")
    return structured_call(CLASSIFY_SYSTEM, user, CLASSIFY_TOOL, effort="low")["items"]


def _mock_classify(feature, client_words, included, excluded, on_file):
    """Keyword stand-in so the app works with no API key at all."""
    text = f"{feature} {client_words}"
    items = []
    for sow_list, verdict in ((included, "in_scope"), (excluded, "out_of_scope")):
        for line in sow_list:
            if matching.tokens(line) & matching.tokens(text):
                items.append({"feature_name": line, "verdict": verdict,
                              "sow_item": line, "existing_request": None})
    if not items and feature.strip():
        items.append({"feature_name": feature.strip().capitalize(), "verdict": "out_of_scope",
                      "sow_item": None, "existing_request": None})
    for it in items:
        dup = matching.best_match(it["feature_name"], on_file)
        if dup and it["verdict"] != "in_scope":
            it.update(verdict="already_requested", existing_request=dup)
    return items


# =====================================================================
# AI job 2 (AFTER the call, thorough): draft Change Orders
# =====================================================================

DRAFT_TOOL = {
    "name": "draft_change_orders",
    "description": "Draft one Change Order per requested feature.",
    "parameters": {
        "type": "object",
        "required": ["change_orders"],
        "properties": {
            "change_orders": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["feature_name", "reason", "estimated_hours", "client_quote"],
                    "properties": {
                        "feature_name": {"type": "string",
                                         "description": "Copy the feature name EXACTLY as given in REQUESTS."},
                        "reason": {"type": "string",
                                   "description": "1-2 sentences for the agency PM: why this is outside the signed SOW, citing it."},
                        "estimated_hours": {"type": "number",
                                            "description": "Realistic engineering hours incl. design, build, test."},
                        "client_quote": {"type": "string",
                                         "description": "The client's own words asking for it, copied verbatim from the input."},
                    },
                },
            }
        },
    },
}

DRAFT_SYSTEM = """You prepare Change Orders for a software agency after a client call. \
Each REQUEST below was logged during the call as outside the signed Statement of Work.

For every request, write:
- reason: one or two sentences for the project manager explaining why it falls outside \
the SOW. Cite the SOW (e.g. "Excluded in Phase 1: live GPS driver tracking" or "Not \
mentioned in the Phase 1 deliverables").
- estimated_hours: an honest estimate for a small agency team, covering design, build, \
testing and review. Do not pad.
- client_quote: the client's own words, copied exactly from the input. Never paraphrase.
Return exactly one Change Order per request, keeping each feature_name exactly as given. \
Do not add features that are not in REQUESTS. Do not calculate prices."""

# Mock hour estimates, by matching keyword token (see matching.tokens).
_MOCK_HOURS = {"tracking": 40, "native": 120, "notify": 16, "loyalty": 24,
               "multilanguage": 30, "payment": 20, "login": 10}


def draft_change_orders(phase: str, sow_text: str, requests: list[dict],
                        transcript: list[dict]) -> list[dict]:
    """requests = [{name, client_words, sow_item}]. Returns the model's drafts;
    change_orders.py validates them and does all the money math."""
    if use_mock():
        out = []
        for r in requests:
            toks = matching.tokens(r["name"])
            hours = next((h for k, h in _MOCK_HOURS.items() if k in toks), 12)
            reason = (f"Excluded in {phase}: {r['sow_item']}." if r.get("sow_item")
                      else f"Not listed in the {phase} deliverables.")
            out.append({"feature_name": r["name"], "reason": reason,
                        "estimated_hours": hours, "client_quote": r["client_words"]})
        return out
    lines = "\n".join(f"- {r['name']!r}: client said {r['client_words']!r}" for r in requests)
    convo = "\n".join(f"{t['role']}: {t['text']}" for t in transcript[-40:]) or "(not available)"
    user = (f"PHASE: {phase}\n\nSIGNED SOW:\n{sow_text}\n\nREQUESTS:\n{lines}\n\n"
            f"CALL TRANSCRIPT:\n{convo}")
    return structured_call(DRAFT_SYSTEM, user, DRAFT_TOOL, effort="medium",
                           max_wait=20)["change_orders"]  # after the call: we can afford to wait


# =====================================================================
# Fake-Koala only: the voice agent's own conversational turn.
# (With real Hey Koala, ITS LLM does this; this function is then unused.)
# =====================================================================

def chat_turn(system: str, messages: list[dict], functions: list[dict]) -> dict:
    """One turn of tool-using chat (OpenAI message format).
    Returns {"text": str, "tool_calls": [{"id", "name", "arguments": dict}]}."""
    if use_mock():
        return _mock_chat(messages, functions)
    for attempt in (1, 2):
        try:
            # Short timeout: on a live call, a fast "sorry" beats a long silence.
            resp = _groq().with_options(timeout=8).chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "system", "content": system}, *messages],
                tools=[{"type": "function", "function": f} for f in functions],
                tool_choice="auto", reasoning_effort="low", temperature=0.3,
            )
            msg = resp.choices[0].message
            return {"text": (msg.content or "").strip(),
                    "tool_calls": [{"id": tc.id, "name": tc.function.name,
                                    "arguments": json.loads(tc.function.arguments or "{}")}
                                   for tc in (msg.tool_calls or [])]}
        except Exception as e:
            wait = _rate_limit_wait(e)
            log.warning("chat_turn attempt %d: %s", attempt, type(e).__name__)
            if attempt == 2 or (wait is not None and wait > 3):
                break
            time.sleep(wait or 0.3)
    raise LLMError("chat_turn failed")


_STATUS_WORDS = ("how's", "how is", "status", "progress", "going", "update", "where are we",
                 "when will", "done yet", "finished")
_CANCEL_WORDS = ("cancel", "not what i said", "scratch that", "undo", "no wait", "never mind",
                 "remove that", "take that back", "forget that")
_REQUEST_WORDS = ("add", "can you", "could you", "would like", "i'd like", "want", "need",
                  "build", "include", "what about", "how about", "also", "meant")


def _mock_chat(messages, functions):
    names = {f["name"] for f in functions}
    last = messages[-1]
    if last.get("role") != "user":  # tool results came back: nothing more to do
        return {"text": "", "tool_calls": []}
    text = last["content"]
    low = text.lower()
    calls = []
    if any(w in low for w in _CANCEL_WORDS) and "cancel_request" in names:
        calls.append(("cancel_request", {}))
        if " meant " in f" {low} ":
            feature = text[low.index("meant") + 5:].strip(" .!?")
            calls.append(("request_feature", {"feature": feature, "client_words": text}))
    elif any(w in low for w in _STATUS_WORDS) and "get_project_status" in names:
        calls.append(("get_project_status", {}))
    elif any(w in low for w in _REQUEST_WORDS) and "request_feature" in names:
        calls.append(("request_feature", {"feature": text, "client_words": text}))
    if not calls:
        return {"text": "I can tell you how the project is going, or note down anything new "
                        "you'd like. What would you like to know?", "tool_calls": []}
    return {"text": "", "tool_calls": [{"id": f"mock{i}", "name": n, "arguments": a}
                                        for i, (n, a) in enumerate(calls)]}


# =====================================================================
# AI job 3 (onboarding): extract scope from an uploaded SOW
# =====================================================================

EXTRACT_TOOL = {
    "name": "record_sow_scope",
    "description": "Record the scope found in a Statement of Work.",
    "parameters": {
        "type": "object",
        "required": ["project_name", "client_name", "phase", "included", "excluded"],
        "properties": {
            "project_name": {"type": "string", "description": "Name of the product/project being built."},
            "client_name": {"type": "string", "description": "The client company paying for the work."},
            "phase": {"type": "string", "description": "Phase or milestone name, e.g. 'Phase 1'. Use 'Phase 1' if none is stated."},
            "included": {"type": "array", "items": {"type": "string"},
                         "description": "Deliverables explicitly IN scope, one short line each (max 8 words), using the SOW's own wording."},
            "excluded": {"type": "array", "items": {"type": "string"},
                         "description": "Items explicitly OUT of scope or deferred, one short line each, using the SOW's own wording."},
        },
    },
}

EXTRACT_SYSTEM = """You read Statements of Work for a software agency and pull out the scope \
so it can be checked automatically during client calls.

- included: only deliverables the SOW commits to in this phase. One feature per line, short, \
in the SOW's own words. Split combined bullets ("cart and payments") only if they are clearly \
separate features.
- excluded: only items the SOW explicitly lists as out of scope, excluded, deferred or future \
phase. Do not invent exclusions.
- Ignore payment terms, timelines, legal clauses and signatures.
Always answer by calling record_sow_scope."""


def extract_sow(sow_text: str) -> dict:
    """Returns {project_name, client_name, phase, included, excluded}.
    onboarding.py checks every item against the SOW text before the agency sees it."""
    if use_mock():
        return _mock_extract(sow_text)
    return structured_call(EXTRACT_SYSTEM, f"STATEMENT OF WORK:\n{sow_text}", EXTRACT_TOOL,
                           effort="medium", max_wait=20)


def _mock_extract(text: str) -> dict:
    """Keyword stand-in: reads bullet lists under 'in scope' / 'out of scope' style headings."""
    import re
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    included, excluded, bucket = [], [], None
    project = client = ""
    for i, line in enumerate(lines):
        low = line.lower()
        if not project and "statement of work" in low:
            rest = re.sub(r"(?i).*statement of work[:\s-]*", "", line).strip()
            project = rest or (lines[i + 1] if i + 1 < len(lines) else "")
            project = re.sub(r"(?i)\s*[-:,]\s*phase\s*\d+.*$", "", project).strip()
        m = re.search(r"\bfor ([A-Z][\w&' .]+?)\.?$", line) or re.search(r"(?i)\bclient:\s*([^.]+)", line)
        if m and not client:
            client = m.group(1).strip()
        bullet = re.match(r"^[-*•·]\s+(.*)", line)   # -, *, bullet, middle dot
        if bullet and bucket is not None:
            bucket.append(bullet.group(1))
            continue
        if re.search(r"(out of scope|excluded|not included|future phase)", low):
            bucket = excluded
        elif re.search(r"(in scope|included|deliverables|scope of work)", low):
            bucket = included
        else:
            bucket = None   # any other heading/paragraph ends the list
    phase = re.search(r"\bphase\s*\d+\b", text, re.I)
    return {"project_name": project or "New project", "client_name": client,
            "phase": phase.group(0).title() if phase else "Phase 1",
            "included": included, "excluded": excluded}
