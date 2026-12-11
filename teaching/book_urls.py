from django.urls import path

from . import book_views


app_name = "books"
urlpatterns = [
    path("", book_views.collection, name="collection"),
    path("<uuid:book_id>/", book_views.detail, name="detail"),
]
