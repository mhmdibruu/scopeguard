"""ScopeGuard web server (FastAPI).

Run:  .venv\\Scripts\\python -m uvicorn app.main:app --port 8001
(No --reload: inside OneDrive it can get stuck and silently serve old code.
 If your edits seem ignored, stop the server and start it again.)
"""
import logging
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import change_orders, fake_koala, live, onboarding, storage
from app.config import LLM_MODE
from app.koala import config_webhook_url
from app.koala import router as koala_router
from app.seed import seed

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

WEB = Path(__file__).parent / "web"
TASK_STATUSES = {"Completed", "In Progress", "Pending"}

app = FastAPI(title="ScopeGuard")
app.include_router(koala_router)
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.on_event("startup")
def _startup() -> None:
    seed()  # creates tables + demo data if the DB is empty


# ====================================================================== helpers

def _agency_or_404(slug: str) -> dict:
    agency = storage.get_agency_by_slug(slug)
    if not agency:
        raise HTTPException(404, "Agency not found")
    return agency


def _project_or_404(agency: dict, project_id: int) -> dict:
    project = storage.get_project(agency["id"], project_id)
    if not project:  # also what another agency gets: no hint the project exists
        raise HTTPException(404, "Project not found")
    return project


def _client_project(token: str) -> dict:
    project = storage.get_project_by_token(token)
    if not project:
        raise HTTPException(404, "This link isn't valid. Ask your agency for a new one.")
    return project


def _client_call(token: str, conversation_id: int) -> tuple[dict, dict]:
    """A call the client may touch: it must belong to THEIR project."""
    project = _client_project(token)
    conv = storage.get_conversation(conversation_id)
    if not conv or conv["project_id"] != project["id"] or conv["agency_id"] != project["agency_id"]:
        raise HTTPException(404, "Conversation not found")
    return project, conv


def _logged_tags(conversation_id: int) -> list[dict]:
    """Requests logged in this call so far (client-safe: names and ids only)."""
    conv = storage.get_conversation(conversation_id)
    return [{"id": f["id"], "feature": f["feature"]} for f in live.active_flagged(conv)]


def client_view(project: dict) -> dict:
    """What a CLIENT may see. Built field by field (an allow-list), so new
    internal columns can never leak by accident. Never includes estimated
    hours, internal reasons, or any price that hasn't been approved."""
    agency = storage.get_agency(project["agency_id"])
    tasks = storage.list_tasks(project["agency_id"], project["id"])
    requests = []
    for co in storage.list_change_orders(project["agency_id"], project["id"]):
        approved = co["status"] == "approved"
        requests.append({
            "feature": co["feature_name"],
            "status": "quote_sent" if approved else "under_review",
            "label": f"Quote sent · ${co['estimated_cost']:,.0f}" if approved else "Under review",
            "quote": co["estimated_cost"] if approved else None,
        })
    return {
        "agency": {"name": agency["name"], "brand_color": agency["brand_color"]},
        "project": {"name": project["name"], "client_name": project["client_name"],
                    "phase": project["phase"]},
        "tasks": [{"name": t["name"], "status": t["status"], "progress": t["progress"],
                   "note": t["note"]} for t in tasks],
        "plan": {"included": project["included"], "add_ons": project["excluded"]},
        "requests": requests,
    }


# ====================================================================== pages

@app.get("/", include_in_schema=False)
def page_start():
    return FileResponse(WEB / "start.html")


@app.get("/agency/{slug}", include_in_schema=False)
def page_agency(slug: str):
    return FileResponse(WEB / "agency.html")


@app.get("/agency/{slug}/new", include_in_schema=False)
def page_new_project(slug: str):
    return FileResponse(WEB / "new_project.html")


@app.get("/c/{token}", include_in_schema=False)
def page_client(token: str):
    return FileResponse(WEB / "client.html")


# ====================================================================== general

@app.get("/api/health")
def health():
    return {"ok": True, "llm_mode": LLM_MODE}


@app.get("/api/demo")
def demo_index():
    """For the demo start page only: lists agencies and a sample client link.
    Real clients never see this; they only ever get their private link."""
    out = []
    for a in storage.list_agencies():
        projects = storage.list_projects(a["id"])
        out.append({"name": a["name"], "slug": a["slug"], "brand_color": a["brand_color"],
                    "projects": [{"name": p["name"], "client_name": p["client_name"],
                                  "client_link": f"/c/{p['client_token']}"} for p in projects]})
    return out


# ====================================================================== agency side

@app.get("/api/agency/{slug}")
def agency_overview(slug: str):
    agency = _agency_or_404(slug)
    projects = storage.list_projects(agency["id"])
    names = {p["id"]: p for p in projects}
    cos = storage.list_change_orders(agency["id"])
    for co in cos:
        p = names.get(co["project_id"])
        co["project_name"] = p["name"] if p else ""
        co["client_name"] = p["client_name"] if p else ""
    return {"agency": agency, "projects": projects, "change_orders": cos}


@app.get("/api/agency/{slug}/projects/{project_id}")
def agency_project(slug: str, project_id: int):
    agency = _agency_or_404(slug)
    project = _project_or_404(agency, project_id)
    return {
        "project": project,
        "tasks": storage.list_tasks(agency["id"], project_id),
        "change_orders": storage.list_change_orders(agency["id"], project_id),
    }


