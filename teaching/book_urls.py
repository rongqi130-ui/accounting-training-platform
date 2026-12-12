from django.urls import path

from . import book_views, voucher_views


app_name = "books"
urlpatterns = [
    path("", book_views.collection, name="collection"),
    path("<uuid:book_id>/", book_views.detail, name="detail"),
    path("<uuid:book_id>/context/", voucher_views.context, name="context"),
    path("<uuid:book_id>/vouchers/", voucher_views.collection, name="vouchers"),
    path("<uuid:book_id>/vouchers/<uuid:voucher_id>/", voucher_views.detail, name="voucher-detail"),
    path("<uuid:book_id>/vouchers/<uuid:voucher_id>/reopen/", voucher_views.reopen, name="voucher-reopen"),
    path("<uuid:book_id>/vouchers/<uuid:voucher_id>/discard/", voucher_views.discard, name="voucher-discard"),
    path("<uuid:book_id>/attachments/<int:attachment_id>/", voucher_views.attachment, name="attachment"),
]
