from django.urls import path

from . import views

app_name = "basic_accounting"
urlpatterns = [
    path("<int:task_id>/vouchers/", views.edit, name="edit"),
    path("<int:task_id>/vouchers/<int:event_id>/", views.submission, name="submission"),
]
