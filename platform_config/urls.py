from django.contrib.auth import views as auth_views
from django.urls import include, path

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("api/student/books/", include("teaching.student_api_urls")),
    path("student/books/", include("teaching.student_ui_urls")),
    path("api/books/", include("teaching.book_urls")),
    path("api/reports/", include("teaching.report_urls")),
    path("accounting/", include("teaching.accounting_ui_urls")),
    path("ledgers/", include("teaching.ledger_urls")),
    path("tasks/", include("basic_accounting.urls")),
    path("tasks/", include("finance_roles.urls")),
    path("practice/", include("practice.urls")),
    path("resources/", include("teaching.resource_urls")),
    path("", include("teaching.urls")),
]
