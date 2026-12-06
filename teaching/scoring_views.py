from django.db import transaction
from django.http import HttpResponseBadRequest
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .case_design import MAX_CASE_ENTRY_ROWS, MAX_ENTRY_ROWS, entry_row_count, serializable
from .case_editor_views import DraftPage
from .dynamic_grading import InvalidScoringInput, grade_content, prepare_scoring
from .resource_views import resource_teacher
from .scoring_forms import (
    COMPACT_FORM_THRESHOLD, MOCK_ANSWER_FIELDS, MOCK_FIELD_LIMIT, BusinessScoringForm, GlobalScoringForm,
    mock_answer_data, mock_answer_formset,
)
from .scoring_rules import CRITERIA, bind_rules, default_rules, scoring_issues


class ScoringPage(DraftPage):
    template_name = "teaching/resources/scoring.html"

    def saved_rules(self):
        if self.assessment and self.assessment.scoring_rules:
            return self.assessment.scoring_rules
        return default_rules(self.content)


def scoring_forms(page, rules):
    data = page.posted if page.action == "save" else None
    stored = rules if isinstance(rules, dict) else {}
    weights = stored.get("weights")
    weights = weights if isinstance(weights, dict) else {}
    global_form = GlobalScoringForm(data, initial={
        "total": stored.get("total"), "partial": stored.get("partial"), **weights,
    })
    table = stored.get("businesses")
    if not isinstance(table, dict):
        table = {}
    rows = []
    for index, business in enumerate(page.content.transactions):
        row = table.get(business["id"])
        row = row if isinstance(row, dict) else {}
        override = row.get("weights")
        form = BusinessScoringForm(data, prefix=f"row{index}", number=business["number"], initial={
            "maximum": row.get("maximum"), "partial": row.get("partial"),
            "override": override is not None, **(override if isinstance(override, dict) else {}),
        })
        rows.append({"business": business, "form": form})
    return global_form, rows


def read_rules(page, global_form, rows):
    defaults = serializable(global_form.cleaned_data)
    businesses = {}
    for row in rows:
        values = serializable(row["form"].cleaned_data)
        businesses[row["business"]["id"]] = {
            "maximum": values["maximum"], "partial": values["partial"] or None,
            "weights": {key: values[key] for key in CRITERIA} if values["override"] else None,
        }
    return bind_rules(page.content, {
        "total": defaults["total"], "partial": defaults["partial"],
        "weights": {key: defaults[key] for key in CRITERIA}, "businesses": businesses,
    })


@resource_teacher
@require_http_methods(["GET", "POST"])
def scoring(request, resource_id):
    page = ScoringPage(request, resource_id, "scoring")
    rules = page.saved_rules()
    global_form, rows = scoring_forms(page, rules)
    context = {"global_form": global_form, "rows": rows, "issues": scoring_issues(page.content, rules)}
    if request.method == "GET":
        return page.render(**context)
    target = reverse("resources:scoring", args=[resource_id])
    if page.action == "reset":
        return page.save(target, scoring=default_rules(page.content), **context)
    if page.action != "save":
        return HttpResponseBadRequest()
    valid = [global_form.is_valid(), *(row["form"].is_valid() for row in rows)]
    if not all(valid):
        return page.render(problem="草稿尚未保存，请核对表单字段。", **context)
    rules = read_rules(page, global_form, rows)
    return page.save(target, scoring=rules, **{**context, "issues": scoring_issues(page.content, rules)})


def read_mock_answers(lines):
    answers = {}
    for row in lines:
        if not row or row.get("DELETE") or not any(row[key] for key in ("account", "debit", "credit")):
            continue
        line = {key: row[key] for key in ("account", "debit", "credit")}
        book = answers.setdefault(row["business"], {"entries": [{"lines": []}]})
        book["entries"][0]["lines"].append(serializable(line))
    return answers


@resource_teacher
@require_http_methods(["GET", "POST"])
def scoring_test(request, resource_id):
    if request.method == "POST":
        # Authoring saves update the same resource row before writing configuration and answers.
        with transaction.atomic():
            return render_test(ScoringPage(request, resource_id, "scoring", lock=True))
    return render_test(ScoringPage(request, resource_id, "scoring"))


def render_test(page):
    page.template_name = "teaching/resources/scoring_test.html"
    line_limit = min(MAX_CASE_ENTRY_ROWS, max(120, entry_row_count(page.answers) + MAX_ENTRY_ROWS))
    context = {
        "line_limit": line_limit, "compact_threshold": COMPACT_FORM_THRESHOLD,
        "compact_fields": " ".join(MOCK_ANSWER_FIELDS), "mock_field_limit": MOCK_FIELD_LIMIT,
    }
    post = page.posted
    status, problem = 200, ""
    if post is not None:
        if not page.revision.is_valid():
            status = 400
        elif page.revision.cleaned_data["revision"] != page.resource.revision:
            status, problem = 409, "草稿已经更新，请重新打开评分测试并核对答案。"
        else:
            try:
                post = mock_answer_data(post, line_limit)
            except ValueError as error:
                status, problem = 400, str(error)
    lines = mock_answer_formset(line_limit)(
        post if status == 200 else None, initial=[{}, {}], prefix="lines",
        form_kwargs={"accounts": page.content.accounts, "businesses": page.content.transactions},
    )
    context["lines"] = lines
    if status != 200:
        return page.render(problem=problem, status=status, **context)
    rules = page.saved_rules()
    if page.posted is None:
        try:
            prepare_scoring(page.content, page.answers, rules)
        except InvalidScoringInput as error:
            context["input_issues"] = error.issues
        return page.render(**context)
    if not lines.is_valid():
        return page.render(problem="请核对测试分录中的字段。", **context)
    try:
        result = grade_content(page.content, page.answers, read_mock_answers(lines.cleaned_data), rules)
    except InvalidScoringInput as error:
        return page.render(input_issues=error.issues, status=400, **context)
    return page.render(result=result, **context)