@app.post("/api/agency/{slug}/change-orders/{co_id}/approve")
def approve(slug: str, co_id: int):
    agency = _agency_or_404(slug)
    co = storage.approve_change_order(agency["id"], co_id)
    if not co:
        raise HTTPException(404, "Change Order not found")
    return co


@app.patch("/api/agency/{slug}/tasks/{task_id}")
def edit_task(slug: str, task_id: int, body: dict = Body(...)):
    agency = _agency_or_404(slug)
    fields = {}
    if "name" in body and str(body["name"]).strip():
        fields["name"] = str(body["name"]).strip()[:120]
    if "status" in body:
        if body["status"] not in TASK_STATUSES:
            raise HTTPException(422, f"status must be one of {sorted(TASK_STATUSES)}")
        fields["status"] = body["status"]
    if "progress" in body:
        try:
            fields["progress"] = max(0, min(100, int(body["progress"])))
        except (TypeError, ValueError):
            raise HTTPException(422, "progress must be a number 0-100")
    if "note" in body:
        fields["note"] = str(body["note"])[:300]
    # Keep status and progress consistent so the voice answer never contradicts itself.
    if fields.get("status") == "Completed":
        fields["progress"] = 100
    elif fields.get("progress") == 100 and "status" not in fields:
        fields["status"] = "Completed"
    task = storage.update_task(agency["id"], task_id, **fields)
    if not task:
        raise HTTPException(404, "Task not found")
    return task


@app.post("/api/agency/{slug}/projects/{project_id}/tasks")
def add_task(slug: str, project_id: int, body: dict = Body(...)):
    agency = _agency_or_404(slug)
    _project_or_404(agency, project_id)
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(422, "Task name is required")
    task_id = storage.add_task(agency["id"], project_id, name[:120], "Pending", 0, "")
    return storage.update_task(agency["id"], task_id)


# ---------- onboarding: SOW -> reviewed scope -> project + client link ----------

@app.post("/api/agency/{slug}/sow/extract")
async def sow_extract(slug: str, file: UploadFile | None = File(None), text: str = Form("")):
    """Step 1: read the SOW (PDF upload or pasted text) and propose the scope.
    Nothing is saved here; the agency reviews the result first."""
    _agency_or_404(slug)
    try:
        if file is not None and file.filename:
            sow_text = onboarding.pdf_to_text(await file.read())
        else:
            sow_text = text
        # The LLM call is blocking; run it off the event loop.
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(onboarding.extract, sow_text)
    except onboarding.OnboardingError as e:
        raise HTTPException(422, str(e))


@app.post("/api/agency/{slug}/projects")
def create_project(slug: str, body: dict = Body(...)):
    """Step 2: save the reviewed scope; returns the private client link."""
    agency = _agency_or_404(slug)
    try:
        project = onboarding.create_project(agency["id"], body)
    except onboarding.OnboardingError as e:
        raise HTTPException(422, str(e))
    return {"project_id": project["id"], "name": project["name"],
            "client_link": f"/c/{project['client_token']}"}


# ====================================================================== client side

@app.get("/api/client/{token}")
def client_project(token: str):
    return client_view(_client_project(token))


@app.post("/api/client/{token}/calls")
def start_call(token: str):
    """Client pressed Talk. With real Hey Koala this calls POST /webCall and
    returns the LiveKit token; the API key never reaches the browser."""
    project = _client_project(token)
    conv = storage.create_conversation(project["agency_id"], project["id"])
    try:
        call = fake_koala.create_web_call(
            participant_name=project["client_name"],
            participant_identity=f"client-{project['id']}-{conv['id']}",
            webhook_url=config_webhook_url(),
            metadata={"conversation_id": conv["id"]})
    except Exception:
        storage.mark_conversation_ended(conv["id"])
        raise HTTPException(502, "The assistant couldn't start. Please try again.")
    storage.set_room_name(conv["id"], call["room_name"])
    return {"conversation_id": conv["id"], "first_message": call["first_message"]}


@app.post("/api/client/{token}/calls/{conversation_id}/say")
def call_say(token: str, conversation_id: int, body: dict = Body(...)):
    _, conv = _client_call(token, conversation_id)
    if conv["ended_at"]:
        raise HTTPException(409, "This conversation has ended.")
    text = str(body.get("text") or "").strip()[:1000]
    if not text:
        raise HTTPException(422, "Say something first.")
    try:
        out = fake_koala.send_text(conv["room_name"], text)
    except KeyError:
        raise HTTPException(409, "This conversation has ended. Start a new one.")
    return {"reply": out["reply"], "logged": _logged_tags(conversation_id)}


@app.post("/api/client/{token}/calls/{conversation_id}/undo")
def call_undo(token: str, conversation_id: int, body: dict = Body(...)):
    _, conv = _client_call(token, conversation_id)
    if conv["ended_at"]:
        raise HTTPException(409, "This conversation has ended.")
    out = live.cancel_request(conversation_id, flagged_id=str(body.get("id") or ""))
    return {"say": out["say"], "logged": _logged_tags(conversation_id)}


@app.post("/api/client/{token}/calls/{conversation_id}/end")
def call_end(token: str, conversation_id: int):
    """Client pressed End. The (fake) platform fires call_event_webhook, and we
    also finalize directly as a backup; whichever is second does nothing."""
    _, conv = _client_call(token, conversation_id)
    logged = len(_logged_tags(conversation_id))
    if conv["room_name"]:
        fake_koala.hang_up(conv["room_name"])
    change_orders.finalize_conversation(conversation_id)
    return {"ok": True, "sent_for_review": logged}
