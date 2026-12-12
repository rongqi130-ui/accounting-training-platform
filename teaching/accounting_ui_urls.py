from django.urls import path

from . import accounting_ui_views as views

app_name = "accounting_ui"

urlpatterns = [
    path("books/", views.index, name="index"),
    path("books/initialize/<int:resource_id>/", views.initialize, name="initialize"),
    path("books/<uuid:book_id>/", views.overview, name="overview"),
]
