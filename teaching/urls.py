from django.urls import path

from . import dynamic_training_views as training
from . import commands_queue, task_queue, views, classroom_management, accounts, admin_classes, admin_stats
from . import teaching_publish_views as publishing

urlpatterns = [
    path("commands/receipt/", commands_queue.receipt, name="command_receipt"),
    path("tasks/<int:task_id>/receipt/", task_queue.receipt, name="task_receipt"),
    path("management/statistics/", admin_stats.index, name="admin_stats"),
    path("management/classes/<int:pk>/", admin_classes.detail, name="admin_class"),
    path("management/accounts/<str:role>/template/", accounts.template, name="account_template"),
    path("management/accounts/<str:role>/import/", accounts.upload, name="account_import"),
    path("management/accounts/<str:role>/<int:pk>/status/", accounts.toggle, name="account_toggle"),
    path("management/accounts/<str:role>/<int:pk>/password/", accounts.change, {"reset": True}, name="account_reset"),
    path("management/accounts/<str:role>/<int:pk>/", accounts.change, name="account_edit"),
    path("management/accounts/<str:role>/create/", accounts.change, name="account_create"),
    path("management/accounts/<str:role>/", accounts.index, name="accounts"),
    path("", views.dashboard, name="dashboard"),
    path("management/", classroom_management.admin_home, name="admin_home"),
    path("management/password/", classroom_management.admin_password, name="admin_password"),
    path("classes/", classroom_management.index, name="manage_classes"),
    path("classes/<int:pk>/archive/", classroom_management.transition, name="class_archive"),
    path("classes/new/", views.create_classroom, name="create_classroom"),
    path("classes/<int:classroom_id>/", views.classroom_detail, name="classroom"),
    path("classes/<int:classroom_id>/teams/", views.add_team, name="add_team"),
    path("classes/<int:classroom_id>/students/", views.add_enrollment, name="add_enrollment"),
    path("classes/<int:classroom_id>/publish/", views.publish, name="publish"),
    path("tasks/<int:task_id>/", views.task_detail, name="task"),
    path("tasks/<int:task_id>/start/", training.start, name="student_start_task"),
    path("tasks/<int:task_id>/reports/entry/", training.report_entry, name="student_report_draft"),
    path("tasks/<int:task_id>/submit/", training.submit_task, name="student_submit_task"),
    path("tasks/<int:task_id>/return/", training.return_task, name="teacher_return_dynamic_task"),
    path("tasks/<int:task_id>/submissions/<int:attempt>/", training.review_submission, name="teacher_dynamic_submission"),
    path("tasks/<int:task_id>/my-submissions/<int:attempt>/", training.review_submission,
         {"student": True}, name="student_dynamic_submission"),
    path("assignments/dynamic/new/", publishing.assign, name="assign_dynamic"),
    path("api/student/tasks/<int:task_id>/", publishing.student_case, name="student_case"),
    path("api/student/tasks/<int:task_id>/files/<uuid:document_id>/",
         publishing.student_attachment, name="student_case_attachment"),
    path("api/student/tasks/<int:task_id>/book/", publishing.student_initialize, name="student_initialize_book"),
]
