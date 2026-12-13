"""URLConf used only by the isolated report UI review server."""

from django.urls import include, path

from platform_config.urls import urlpatterns as project_urlpatterns

urlpatterns = [*project_urlpatterns, path("", include("teaching.reports_ui_urls"))]
