"""What happens INSIDE a call when the voice agent uses one of our tools.

The three tool endpoints (get_project_status, request_feature, cancel_request)
are thin HTTP wrappers around these functions.

Golden rule from the prototype: the AI only LABELS. Code checks every label
against what's really on file, and CODE writes the exact sentence to speak
(the `say` field). The model often labels a duplicate correctly but still says
"I'll log it", so we never let it phrase money-related outcomes itself.
"""
import uuid

from app import matching, storage
from app.llm_provider import LLMError, classify_request
from app.speech import dollars, join_and, number_words

SORRY = "Sorry, could you repeat that?"


# ---------- helpers ----------

def spoken(name: str) -> str:
    """Make a feature name safe to read aloud. Casing is kept as-is: voices
    ignore it, and lowercasing broke proper nouns ('Spanish' -> 'spanish')."""
    return (name or "").replace(" + ", " and ").replace("/", " or ")  # TTS reads symbols badly


def active_flagged(conv: dict) -> list[dict]:
    """Requests logged in this call that haven't been cancelled."""
    cancelled_ids = {c["id"] for c in conv["cancelled"]}
    return [f for f in conv["flagged"] if f["id"] not in cancelled_ids]


def on_file(conv: dict) -> list[dict]:
    """Everything already requested for this project: Change Orders from past
    calls plus what's been logged so far in this call."""
    entries = []
    for co in storage.list_change_orders(conv["agency_id"], conv["project_id"]):
        approved = co["status"] == "approved"
        entries.append({"name": co["feature_name"],
                        "status": "quote_sent" if approved else "under_review",
                        "quote": co["estimated_cost"] if approved else None})
    for f in active_flagged(conv):
        entries.append({"name": f["feature"], "status": "this_call", "quote": None})
    return entries


def _load(conversation_id: int) -> tuple[dict, dict]:
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise LookupError("conversation not found")
    project = storage.get_project(conv["agency_id"], conv["project_id"])
    return conv, project


# ---------- tool: get_project_status ----------

def project_status(conversation_id: int) -> dict:
    conv, project = _load(conversation_id)
    tasks = storage.list_tasks(conv["agency_id"], conv["project_id"])
    if not tasks:
        return {"say": "There are no tasks on the board yet, so I don't have progress to share.",
                "tasks": []}
    parts, notes = [], []
    for t in tasks:
        name = spoken(t["name"])
        if t["status"] == "Completed" or t["progress"] >= 100:
            parts.append(f"the {name} is finished")
        elif t["progress"] > 0 or t["status"] == "In Progress":
            parts.append(f"the {name} is {number_words(t['progress'])} percent done")
            if t["note"]:
                notes.append(f"On the {name}: {t['note'].rstrip('.')}.")
        else:
            parts.append(f"the {name} hasn't started yet")
    say = f"Here's where things stand: {join_and(parts)}. " + " ".join(notes)
    return {"say": say.strip(),
            "tasks": [{k: t[k] for k in ("name", "status", "progress", "note")} for t in tasks]}


# ---------- tool: request_feature ----------

