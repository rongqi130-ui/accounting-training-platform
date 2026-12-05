from django.urls import path

from . import views

app_name = "finance_roles"
urlpatterns = [path("<int:task_id>/payment/", views.workbench, name="workbench")]
