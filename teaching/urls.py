from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("classes/new/", views.create_classroom, name="create_classroom"),
    path("classes/<int:classroom_id>/", views.classroom_detail, name="classroom"),
    path("classes/<int:classroom_id>/teams/", views.add_team, name="add_team"),
    path("classes/<int:classroom_id>/students/", views.add_enrollment, name="add_enrollment"),
    path("classes/<int:classroom_id>/publish/", views.publish, name="publish"),
    path("tasks/<int:task_id>/", views.task_detail, name="task"),
]
