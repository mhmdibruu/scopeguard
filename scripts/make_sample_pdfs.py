"""Generate the sample SOW PDFs used in the onboarding demo.

Run:  .venv\\Scripts\\python scripts\\make_sample_pdfs.py
Writes app/web/samples/*.pdf (downloadable from the New project page).
Uses a tiny hand-written PDF writer (Helvetica, plain ASCII), so no extra library.
"""
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "web" / "samples"

FRESHBAKE = """# STATEMENT OF WORK
FreshBake Delivery App - Phase 1
Prepared by Northwind Studio for FreshBake Ltd.
Date: 2 November 2026

# 1. Background
FreshBake Ltd runs three bakeries and wants customers to order online for
delivery and pickup. This SOW covers the first release (Phase 1).

# 2. In scope (Phase 1 deliverables)
- User login with email and Google
- Menu catalog with search
- Shopping cart and Stripe card payments
- Order confirmation email
- Admin menu editor for bakery staff

# 3. Out of scope (Phase 1)
- Live GPS driver tracking
- Loyalty points or rewards program
- Push notifications
- Native iOS and Android apps
- Multi-language support

# 4. Commercials
Time and materials at USD 95 per hour, invoiced monthly, net 30.
Estimated Phase 1 budget: 320 hours.
Any work outside Section 2 requires a signed Change Order.

# 5. Timeline
Kick-off 9 November 2026. Target launch 15 January 2027.

Signed: Northwind Studio            Signed: FreshBake Ltd
"""

BLOOM = """# STATEMENT OF WORK
Bloom & Co Florist Website - Phase 1
Prepared by Northwind Studio for Bloom & Co Florists.

# Scope of work
- Product catalog of bouquets with photos
- Same-day delivery date picker
- Checkout with card payments
- Gift message on orders
- Order management screen for staff

# Excluded / future phase
- Subscription bouquets
- Corporate accounts and invoicing
- Mobile app

# Terms
Fixed price, 50% upfront. Change requests are quoted separately.
"""


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(text: str) -> bytes:
    lines = text.strip("\n").splitlines()
    pages = [lines[i:i + 46] for i in range(0, len(lines), 46)]
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"]
    kids = []
    for page_lines in pages:
        ops = ["BT", "72 740 Td", "15 TL"]
        for line in page_lines:
            if line.startswith("# "):
                ops += ["/F2 13 Tf", f"({_esc(line[2:])}) Tj", "T*", "/F1 11 Tf"]
            else:
                ops += ["/F1 11 Tf", f"({_esc(line)}) Tj", "T*"]
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream")
        content_no = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_no} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"

    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        body = obj if isinstance(obj, bytes) else obj.encode("latin-1")
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in [("FreshBake_SOW.pdf", FRESHBAKE), ("Bloom_Florist_SOW.pdf", BLOOM)]:
        (OUT / name).write_bytes(make_pdf(text))
        print("wrote", OUT / name)
