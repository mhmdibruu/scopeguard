"""Checkpoint 4: the demo script end to end over HTTP (typed chat, no voice).

Needs the server running:   .venv\\Scripts\\python -m uvicorn app.main:app --port 8001
Then:                       .venv\\Scripts\\python scripts\\test_e2e.py
Note: it changes the demo data. Reset afterwards with:  python -m app.seed --reset
"""
import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8001"
c = httpx.Client(base_url=BASE, timeout=60)
FAILS = []


def check(label, ok):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        FAILS.append(label)


def say(cid, text):
    t0 = time.perf_counter()
    r = c.post(f"/api/client/{TOKEN}/calls/{cid}/say", json={"text": text}).json()
    print(f'\n CLIENT: {text}\n AGENT ({time.perf_counter() - t0:.1f}s): {r["reply"]}\n LOGGED: {[t["feature"] for t in r["logged"]]}')
    return r


demo = c.get("/api/demo").json()
TOKEN = demo[0]["projects"][0]["client_link"].split("/")[-1]
HARBOR_TOKEN = demo[1]["projects"][0]["client_link"].split("/")[-1]

print("== Pages load")
for path in ["/", "/agency/northwind", f"/c/{TOKEN}", "/static/style.css"]:
    check(f"GET {path}", c.get(path).status_code == 200)

print("\n== Security of the Koala endpoints")
check("config webhook without the secret is refused", c.post("/koala/config", json={"metadata": {"conversation_id": 1}}).json() == {"allow": False})
check("tool call without the call secret is rejected", c.get("/koala/tools/1/get_project_status").status_code == 403)

print("\n== Demo steps 2-5: one conversation")
start = c.post(f"/api/client/{TOKEN}/calls").json()
cid = start["conversation_id"]
print(f" AGENT: {start['first_message']}")
r = say(cid, "Hi! How's the app going?")
check("status answer uses the sprint board", "eighty" in r["reply"].lower() or "80" in r["reply"])
r = say(cid, "Can you add live GPS tracking for the drivers?")
check("GPS logged", any("gps" in t["feature"].lower() for t in r["logged"]))
r = say(cid, "No wait, I meant push notifications.")
feats = [t["feature"].lower() for t in r["logged"]]
check("GPS cancelled and push notifications logged", not any("gps" in f for f in feats) and any("push" in f for f in feats))
check("a different client can't use this call", c.post(f"/api/client/{HARBOR_TOKEN}/calls/{cid}/say", json={"text": "hi"}).status_code == 404)
end = c.post(f"/api/client/{TOKEN}/calls/{cid}/end").json()
check("end call ok", end["ok"])

agency = c.get("/api/agency/northwind").json()
pending = [co for co in agency["change_orders"] if co["status"] == "pending"]
print(f"\n Slips on Northwind's desk: {[(co['feature_name'], co['estimated_hours'], co['estimated_cost']) for co in pending]}")
check("exactly one Change Order: push notifications", len(pending) == 1 and "push" in pending[0]["feature_name"].lower())
check("cost = hours x $95", abs(pending[0]["estimated_cost"] - pending[0]["estimated_hours"] * 95) < 0.01)
view = c.get(f"/api/client/{TOKEN}").text
check("client sees 'Under review' and no price/hours yet", "under_review" in view and "estimated" not in view)

print("\n== Demo step 6: approve")
co = pending[0]
check("Harbor can't approve Northwind's Change Order", c.post(f"/api/agency/harbor/change-orders/{co['id']}/approve").status_code == 404)
c.post(f"/api/agency/northwind/change-orders/{co['id']}/approve")
reqs = c.get(f"/api/client/{TOKEN}").json()["requests"]
check("client page flips to 'Quote sent · $X'", reqs[0]["label"] == f"Quote sent · ${co['estimated_cost']:,.0f}")

print("\n== Demo step 7: ask again in a new conversation")
cid2 = c.post(f"/api/client/{TOKEN}/calls").json()["conversation_id"]
r = say(cid2, "Could we get push notifications added?")
check("already requested, quote amount spoken in words", not r["logged"] and "dollars" in r["reply"])
c.post(f"/api/client/{TOKEN}/calls/{cid2}/end")

print("\n== Undo button")
cid3 = c.post(f"/api/client/{TOKEN}/calls").json()["conversation_id"]
r = say(cid3, "I'd also love loyalty points for regular customers.")
tag = r["logged"][0] if r["logged"] else None
if tag:
    u = c.post(f"/api/client/{TOKEN}/calls/{cid3}/undo", json={"id": tag["id"]}).json()
    print(f" UNDO: {u['say']}")
    check("Undo removes the tag", u["logged"] == [])
c.post(f"/api/client/{TOKEN}/calls/{cid3}/end")
cos = c.get("/api/agency/northwind").json()["change_orders"]
check("undone request never became a Change Order", not any("loyal" in x["feature_name"].lower() for x in cos))

print("\n== Demo step 8: tenant separation")
harbor = c.get("/api/agency/harbor").json()
check("Harbor sees none of Northwind's Change Orders",
      all(x["project_name"] != "FreshBake Delivery App" for x in harbor["change_orders"]))

print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: {FAILS}'}")
sys.exit(1 if FAILS else 0)
