"""After a call ends: turn the logged requests into Change Orders.

Triggered by the voice platform's end-of-call webhook AND (as a backup) the
client's End button. Whichever arrives first does the work; the second finds
the conversation already ended and does nothing.

The AI writes the reason and the hours estimate. CODE enforces everything that
costs money or could mislead:
  - cancelled requests never become Change Orders
  - duplicates (of past Change Orders, or within the call) are dropped
  - every Change Order must correspond to something actually logged
  - cost = hours x the agency's rate, computed here, never by the model
  - the quoted client words must really be the client's words
"""
import logging

from app import matching, storage
from app.live import active_flagged
from app.llm_provider import LLMError, draft_change_orders

log = logging.getLogger("scopeguard.change_orders")

MIN_HOURS, MAX_HOURS, FALLBACK_HOURS = 1, 400, 8


def _clean_hours(value) -> float:
    try:
        hours = float(value)
    except (TypeError, ValueError):
        return FALLBACK_HOURS
    hours = min(max(hours, MIN_HOURS), MAX_HOURS)
    return round(hours * 2) / 2  # nearest half hour


def requests_to_draft(conv: dict) -> tuple[list[dict], list[dict]]:
    """Pick the logged requests that deserve a Change Order.
    Returns (keep, dropped), where each dropped item says why."""
    existing = [co["feature_name"]
                for co in storage.list_change_orders(conv["agency_id"], conv["project_id"])]
    keep, dropped = [], []
    cancelled_ids = {c["id"] for c in conv["cancelled"]}
    for f in conv["flagged"]:
        if f["id"] in cancelled_ids:
            dropped.append({"feature": f["feature"], "why": "cancelled during the call"})
    for f in active_flagged(conv):
        dup = (matching.best_match(f["feature"], existing)
               or (f.get("sow_item") and matching.best_match(f["sow_item"], existing)))
        same_call = next((k for k in keep
                          if matching.similarity(k["name"], f["feature"]) >= 0.6
                          or (f.get("sow_item") and f.get("sow_item") == k.get("sow_item"))), None)
        if dup:
            dropped.append({"feature": f["feature"], "why": f"already on file as '{dup}'"})
        elif same_call:  # keep the first quote untouched: joined quotes aren't verbatim
            dropped.append({"feature": f["feature"], "why": f"duplicate of '{same_call['name']}' in this call"})
        else:
            keep.append({"name": f["feature"], "client_words": f["client_words"],
                         "sow_item": f.get("sow_item")})
    return keep, dropped


def _genuine_quote(ai_quote: str, req: dict, transcript: list[dict]) -> str:
    """Use the model's quote only if those exact words were really said by the
    client (in the tool call or the transcript). Otherwise use what we stored."""
    said = [req["client_words"]] + [t["text"] for t in transcript if t.get("role") in ("client", "user")]
    q = (ai_quote or "").strip().strip('"')
    if q and any(q.lower() in s.lower() for s in said):
        return q
    return req["client_words"]


def finalize_conversation(conversation_id: int) -> dict:
    """Idempotent. Returns what was created and what was dropped, and why."""
    if not storage.mark_conversation_ended(conversation_id):
        return {"already_finalized": True, "created": [], "dropped": []}

    conv = storage.get_conversation(conversation_id)
    project = storage.get_project(conv["agency_id"], conv["project_id"])
    agency = storage.get_agency(conv["agency_id"])
    keep, dropped = requests_to_draft(conv)
    if not keep:
        return {"already_finalized": False, "created": [], "dropped": dropped}

    try:
        drafts = draft_change_orders(project["phase"], project["sow_text"], keep, conv["transcript"])
    except LLMError:
        log.warning("drafting failed for conversation %s; using fallbacks", conversation_id)
        drafts = []

    # Match each draft back to a REAL logged request (exact name, else fuzzy).
    names = [r["name"] for r in keep]
    by_name: dict[str, dict] = {}
    for d in drafts:
        name = d.get("feature_name", "")
        target = name if name in names else matching.best_match(name, names, threshold=0.5)
        if target is None:
            dropped.append({"feature": name, "why": "AI invented a feature that was never logged"})
        elif target not in by_name:  # first draft for a request wins
            by_name[target] = d

    created = []
    for req in keep:
        d = by_name.get(req["name"])
        if d:
            hours = _clean_hours(d.get("estimated_hours"))
            reason = (d.get("reason") or "").strip() or f"Not part of the signed {project['phase']} SOW."
            quote = _genuine_quote(d.get("client_quote"), req, conv["transcript"])
        else:  # model skipped it or was down: still create it, clearly marked for review
            hours = FALLBACK_HOURS
            reason = (f"Not part of the signed {project['phase']} SOW. "
                      f"Automatic estimate unavailable; please review the hours.")
            quote = req["client_words"]
        cost = round(hours * agency["hourly_rate"], 2)  # money math in code, never the LLM
        co_id = storage.create_change_order(conv["agency_id"], conv["project_id"], conversation_id,
                                            req["name"], reason, hours, cost, quote)
        created.append({"id": co_id, "feature": req["name"], "hours": hours, "cost": cost,
                        "reason": reason, "quote": quote})
    return {"already_finalized": False, "created": created, "dropped": dropped}
