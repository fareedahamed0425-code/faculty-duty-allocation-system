import os
import sys

# Ensure backend/ is on sys.path so `app.*` imports resolve when Vercel deploys from repo root
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.main import app  # noqa: E402,F401
