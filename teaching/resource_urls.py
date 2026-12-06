from django.urls import path

from . import resource_views as views

app_name = "resources"
urlpatterns = [
    path("", views.index, name="index"),
    path("new/", views.create, name="create"),
    path("categories/", views.categories, name="categories"),
    path("categories/<int:category_id>/edit/", views.categories, name="category_edit"),
    path("categories/<int:category_id>/status/", views.category_status, name="category_status"),
    path("<int:resource_id>/", views.detail, name="detail"),
    path("<int:resource_id>/edit/", views.edit, name="edit"),
    path("<int:resource_id>/copy/", views.copy, name="copy"),
    path("<int:resource_id>/archive/", views.archive, name="archive"),
]
