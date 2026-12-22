from django.db.models import Q
from django.db.models.functions import Lower

from teaching.models import Case

CATEGORIES = {
    "basic": "基础会计综合实训",
    "source": "原始凭证实训",
    "voucher": "记账凭证实训",
    "reports": "账簿及报表实训",
    "roles": "分岗专项实训",
}

# Only register a case after its individual workflow and grading are available.
CASE_CATEGORIES = {("A01", 1): "basic"}


def available_cases(category="", query=""):
    allowed = Q(pk__in=[])
    for (code, version), case_category in CASE_CATEGORIES.items():
        if not category or category == case_category:
            allowed |= Q(code=code, version=version)
    cases = Case.objects.filter(allowed, mode=Case.Mode.INDIVIDUAL).order_by("code", "version", "pk")
    if query:
        # MySQL's binary collation does not implement Django's usual
        # case-insensitive LIKE semantics. Normalize the search explicitly.
        cases = cases.alias(search_code=Lower("code"), search_title=Lower("title"),
                            search_instructions=Lower("instructions")).filter(
            Q(search_code__contains=query.lower()) | Q(search_title__contains=query.lower())
            | Q(search_instructions__contains=query.lower())
        )
    return cases
