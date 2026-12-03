"""Demo data: two agencies, so the demo can show tenant separation.

Runs automatically on startup if the database is empty.
Reset everything with:  .venv\\Scripts\\python -m app.seed --reset
"""
import sys
from pathlib import Path

from app import storage
from app.config import DB_PATH

FRESHBAKE_SOW = """STATEMENT OF WORK: FreshBake Delivery App, Phase 1
Agency: Northwind Studio. Client: FreshBake Ltd. Rate: $95/hour.

In scope (Phase 1):
- User login with email and Google
- Menu catalog with search
- Shopping cart and Stripe card payments
- Order confirmation email
- Admin menu editor

Out of scope (Phase 1):
- Live GPS driver tracking
- Loyalty points
- Push notifications
- Native iOS / Android apps
- Multi-language support

Any work outside Phase 1 requires a signed Change Order.
"""

PAWPAL_SOW = """STATEMENT OF WORK: PawPal Vet Booking, Phase 1
Agency: Harbor Labs. Client: PawPal Clinics. Rate: $120/hour.

In scope (Phase 1):
- Pet owner accounts
- Appointment booking calendar
- SMS appointment reminders
- Clinic staff dashboard

Out of scope (Phase 1):
- Video consultations
- Online pharmacy
- Insurance claims
"""


def seed() -> None:
    storage.init_schema()
    if storage.list_agencies():
        return  # already seeded

    northwind = storage.create_agency("Northwind Studio", "northwind", 95, "#1F3FB8")
    fb = storage.create_project(
        northwind, "FreshBake Delivery App", "FreshBake Ltd", "Phase 1", FRESHBAKE_SOW,
        included=["Login (email + Google)", "Menu catalog with search",
                  "Cart + Stripe card payments", "Order confirmation email", "Admin menu editor"],
        excluded=["Live GPS driver tracking", "Loyalty points", "Push notifications",
                  "Native iOS/Android apps", "Multi-language"],
        signed_on="2026-11-02",
    )
    storage.add_task(northwind, fb["id"], "Login page", "Completed", 100, "Email and Google sign-in live on staging")
    storage.add_task(northwind, fb["id"], "Menu catalog", "In Progress", 80, "Search done, category filters this week")
    storage.add_task(northwind, fb["id"], "Stripe checkout", "Pending", 0, "Starts after the menu catalog")

    harbor = storage.create_agency("Harbor Labs", "harbor", 120, "#0E6B5C")
    pp = storage.create_project(
        harbor, "PawPal Vet Booking", "PawPal Clinics", "Phase 1", PAWPAL_SOW,
        included=["Pet owner accounts", "Appointment booking calendar",
                  "SMS appointment reminders", "Clinic staff dashboard"],
        excluded=["Video consultations", "Online pharmacy", "Insurance claims"],
        signed_on="2026-10-20",
    )
    storage.add_task(harbor, pp["id"], "Owner accounts", "Completed", 100, "")
    storage.add_task(harbor, pp["id"], "Booking calendar", "In Progress", 45, "")
    # One existing Change Order so Harbor's inbox isn't empty: proves the
    # Northwind dashboard can't see it.
    storage.create_change_order(harbor, pp["id"], None, "Video consultations",
                                "Listed as out of scope in Phase 1 SOW.", 40, 40 * 120,
                                "Could vets do video calls with owners?")


if __name__ == "__main__":
    if "--reset" in sys.argv:
        for suffix in ("", "-wal", "-shm"):
            Path(DB_PATH + suffix).unlink(missing_ok=True)
    seed()
    for a in storage.list_agencies():
        for p in storage.list_projects(a["id"]):
            print(f"{a['name']:<18} {p['name']:<24} client link: /c/{p['client_token']}")
