from django.urls import path

from . import views

app_name = "practice"
urlpatterns = [
    path("", views.home, name="home"),
    path("cases/", views.catalog, name="catalog"),
    path("cases/<int:case_id>/start/", views.start, name="start"),
    path("history/", views.history, name="history"),
    path("mistakes/", views.mistakes, name="mistakes"),
    path("mistakes/<int:attempt_id>/", views.mistake_detail, name="mistake_detail"),
    path("<int:attempt_id>/edit/", views.edit, name="edit"),
    path("<int:attempt_id>/autosave/status/", views.autosave_status, name="autosave_status"),
    path("<int:attempt_id>/autosave/", views.autosave, name="autosave"),
    path("<int:attempt_id>/result/", views.result, name="result"),
]
