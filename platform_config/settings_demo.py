"""Explicitly isolated storage for local teaching demo experiences.

The demo database, attachments and upload temp files live under a single state
directory (``TEACHING_DEMO_STATE`` or ``.demo-state`` in the repository root).
This settings module never points at ``db.sqlite3`` or at another repository's
runtime state, so existing local trial databases are left untouched.
"""
import os
from pathlib import Path

from .settings import *  # noqa: F403

STATE_DIR = Path(os.environ.get("TEACHING_DEMO_STATE") or (BASE_DIR / ".demo-state")).resolve()  # noqa: F405
STATE_DIR.mkdir(parents=True, exist_ok=True)
(STATE_DIR / "uploads").mkdir(exist_ok=True)
(STATE_DIR / "attachments").mkdir(exist_ok=True)

DATABASES = {
    "default": {
        **DATABASES["default"],  # noqa: F405
        "NAME": STATE_DIR / "demo.sqlite3",
    },
}
MEDIA_ROOT = STATE_DIR / "attachments"
FILE_UPLOAD_TEMP_DIR = str(STATE_DIR / "uploads")
