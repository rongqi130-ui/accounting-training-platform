from functools import cached_property
from urllib.parse import urlencode
from uuid import uuid4

from django.contrib import messages
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_GET, require_http_methods

from .case_design import (
    ACCOUNT_TYPES, BUSINESS_TYPES, DIRECTIONS, DOCUMENT_FIELDS, DOCUMENT_TYPES, MAX_CASE_ENTRY_ROWS,
    answer_for, balance_totals, completeness_issues, document_fields, entry_capacity_message, entry_issues,
    entry_row_count, find_record, next_business_number, opening_issues, replace_record, serializable,
)
from .case_editor_forms import (
    AccountForm, BusinessForm, CompanyForm, DocumentForm, DraftRevisionForm, EntryForm, EntryLines, ExplanationForm,
)
from .models import CaseAssessment, CaseContent, CaseDocumentAttachment
from .resource_views import editable_drafts, resource_teacher
from .scoring_rules import scoring_issues, sync_business_rules

EDITOR_STEPS = {
    "company": "模拟企业", "accounts": "会计科目及期初余额", "businesses": "经济业务",
    "documents": "原始凭证", "answers": "标准答案", "check": "完整性检查",
}


def editor_url(resource_id, step, business_id=None, item_id=None, **query):
    args = [resource_id, step]
    route = "resources:editor"
    if business_id:
        args.append(business_id)
        route = "resources:editor_business"
    if item_id:
        args.append(item_id)
        route = "resources:editor_item"
    url = reverse(route, args=args)
    return url + "?" + urlencode(query) if query else url


class DraftPage:
    template_name = "teaching/resources/editor.html"

    def __init__(self, request, resource_id, step, *, lock=False):
        self.request = request
        self.step = step
        self.drafts = editable_drafts(request.user)
        self.resource = get_object_or_404(self.drafts.select_for_update() if lock else self.drafts, pk=resource_id)
        self.content = CaseContent.objects.filter(draft=self.resource).first() or CaseContent(draft=self.resource)
        self.posted = request.POST if request.method == "POST" else None
        self.action = request.POST.get("action")
        self.revision = DraftRevisionForm(self.posted, initial={"revision": self.resource.revision}, auto_id=False)

    @cached_property
    def assessment(self):
        if self.content.pk:
            return CaseAssessment.objects.filter(content=self.content).first()
        return None

    @cached_property
    def answers(self):
        if self.assessment and isinstance(self.assessment.reference_answers, dict):
            return self.assessment.reference_answers
        return {}

    def url(self, step=None, *args, **query):
        return editor_url(self.resource.pk, step or self.step, *args, **query)

    def render(self, *, problem="", status=200, **context):
        return render(self.request, self.template_name, {
            "resource": self.resource, "step": self.step, "title": EDITOR_STEPS.get(self.step),
            "revision": self.revision, "problem": problem, **context,
        }, status=status)

    def save(self, target, *, changes=None, answers=None, scoring=None, removed=(), attachments=(),
             scoring_copies=None, **context):
        if not self.revision.is_valid():
            return self.render(status=400, **context)
        expected_revision = self.revision.cleaned_data["revision"]
        conflict = "草稿已更新或归档。请在新页面核对最新版本，然后重新保存。"
        if expected_revision != self.resource.revision:
            return self.render(problem=conflict, status=409, **context)
        if answers is not None:
            row_count = entry_row_count(answers)
            if row_count > MAX_CASE_ENTRY_ROWS and row_count >= entry_row_count(self.answers):
                return self.render(problem=entry_capacity_message(), status=400, **context)
        update_businesses = changes and "transactions" in changes
        business_ids_changed = update_businesses and (
            {row["id"] for row in self.content.transactions} != {row["id"] for row in changes["transactions"]}
        )
        with transaction.atomic():
            updated = self.drafts.filter(pk=self.resource.pk, revision=expected_revision).update(
                revision=F("revision") + 1, updated_at=timezone.now(),
            )
            if updated:
                if update_businesses:
                    saved = self.assessment.scoring_rules if self.assessment else None
                    if saved:
                        scoring = sync_business_rules(self.content, saved, changes["transactions"], scoring_copies or {})
                for field, value in (changes or {}).items():
                    setattr(self.content, field, value)
                if not self.content.pk:
                    self.content.save()
                elif changes:
                    self.content.save(update_fields=list(changes))
                private = {}
                if answers is not None:
                    private["reference_answers"] = answers
                if scoring is not None:
                    private["scoring_rules"] = scoring
                if private:
                    CaseAssessment.objects.update_or_create(content=self.content, defaults=private)
                if removed:
                    self.content.document_attachments.filter(document_id__in=removed).delete()
                for document_id, attachment in attachments:
                    self.content.document_attachments.update_or_create(document_id=document_id, defaults=attachment)
        if not updated:
            return self.render(problem=conflict, status=409, **context)
        messages.success(self.request, "已保存草稿。")
        if business_ids_changed or (update_businesses and scoring is not None and scoring_issues(self.content, scoring)):
            messages.warning(self.request, "业务评分配置需要核对，请在评分配置中检查各业务满分和案例总分，必要时重新分配。")
        return redirect(target)


