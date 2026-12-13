from django.urls import path

from . import views
from . import teaching_publish_views as publishing

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("classes/new/", views.create_classroom, name="create_classroom"),
    path("classes/<int:classroom_id>/", views.classroom_detail, name="classroom"),
    path("classes/<int:classroom_id>/teams/", views.add_team, name="add_team"),
    path("classes/<int:classroom_id>/students/", views.add_enrollment, name="add_enrollment"),
    path("classes/<int:classroom_id>/publish/", views.publish, name="publish"),
    path("tasks/<int:task_id>/", views.task_detail, name="task"),
    path("assignments/dynamic/new/", publishing.assign, name="assign_dynamic"),
    path("api/student/tasks/<int:task_id>/", publishing.student_case, name="student_case"),
    path("api/student/tasks/<int:task_id>/files/<uuid:document_id>/",
         publishing.student_attachment, name="student_case_attachment"),
    path("api/student/tasks/<int:task_id>/book/", publishing.student_initialize, name="student_initialize_book"),
]
