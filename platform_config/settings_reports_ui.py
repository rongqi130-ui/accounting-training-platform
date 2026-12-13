"""Settings for the isolated K0 report UI review server.

Only ``ROOT_URLCONF`` and an optional review database path differ from the
shipped settings. The report pages are never mounted by
``platform_config.urls``.
"""

import os

from .settings import *  # noqa: F401,F403

ROOT_URLCONF = "platform_config.urls_reports_ui"

# A review run may point the isolated server at a throwaway SQLite file so the
# checked-in database is never touched.
if os.environ.get("REPORTS_UI_DB"):
    DATABASES = {"default": {**DATABASES["default"], "NAME": os.environ["REPORTS_UI_DB"]}}