def company(page):
    form = CompanyForm(page.posted, initial=page.content.company)
    if page.posted is not None:
        if page.action != "save":
            return HttpResponseBadRequest()
        if form.is_valid():
            return page.save(page.url(), changes={"company": serializable(form.cleaned_data)}, form=form)
    return page.render(form=form)


def change_answer_accounts(answers, old_code, new_code):
    updated = {}
    for business_id in answers:
        answer = answer_for(answers, business_id)
        if not answer.get("entries"):
            updated[business_id] = answers[business_id]
            continue
        updated[business_id] = {**answer, "entries": [
            {**entry, "lines": [
                {**line, "account": new_code} if line["account"] == old_code else line
                for line in entry["lines"]
            ]} for entry in answer["entries"]
        ]}
    return updated


def accounts(page):
    records = page.content.accounts
    balances = page.content.opening_balances
    code = page.request.GET.get("account")
    selected = find_record(records, code, "code") if code else None
    if code and selected is None:
        raise Http404
    initial = {**(selected or {}), **(find_record(balances, code, "account") or {})}
    form = AccountForm(page.posted if page.action == "save" else None, initial=initial)
    debit, credit = balance_totals(balances)
    context = {
        "form": form, "selected": selected, "total_debit": debit, "total_credit": credit,
        "issues": opening_issues(balances, {row["code"] for row in records}),
        "accounts": [
            {**row, "kind_name": ACCOUNT_TYPES.get(row["kind"]), "side_name": DIRECTIONS.get(row["normal_side"]),
             "balance": find_record(balances, row["code"], "account"), "url": page.url(account=row["code"])}
            for row in records
        ],
    }
    if page.posted is None:
        return page.render(**context)
    if page.action == "delete" and selected:
        if any(
            line.get("account") == code
            for business_id in page.answers for entry in answer_for(page.answers, business_id).get("entries", [])
            for line in entry["lines"]
        ):
            return page.render(problem="此科目仍被标准分录引用，请先修改相应分录。", status=400, **context)
        return page.save(page.url(), changes={
            "accounts": [row for row in records if row["code"] != code],
            "opening_balances": [row for row in balances if row["account"] != code],
        }, **context)
    if page.action != "save":
        return HttpResponseBadRequest()
    if form.is_valid():
        values = serializable(form.cleaned_data)
        new_code = values["code"]
        if new_code != code and find_record(records, new_code, "code"):
            form.add_error("code", "案例中已使用该科目编码。")
        else:
            record = {key: values[key] for key in ("code", "name", "kind", "normal_side")}
            updated_records = ([record if row["code"] == code else row for row in records]
                               if selected else [*records, record])
            updated_balances = [row for row in balances if row["account"] != code]
            if values["debit"] is not None or values["credit"] is not None:
                updated_balances.append({"account": new_code, "debit": values["debit"], "credit": values["credit"]})
            answers = change_answer_accounts(page.answers, code, new_code) if selected and new_code != code else None
            return page.save(page.url(account=new_code), changes={
                "accounts": updated_records, "opening_balances": updated_balances,
            }, answers=answers, **context)
    return page.render(**context)


def business_context(page, business):
    rows = page.content.transactions
    return {
        "business": business, "businesses": [
            {**item, "position": index, "kind_name": BUSINESS_TYPES.get(item.get("kind")),
             "url": page.url(None, item["id"])}
            for index, item in enumerate(rows, 1)
        ],
    }


