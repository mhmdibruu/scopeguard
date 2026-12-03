"""Small helpers for the test scripts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_sample_pdfs import make_pdf  # noqa: E402


def blank_pdf() -> bytes:
    """A valid PDF with no selectable text, like a scanned document."""
    return make_pdf(" ")
