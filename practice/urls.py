from django.urls import path

from . import views

app_name = "practice"
urlpatterns = [
    path("", views.home, name="home"),
    path("cases/", views.catalog, name="catalog"),
    path("cases/<int:case_id>/start/", views.start, name="start"),
    path("history/", views.history, name="history"),
    path("<int:attempt_id>/edit/", views.edit, name="edit"),
    path("<int:attempt_id>/result/", views.result, name="result"),
]
