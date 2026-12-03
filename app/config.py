"""Settings, loaded once from .env.

override=True means the .env file wins over any stale variable already set in
the shell. (That was a real bug in the prototype: an old key kept being used.)
Never print the key values themselves.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)

DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "scopeguard.db"))

# Where our own server can be reached. The fake Koala loop calls our tool
# endpoints over HTTP at this address, exactly like Hey Koala would over the
# internet. With real Hey Koala this becomes the public ngrok/App Runner URL.
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# "mock" forces the keyword-based brain; otherwise use Groq when a key exists.
LLM_MODE = os.getenv("LLM_MODE", "").strip().lower() or ("groq" if GROQ_API_KEY else "mock")

# Shared secret in the /koala/config webhook URL we hand to the voice platform,
# so random people on the internet can't fetch call configs. Random per run
# unless set in .env.
import secrets as _secrets
KOALA_WEBHOOK_SECRET = os.getenv("KOALA_WEBHOOK_SECRET", "").strip() or _secrets.token_urlsafe(24)