def copy_business(page, business, context):
    key = business["id"]
    copy_key = str(uuid4())
    rows = page.content.transactions[:]
    duplicate = {**business, "id": copy_key, "number": next_business_number(rows)}
    rows.insert(rows.index(business) + 1, duplicate)
    documents = page.content.source_documents[:]
    copied_ids = {}
    for document in page.content.source_documents:
        if document["business_id"] == key:
            new_id = str(uuid4())
            copied_ids[document["id"]] = new_id
            documents.append({**document, "id": new_id, "business_id": copy_key})
    attachments = [
        (copied_ids[str(attachment.document_id)], {
            "name": attachment.name, "content_type": attachment.content_type, "data": attachment.data,
        })
        for attachment in page.content.document_attachments.filter(document_id__in=copied_ids)
    ] if copied_ids else []
    answers = dict(page.answers)
    if answer := answer_for(answers, key):
        answers[copy_key] = {
            **answer, "entries": [{**entry, "id": str(uuid4())} for entry in answer.get("entries", [])],
        }
    return page.save(page.url(None, copy_key), changes={"transactions": rows, "source_documents": documents},
                     answers=answers, attachments=attachments, scoring_copies={copy_key: key}, **context)


def businesses(page, business):
    rows = page.content.transactions
    form = BusinessForm(page.posted if page.action == "save" else None,
                        initial=business or {"number": next_business_number(rows)})
    context = {**business_context(page, business), "form": form}
    if page.posted is None:
        return page.render(**context)
    if page.action == "save":
        if form.is_valid():
            record = {**serializable(form.cleaned_data), "id": business["id"] if business else str(uuid4())}
            duplicate = find_record(rows, record["number"], "number")
            if duplicate and duplicate["id"] != record["id"]:
                form.add_error("number", "案例中已使用该业务编号。")
            else:
                return page.save(page.url(None, record["id"]),
                                 changes={"transactions": replace_record(rows, record)}, **context)
        return page.render(**context)
    if not business:
        return HttpResponseBadRequest()
    key = business["id"]
    if page.action == "copy":
        return copy_business(page, business, context)
    if page.action == "delete":
        answers = dict(page.answers)
        answers.pop(key, None)
        remaining = [doc for doc in page.content.source_documents if doc["business_id"] != key]
        removed = [doc["id"] for doc in page.content.source_documents if doc["business_id"] == key]
        return page.save(page.url(), changes={
            "transactions": [row for row in rows if row["id"] != key], "source_documents": remaining,
        }, answers=answers, removed=removed, **context)
    if page.action in ("up", "down"):
        index = rows.index(business)
        other = index + (-1 if page.action == "up" else 1)
        if not 0 <= other < len(rows):
            return HttpResponseBadRequest()
        moved = rows[:]
        moved[index], moved[other] = moved[other], moved[index]
        return page.save(page.url(None, key), changes={"transactions": moved}, **context)
    return HttpResponseBadRequest()


def documents(page, business, document_id):
    if not business:
        return page.render() if page.posted is None else HttpResponseBadRequest()
    key = business["id"]
    records = page.content.source_documents
    own_documents = [row for row in records if row["business_id"] == key]
    document = find_record(own_documents, document_id) if document_id else None
    if document_id and not document:
        raise Http404
    kind = document["kind"] if document else page.request.GET.get("kind")
    if kind is not None and kind not in DOCUMENT_TYPES:
        raise Http404
    context = {
        **business_context(page, business),
        "documents": [
            {**row, "label": DOCUMENT_TYPES[row["kind"]][0], "url": page.url(None, key, row["id"])}
            for row in own_documents
        ],
        "types": [(label, page.url(None, key, kind=code)) for code, (label, _) in DOCUMENT_TYPES.items()],
    }
    if kind is None:
        return page.render(**context) if page.posted is None else HttpResponseBadRequest()
    attachment = (page.content.document_attachments.defer("data").filter(document_id=document_id).first()
                  if document else None)
    form = DocumentForm(kind, page.posted if page.action == "save" else None, page.request.FILES or None,
                        initial=document["fields"] if document else {}, attachment=attachment)
    context.update(
        document=document, document_type=DOCUMENT_TYPES[kind][0], form=form, attachment=attachment,
        preview=[(DOCUMENT_FIELDS[field][0], document["fields"].get(field)) for field in document_fields(kind)]
        if document else [],
    )
    if page.posted is None:
        return page.render(**context)
    if page.action == "delete" and document:
        return page.save(page.url(None, key), changes={
            "source_documents": [row for row in records if row["id"] != document_id],
        }, removed=[document_id], **context)
    if page.action != "save":
        return HttpResponseBadRequest()
    if form.is_valid():
        document_id = document_id or str(uuid4())
        fields = serializable({field: form.cleaned_data[field] for field in document_fields(kind)})
        row = {"id": document_id, "business_id": key, "kind": kind, "fields": fields}
        upload = form.cleaned_data["attachment"]
        remove = form.cleaned_data.get("remove_attachment")
        if not remove and (upload or attachment or (document and document.get("has_attachment"))):
            row["has_attachment"] = True
        return page.save(page.url(None, key, document_id), changes={"source_documents": replace_record(records, row)},
                         removed=[document_id] if remove else (),
                         attachments=[(document_id, upload)] if upload else (), **context)
    return page.render(**context)


