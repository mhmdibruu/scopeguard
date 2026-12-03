"""Checkpoint 3: post-call Change Order drafting + every code-level safety net.

Run:   .venv\\Scripts\\python scripts\\test_change_orders.py     (Groq if a key is set)
       set LLM_MODE=mock  then run again                       (no key needed)
Uses a throwaway database.
"""
import os
import sys
import tempfile
import threading
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

from app import change_orders, live, llm_provider, storage  # noqa: E402
from app.config import LLM_MODE  # noqa: E402
from app.seed import seed  # noqa: E402

FAILS = []


def check(label, ok):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        FAILS.append(label)


def show(result):
    for c in result["created"]:
        print(f"   + {c['feature']}: {c['hours']} h -> ${c['cost']:,.0f}\n"
              f"       reason: {c['reason']}\n       quote:  \"{c['quote']}\"")
    for d in result["dropped"]:
        print(f"   - {d['feature']}: dropped ({d['why']})")


def inject_flag(conv_id, feature, words):
    """Simulate a request logged without going through live.py's checks."""
    conv = storage.get_conversation(conv_id)
    storage.save_conversation_lists(conv_id, flagged=conv["flagged"] + [
        {"id": uuid.uuid4().hex[:8], "feature": feature, "sow_item": None,
         "client_words": words, "at": storage.now_iso()}])


def new_call():
    return storage.create_conversation(NW["id"], FB["id"])["id"]


def main():
    global NW, FB
    seed()
    NW = storage.get_agency_by_slug("northwind")
    FB = storage.list_projects(NW["id"])[0]
    rate = NW["hourly_rate"]
    print(f"LLM mode: {LLM_MODE}   rate: ${rate}/h")

    # An earlier call already left a pending Change Order for dark mode.
    storage.create_change_order(NW["id"], FB["id"], None, "Dark mode", "Not in SOW", 10, 950, "dark mode pls")

    print("\n[A] A realistic call")
    cid = new_call()
    live.request_feature(cid, "live GPS tracking for drivers", "Can you add live GPS tracking for the drivers?")
    live.cancel_request(cid)
    live.request_feature(cid, "push notifications", "No wait, I meant push notifications")
    live.request_feature(cid, "loyalty points and Spanish language",
                         "Could you also add loyalty points and a Spanish version of the app?")
    inject_flag(cid, "Dark mode theme", "and a dark mode theme")             # duplicate of past CO
    inject_flag(cid, "Push notification alerts", "push alerts on my phone")  # duplicate within call
    r = change_orders.finalize_conversation(cid)
    show(r)
    feats = [c["feature"].lower() for c in r["created"]]
    check("cancelled GPS request did NOT become a Change Order", not any("gps" in f for f in feats))
    check("dark mode (already on file) dropped", not any("dark" in f for f in feats))
    check("push notifications appears exactly once", sum("notif" in f for f in feats) == 1)
    check("loyalty + Spanish drafted (3 Change Orders total)", len(r["created"]) == 3)
    check("cost == hours x rate, computed in code",
          all(abs(c["cost"] - c["hours"] * rate) < 0.01 for c in r["created"]))
    words_said = " ".join(f["client_words"] for f in storage.get_conversation(cid)["flagged"]).lower()
    check("every quote is the client's real words", all(c["quote"].lower() in words_said for c in r["created"]))

    print("\n[B] Idempotency: End button + hang-up webhook both fire")
    r2 = change_orders.finalize_conversation(cid)
    check("second finalize does nothing", r2["already_finalized"] and not r2["created"])
    cid2 = new_call()
    live.request_feature(cid2, "referral program", "Could we add a referral program?")
    results = []
    threads = [threading.Thread(target=lambda: results.append(change_orders.finalize_conversation(cid2)))
               for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    check("5 simultaneous finalizes -> exactly one did the work",
          sum(not x["already_finalized"] for x in results) == 1
          and len([c for c in storage.list_change_orders(NW["id"], FB["id"]) if c["conversation_id"] == cid2]) == 1)

    print("\n[C] The AI misbehaves (invented feature, fake quote, silly hours, skipped item)")
    cid3 = new_call()
    inject_flag(cid3, "Gift cards", "can customers buy gift cards?")
    inject_flag(cid3, "Table booking", "let people book a table")
    real = change_orders.draft_change_orders
    change_orders.draft_change_orders = lambda *a, **k: [
        {"feature_name": "Gift cards", "reason": "Not in SOW.", "estimated_hours": 10000,
         "client_quote": "Please build gift cards for free", "estimated_cost": 1},
        {"feature_name": "Blockchain rewards", "reason": "x", "estimated_hours": 50, "client_quote": "x"},
    ]
    r = change_orders.finalize_conversation(cid3)
    change_orders.draft_change_orders = real
    show(r)
    gc = next(c for c in r["created"] if c["feature"] == "Gift cards")
    check("absurd hours clamped to 400", gc["hours"] == 400)
    check("AI's price ignored; cost = 400 x rate", gc["cost"] == 400 * rate)
    check("fabricated quote replaced with real words", gc["quote"] == "can customers buy gift cards?")
    check("invented 'Blockchain rewards' never created", all("Blockchain" not in c["feature"] for c in r["created"]))
    check("skipped 'Table booking' still created with fallback estimate",
          any(c["feature"] == "Table booking" and "review" in c["reason"] for c in r["created"]))

    print("\n[D] The AI is down")
    cid4 = new_call()
    inject_flag(cid4, "Catering orders", "can you add catering orders?")
    saved = llm_provider.LLM_MODE
    change_orders.draft_change_orders = lambda *a, **k: (_ for _ in ()).throw(llm_provider.LLMError("down"))
    r = change_orders.finalize_conversation(cid4)
    change_orders.draft_change_orders = real
    show(r)
    check("Change Order still created, marked for review", len(r["created"]) == 1 and "review" in r["created"][0]["reason"])

    print("\n[E] A call with no requests")
    r = change_orders.finalize_conversation(new_call())
    check("nothing created", not r["created"])

    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: {FAILS}'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
