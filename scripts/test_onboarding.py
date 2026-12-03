"""Checkpoint 6: onboarding (SOW PDF/paste -> AI extraction -> review -> project + client link).

Run:   .venv\\Scripts\\python scripts\\test_onboarding.py          (Groq if a key is set)
       set LLM_MODE=mock  then run again                         (no key)
Uses FastAPI's test client and a throwaway database: no server needed.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

from fastapi.testclient import TestClient  # noqa: E402

from app import onboarding  # noqa: E402
from app.config import LLM_MODE  # noqa: E402
from app.main import app  # noqa: E402

SAMPLES = ROOT / "app" / "web" / "samples"
FAILS = []


def check(label, ok):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        FAILS.append(label)


def has(items, *words):
    return any(all(w in i.lower() for w in words) for i in items)


with TestClient(app) as c:
    print(f"LLM mode: {LLM_MODE}")

    print("\n[1] Upload the FreshBake SOW PDF")
    with open(SAMPLES / "FreshBake_SOW.pdf", "rb") as f:
        r = c.post("/api/agency/northwind/sow/extract", files={"file": ("FreshBake_SOW.pdf", f, "application/pdf")})
    d = r.json()
    print(f"   project={d.get('project_name')!r} client={d.get('client_name')!r} phase={d.get('phase')!r}")
    print(f"   included={d.get('included')}\n   excluded={d.get('excluded')}\n   unverified={d.get('unverified')} warnings={d.get('warnings')}")
    check("extraction succeeded", r.status_code == 200)
    check("found the 5 included deliverables", len(d["included"]) >= 5 and has(d["included"], "stripe") and has(d["included"], "admin"))
    check("found GPS + push in excluded", has(d["excluded"], "gps") and has(d["excluded"], "push"))
    check("payment terms are not treated as scope", not has(d["included"] + d["excluded"], "net 30"))
    check("client name extracted", "freshbake" in d["client_name"].lower())

    print("\n[2] Save the reviewed project -> client link")
    body = {"name": d["project_name"] or "FreshBake Delivery App", "client_name": d["client_name"] or "FreshBake Ltd",
            "phase": d["phase"], "included": d["included"], "excluded": d["excluded"], "sow_text": d["sow_text"],
            "signed_on": "2026-11-02", "create_tasks": True}
    r = c.post("/api/agency/northwind/projects", json=body)
    created = r.json()
    check("project saved", r.status_code == 200 and created["client_link"].startswith("/c/"))
    view = c.get("/api/client/" + created["client_link"].split("/")[-1]).json()
    check("client link opens the new project with the agency's name", view["agency"]["name"] == "Northwind Studio")
    check("one sprint task per included deliverable", len(view["tasks"]) == len(d["included"]))
    check("Harbor can't see the new project",
          all(p["name"] != body["name"] or p["agency_id"] != 1 for p in c.get("/api/agency/harbor").json()["projects"]))

    print("\n[3] Paste a different SOW (different headings)")
    text = (SAMPLES / "Bloom_Florist_SOW.pdf").read_bytes()
    r = c.post("/api/agency/northwind/sow/extract", data={"text": onboarding.pdf_to_text(text)})
    d2 = r.json()
    print(f"   included={d2.get('included')}\n   excluded={d2.get('excluded')}")
    check("pasted SOW extracted", r.status_code == 200 and len(d2["included"]) >= 4 and has(d2["excluded"], "subscription"))

    print("\n[4] Safety nets")
    real = onboarding.extract_sow
    onboarding.extract_sow = lambda t: {"project_name": "X", "client_name": "Y", "phase": "Phase 1",
                                        "included": ["Menu catalog with search", "Blockchain loyalty NFTs", "menu catalog with search"],
                                        "excluded": ["Menu catalog with search", "Push notifications"]}
    d3 = c.post("/api/agency/northwind/sow/extract", data={"text": onboarding.pdf_to_text((SAMPLES / 'FreshBake_SOW.pdf').read_bytes())}).json()
    onboarding.extract_sow = real
    check("invented item flagged 'check this'", "Blockchain loyalty NFTs" in d3["unverified"])
    check("duplicate items merged", d3["included"].count("Menu catalog with search") == 1)
    check("item in both lists kept as included + warning", "Menu catalog with search" not in d3["excluded"] and d3["warnings"])
    r = c.post("/api/agency/northwind/sow/extract", data={"text": "too short"})
    check("too-short text -> friendly 422", r.status_code == 422 and "too short" in r.json()["detail"])
    r = c.post("/api/agency/northwind/sow/extract", files={"file": ("x.pdf", b"not a pdf at all", "application/pdf")})
    check("broken PDF -> friendly 422", r.status_code == 422 and "PDF" in r.json()["detail"])
    from scripts_helpers import blank_pdf  # noqa: E402
    r = c.post("/api/agency/northwind/sow/extract", files={"file": ("scan.pdf", blank_pdf(), "application/pdf")})
    check("scanned PDF (no text) -> 'paste the text instead'", r.status_code == 422 and "paste" in r.json()["detail"].lower())
    r = c.post("/api/agency/northwind/projects", json={"name": "A", "client_name": "B", "included": []})
    check("can't save a project with no included deliverables", r.status_code == 422)
    r = c.post("/api/agency/nobody/sow/extract", data={"text": "x" * 100})
    check("unknown agency -> 404", r.status_code == 404)

print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: {FAILS}'}")
sys.exit(1 if FAILS else 0)