def answers(page, business, entry_id):
    if not business:
        return page.render() if page.posted is None else HttpResponseBadRequest()
    key = business["id"]
    answer = answer_for(page.answers, key)
    entries = answer.get("entries", [])
    entry = find_record(entries, entry_id) if entry_id else None
    if entry_id and not entry:
        raise Http404
    form = ExplanationForm(page.posted if page.action == "explanation" else None, initial=answer)
    codes = {row["code"] for row in page.content.accounts}
    context = {
        **business_context(page, business), "explanation_form": form,
        "entries": [
            {**row, "position": index, "url": page.url(None, key, row["id"]), "issues": entry_issues(row, codes)}
            for index, row in enumerate(entries, 1)
        ],
        "new_entry_url": page.url(None, key, entry="new"),
    }
    if page.action == "explanation":
        if form.is_valid():
            return page.save(page.url(None, key),
                             answers={**page.answers, key: {**answer, **form.cleaned_data}}, **context)
        return page.render(**context)
    if page.action == "delete" and entry:
        revised = {**answer, "entries": [row for row in entries if row["id"] != entry_id]}
        return page.save(page.url(None, key), answers={**page.answers, key: revised}, **context)
    if not (entry or page.request.GET.get("entry") == "new"):
        return page.render(**context) if page.posted is None else HttpResponseBadRequest()
    entry_form = EntryForm(page.posted, initial=entry)
    lines = EntryLines(
        page.posted, initial=(entry or {}).get("lines") or [{}, {}], prefix="lines",
        form_kwargs={"accounts": page.content.accounts},
    )
    context.update(entry=entry, entry_form=entry_form, lines=lines)
    if page.posted is not None:
        if page.action != "save":
            return HttpResponseBadRequest()
        valid_entry, valid_lines = entry_form.is_valid(), lines.is_valid()
        if valid_entry and valid_lines:
            rows = []
            for line in lines.cleaned_data:
                if line and not line.get("DELETE"):
                    row = {key: line[key] for key in ("account", "debit", "credit", "memo")}
                    if any(row.values()):
                        rows.append(serializable(row))
            record = {**entry_form.cleaned_data, "id": entry_id or str(uuid4()), "lines": rows}
            revised = {**answer, "entries": replace_record(entries, record)}
            return page.save(page.url(None, key, record["id"]), answers={**page.answers, key: revised}, **context)
    return page.render(**context)


@resource_teacher
@require_http_methods(["GET", "POST"])
def editor(request, resource_id, step, business_id=None, item_id=None):
    if step not in EDITOR_STEPS or (business_id and step not in ("businesses", "documents", "answers")):
        raise Http404
    if item_id and step not in ("documents", "answers"):
        raise Http404
    page = DraftPage(request, resource_id, step)
    if step == "company":
        return company(page)
    if step == "accounts":
        return accounts(page)
    if step == "check":
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])
        issues = [(page.url(step, key, item), text)
                  for step, key, item, text in completeness_issues(page.content, page.answers)]
        return page.render(issues=issues)
    rows = page.content.transactions
    business = find_record(rows, str(business_id)) if business_id else None
    if business_id and not business:
        raise Http404
    if step == "businesses":
        return businesses(page, business)
    if not business and rows:
        return redirect(page.url(None, rows[0]["id"])) if request.method == "GET" else HttpResponseBadRequest()
    item_id = str(item_id) if item_id else None
    return documents(page, business, item_id) if step == "documents" else answers(page, business, item_id)


@resource_teacher
@require_GET
def download(request, resource_id, document_id):
    resource = get_object_or_404(editable_drafts(request.user), pk=resource_id)
    content = get_object_or_404(CaseContent, draft=resource)
    if not find_record(content.source_documents, str(document_id)):
        raise Http404
    attachment = get_object_or_404(content.document_attachments, document_id=document_id)
    response = HttpResponse(attachment.data, content_type=attachment.content_type)
    response["Content-Disposition"] = content_disposition_header(True, attachment.name)
    response["X-Content-Type-Options"] = "nosniff"
    return response
