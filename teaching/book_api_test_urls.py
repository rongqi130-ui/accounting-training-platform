"""3B-2W-W1 test-only URLConf.

Never included by `platform_config.urls`; the safety layer this exercises
registers no production route.
"""
from django.http import HttpResponse

from . import book_api as api


@api.guarded_view
def echo(request):
    """Minimal view used only by the tests to reach the real request chain."""
    api.check_method(request, api.METHODS_GET_POST)
    api.check_identity(request)
    if request.method == "POST":
        payload = api.read_json_body(request)
        return api._json_response({"keys": sorted(payload)}, 200)
    query = api.check_query_guards(request, ("page", "page_size"))
    page, page_size = api.parse_pagination(query, "books")
    return api._json_response({"page": page, "page_size": page_size}, 200)


urlpatterns = [__import__("django.urls", fromlist=["path"]).path("echo/", echo)]
