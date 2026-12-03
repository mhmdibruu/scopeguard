"""Checkpoint 2: typed messages through the live tools (no voice, no server).

Run:   .venv\\Scripts\\python scripts\\test_live.py          (uses Groq if a key is set)
       set LLM_MODE=mock  then run again                    (keyword mock, no key)

Uses a throwaway database, so the demo data is never touched.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

from app import llm_provider, live, storage  # noqa: E402  (after DB_PATH is set)
from app.config import LLM_MODE  # noqa: E402
from app.seed import seed  # noqa: E402

FAILS = []


def check(label, ok):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        FAILS.append(label)


def turn(conv_id, words, feature=None, kind="request"):
    t0 = time.perf_counter()
    if kind == "status":
        r = live.project_status(conv_id)
    elif kind == "cancel":
        r = live.cancel_request(conv_id, feature)
    else:
        r = live.request_feature(conv_id, feature or words, words)
    ms = (time.perf_counter() - t0) * 1000
    print(f'\nCLIENT: "{words}"\n  SAY ({ms:.0f} ms): {r["say"]}')
    return r


def main():
    seed()
    print(f"LLM mode: {LLM_MODE}")
    nw = storage.get_agency_by_slug("northwind")
    fb = storage.list_projects(nw["id"])[0]
    cid = storage.create_conversation(nw["id"], fb["id"])["id"]

    r = turn(cid, "How's the app going?", kind="status")
    check("status mentions eighty percent", "eighty percent" in r["say"])

    r = turn(cid, "Can you add live GPS tracking for the drivers?", "live GPS tracking for drivers")
    check("GPS logged as out of scope", len(r["logged"]) == 1)
    check("feature name repeated back", "gps" in r["say"].lower())

    r = turn(cid, "No wait, that's not what I said. Cancel that.", kind="cancel")
    check("most recent request cancelled", r["cancelled"] and "GPS" in r["cancelled"]["feature"].upper())

    r = turn(cid, "I meant push notifications", "push notifications")
    check("push notifications logged", len(r["logged"]) == 1)

    r = turn(cid, "Could you also add loyalty points and a Spanish version of the app?",
             "loyalty points and Spanish language")
    check("two features logged from one sentence", len(r["logged"]) == 2)

    r = turn(cid, "Can customers pay by card at checkout?", "card payments at checkout")
    check("card payments recognised as in scope", len(r["in_scope"]) == 1 and not r["logged"])

    r = turn(cid, "And push notifications, don't forget those", "push notifications")
    check("same-call duplicate not logged twice", not r["logged"] and r["already"])

    r = turn(cid, "Cancel the dark mode one", "dark mode", kind="cancel")
    check("cancelling something never logged is refused", r["cancelled"] is None)

    # A past call already produced an APPROVED Change Order for GPS tracking.
    co = storage.create_change_order(nw["id"], fb["id"], None, "Live GPS driver tracking",
                                     "Excluded in SOW", 20, 20 * 95, "add GPS")
    storage.approve_change_order(nw["id"], co)
    r = turn(cid, "Can we get GPS tracking for the drivers?", "GPS driver tracking")
    check("approved duplicate quotes the price in words",
          not r["logged"] and "one thousand nine hundred dollars" in r["say"])

    r = turn(cid, "What about a dark mode?", "dark mode")
    check("unlisted feature is out of scope and logged", len(r["logged"]) == 1)

    conv = storage.get_conversation(cid)
    active = [f["feature"] for f in live.active_flagged(conv)]
    print(f"\nActive requests at end of call: {active}")
    check("GPS not active (cancelled)", not any("gps" in a.lower() for a in active))

    # ----- safety nets: retry once, then fail soft -----
    if LLM_MODE != "mock":
        real = llm_provider._raw_tool_call
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("simulated garbage JSON")
            return real(*a, **k)

        llm_provider._raw_tool_call = flaky
        r = turn(cid, "Can you add a referral program?", "referral program")
        check("recovers after one bad answer (retry with nudge)", calls["n"] == 2 and r["logged"])

        llm_provider._raw_tool_call = lambda *a, **k: (_ for _ in ()).throw(ValueError("down"))
        r = turn(cid, "Can you add a referral program?", "referral program")
        check("fails soft when the model is down", r["say"] == live.SORRY)
        llm_provider._raw_tool_call = real

    print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: {FAILS}'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
