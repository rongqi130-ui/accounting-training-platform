from django.urls import path

from . import case_editor_views as editor
from . import resource_views as views
from . import scoring_views as scoring
from . import teaching_publish_views as publishing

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
    path("<int:resource_id>/release/", publishing.release_case, name="release_case"),
    path("<int:resource_id>/versions/<int:version_id>/", publishing.released_version, name="released_version"),
    path("<int:resource_id>/editor/scoring/", scoring.scoring, name="scoring"),
    path("<int:resource_id>/editor/scoring/test/", scoring.scoring_test, name="scoring_test"),
    path("<int:resource_id>/editor/file/<uuid:document_id>/", editor.download, name="editor_attachment"),
    path("<int:resource_id>/editor/<slug:step>/", editor.editor, name="editor"),
    path("<int:resource_id>/editor/<slug:step>/<uuid:business_id>/", editor.editor, name="editor_business"),
    path("<int:resource_id>/editor/<slug:step>/<uuid:business_id>/<uuid:item_id>/",
         editor.editor, name="editor_item"),
]