def request_feature(conversation_id: int, feature: str, client_words: str) -> dict:
    conv, project = _load(conversation_id)
    files = on_file(conv)
    file_names = [f["name"] for f in files]
    included, excluded = project["included"], project["excluded"]

    try:
        items = classify_request(feature or "", client_words or "", included, excluded, file_names)
    except LLMError:
        return {"say": SORRY, "logged": [], "already": [], "in_scope": []}

    logged, already, in_scope, seen = [], [], [], set()
    flagged = list(conv["flagged"])

    for it in items:
        name = (it.get("feature_name") or feature or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        verdict = it.get("verdict")

        # 1. The SOW line the model cites must really exist, and decides the verdict.
        sow_item = it.get("sow_item") if it.get("sow_item") in included + excluded else None
        if sow_item in included:
            verdict = "in_scope"
        elif verdict == "in_scope":
            verdict = "out_of_scope"  # "in scope" with no INCLUDED line backing it: not trusted

        # 2. Duplicates are decided by code, against what's REALLY on file.
        existing = it.get("existing_request") if it.get("existing_request") in file_names else None
        if not existing and verdict != "in_scope":
            existing = (matching.best_match(name, file_names)
                        or (sow_item and matching.best_match(sow_item, file_names)))
        if verdict == "already_requested" and not existing:
            verdict = "out_of_scope"  # model claimed a duplicate that isn't on file
        if existing and verdict != "in_scope":
            verdict = "already_requested"

        if verdict == "in_scope":
            in_scope.append(sow_item or name)
        elif verdict == "already_requested":
            already.append(next(f for f in files if f["name"] == existing))
        else:
            entry = {"id": uuid.uuid4().hex[:8], "feature": name, "sow_item": sow_item,
                     "client_words": client_words, "at": storage.now_iso()}
            flagged.append(entry)
            files.append({"name": name, "status": "this_call", "quote": None})
            file_names.append(name)
            logged.append(entry)

    if logged:
        storage.save_conversation_lists(conversation_id, flagged=flagged)

    return {"say": _feature_say(project["phase"], logged, already, in_scope),
            "logged": [{"id": e["id"], "feature": e["feature"]} for e in logged],
            "already": [a["name"] for a in already],
            "in_scope": in_scope}


def _feature_say(phase: str, logged: list, already: list, in_scope: list) -> str:
    """Code-written sentence. Always repeats the feature name back, so the
    client can catch a speech-recognition mistake."""
    if not (logged or already or in_scope):
        return "Which feature would you like me to look into?"
    out = []
    if in_scope:
        names = join_and([spoken(n) for n in in_scope])
        out.append(f"Good news: {names} {'is' if len(in_scope) == 1 else 'are'} "
                   f"already included in your {phase} plan.")
    for a in already:
        n = spoken(a["name"])
        if a["status"] == "quote_sent":
            out.append(f"You've already requested {n}, and a quote of {dollars(a['quote'])} "
                       f"has been sent to you.")
        elif a["status"] == "under_review":
            out.append(f"{n[:1].upper() + n[1:]} is already on file and under review with your "
                       f"project manager, so there's no price yet.")
        else:
            out.append(f"I've already logged {n} in this call.")
    if logged:
        names = join_and([spoken(e["feature"]) for e in logged])
        many = len(logged) > 1
        out.append(f"{'Those are' if many else 'That is'} outside your {phase} plan, so I've "
                   f"logged {'change requests' if many else 'a change request'} for {names}. "
                   f"Your project manager will review {'them' if many else 'it'} and send you a quote.")
    return " ".join(out)


# ---------- tool: cancel_request ----------

def cancel_request(conversation_id: int, feature: str | None = None,
                   flagged_id: str | None = None) -> dict:
    """Cancel a request logged in THIS call: by id (the UI's Undo button), by
    name ("cancel the map one"), or by default the most recent one."""
    conv, _ = _load(conversation_id)
    active = active_flagged(conv)
    if not active:
        return {"say": "There's nothing logged in this call to cancel.", "cancelled": None}

    if flagged_id:
        target = next((f for f in active if f["id"] == flagged_id), None)
    elif feature and feature.strip():
        match = matching.best_match(feature, [f["feature"] for f in active], threshold=0.5)
        target = next((f for f in reversed(active) if f["feature"] == match), None)
    else:
        target = active[-1]

    if not target:
        names = join_and([spoken(f["feature"]) for f in active])
        return {"say": f"I can't find that request in this call. So far I've logged {names}. "
                       f"Which one should I cancel?", "cancelled": None}

    cancelled = conv["cancelled"] + [{"id": target["id"], "feature": target["feature"],
                                      "at": storage.now_iso()}]
    storage.save_conversation_lists(conversation_id, cancelled=cancelled)
    return {"say": f"Okay, I've cancelled the change request for {spoken(target['feature'])}.",
            "cancelled": {"id": target["id"], "feature": target["feature"]}}
