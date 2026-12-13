"""Explicitly isolated storage for local reports API integration."""

import os
from pathlib import Path

from .settings import *  # noqa: F403

STATE_DIR = Path(os.environ["REPORTS_LOCAL_STATE"]).resolve(strict=True)
if not STATE_DIR.is_dir():
    raise ValueError("REPORTS_LOCAL_STATE must identify a local state directory")

DATABASES = {
    "default": {
        **DATABASES["default"],  # noqa: F405
        "NAME": STATE_DIR / "report-integration.sqlite3",
        "TEST": {"NAME": STATE_DIR / "report-integration-test.sqlite3"},
    },
}
MEDIA_ROOT = STATE_DIR / "attachments"
FILE_UPLOAD_TEMP_DIR = str(STATE_DIR / "uploads")
