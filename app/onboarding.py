"""Agency onboarding: SOW (PDF or pasted text) -> reviewed scope -> project + client link.

The AI proposes the included/excluded lists; CODE checks each item really
appears in the SOW text and flags any that don't, so the agency reviews them
before anything is saved. Nothing is saved until the agency clicks Save.
"""
import io

from app import matching, storage
from app.llm_provider import LLMError, extract_sow

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_SOW_CHARS = 12_000          # ~3k tokens: fits the free-tier token budget comfortably
MAX_ITEMS = 40


class OnboardingError(Exception):
    """A problem to show the agency in plain words."""


def pdf_to_text(data: bytes) -> str:
    if len(data) > MAX_PDF_BYTES:
        raise OnboardingError("That PDF is larger than 10 MB. Paste the text instead.")
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        raise OnboardingError("We couldn't read that PDF. Try another file, or paste the text.")
    if len(text.strip()) < 40:
        raise OnboardingError("This PDF has no selectable text (it may be a scan). Paste the text instead.")
    return text.strip()


def _clean_list(items) -> list[str]:
    out, seen = [], set()
    for item in items or []:
        s = " ".join(str(item).split()).strip(" -•*·;,.")[:120]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out[:MAX_ITEMS]


def _grounded(item: str, sow_tokens: set[str]) -> bool:
    """True if most of the item's meaningful words occur in the SOW text."""
    toks = matching.tokens(item)
    return bool(toks) and len(toks & sow_tokens) / len(toks) >= 0.5


def extract(sow_text: str) -> dict:
    sow_text = (sow_text or "").strip()
    if len(sow_text) < 40:
        raise OnboardingError("The SOW text is too short. Paste the full Statement of Work.")
    warnings = []
    if len(sow_text) > MAX_SOW_CHARS:
        sow_text = sow_text[:MAX_SOW_CHARS]
        warnings.append("The SOW was long, so only the first part was read. Check the lists carefully.")
    try:
        raw = extract_sow(sow_text)
    except LLMError:
        raise OnboardingError("The AI couldn't read the scope just now. Try again in a moment.")

    sow_tokens = matching.tokens(sow_text)
    included, excluded = _clean_list(raw.get("included")), _clean_list(raw.get("excluded"))
    # An item can't be both in and out of scope; keep it as included and say so.
    clash = [e for e in excluded if e.lower() in {i.lower() for i in included}]
    excluded = [e for e in excluded if e not in clash]
    for c in clash:
        warnings.append(f"“{c}” appeared as both included and excluded. Kept it as included.")
    ungrounded = [i for i in included + excluded if not _grounded(i, sow_tokens)]
    if not included:
        warnings.append("No included deliverables were found. Add them before saving.")
    return {
        "sow_text": sow_text,
        "project_name": str(raw.get("project_name") or "").strip()[:120],
        "client_name": str(raw.get("client_name") or "").strip()[:120],
        "phase": str(raw.get("phase") or "Phase 1").strip()[:40] or "Phase 1",
        "included": included,
        "excluded": excluded,
        "unverified": ungrounded,   # shown with a "not found in the SOW, check it" flag
        "warnings": warnings,
    }


def create_project(agency_id: int, data: dict) -> dict:
    name = str(data.get("name") or "").strip()[:120]
    client = str(data.get("client_name") or "").strip()[:120]
    phase = str(data.get("phase") or "Phase 1").strip()[:40] or "Phase 1"
    included, excluded = _clean_list(data.get("included")), _clean_list(data.get("excluded"))
    if not name or not client:
        raise OnboardingError("Project name and client name are required.")
    if not included:
        raise OnboardingError("Add at least one included deliverable.")
    project = storage.create_project(agency_id, name, client, phase,
                                     str(data.get("sow_text") or "")[:MAX_SOW_CHARS],
                                     included, excluded, signed_on=data.get("signed_on") or None)
    if data.get("create_tasks", True):
        for item in included:
            storage.add_task(agency_id, project["id"], item, "Pending", 0, "")
    return project
