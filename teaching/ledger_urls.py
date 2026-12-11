"""URLConf for the dynamic ledger HTTP endpoints (3B-2H-I2, F02).

Mounted from `platform_config/urls.py` under the `ledgers` namespace. The
`<uuid:book_id>` converter is deliberate: a malformed id never reaches a view,
so it produces the framework's own 404 rather than a JSON body that would have
to guess whether the caller may see the book.
"""
from django.urls import path

from . import ledger_views

app_name = "ledgers"

urlpatterns = [
    path("books/<uuid:book_id>/account/", ledger_views.account_ledger,
         name="account"),
    path("books/<uuid:book_id>/general/", ledger_views.general_ledger,
         name="general"),
    path("books/<uuid:book_id>/trial-balance/", ledger_views.trial_balance,
         name="trial_balance"),
]
