"""Snapshot storage limits shared by the W2 source and summary paths."""
from django.core.exceptions import ValidationError
from django.db import connection, models
from django.db.models.expressions import RawSQL
from django.db.models.functions import Cast, Length

from .ledger_guards import MAX_ACCOUNTS_STORAGE_BYTES, MAX_SNAPSHOT_STORAGE_BYTES, SNAPSHOT_FIELDS
from .models import CaseContent


def require_snapshot_backend():
    if connection.vendor not in ("sqlite", "mysql"):
        raise ValidationError("Unsupported snapshot backend.", code="internal_error")


def _stored_length(field):
    if connection.vendor == "mysql":
        return models.Func(field, function="OCTET_LENGTH", output_field=models.IntegerField())
    return Length(Cast(field, models.BinaryField()))


def _stored_total(fields):
    costs = [_stored_length(field) for field in fields]
    total = costs[0]
    for cost in costs[1:]:
        total += cost
    return total


def _over_capacity(scope, limit, actual):
    return ValidationError("Snapshot storage capacity exceeded.", code="snapshot_capacity_exceeded",
                           params={"scope": scope, "limit": limit, "actual": actual})


def read_source_content(candidates):
    """Called with the authorized source queryset under the writer transaction."""
    require_snapshot_backend()
    bounded = candidates.annotate(account_bytes=_stored_length("accounts"),
                                  total_bytes=_stored_total(SNAPSHOT_FIELDS))
    probe = bounded.values_list("pk", "account_bytes", "total_bytes").first()
    if probe is None:
        return None
    pk, accounts, total = probe
    for scope, size, limit in (
        ("snapshot_accounts", accounts, MAX_ACCOUNTS_STORAGE_BYTES),
        ("snapshot_total", total, MAX_SNAPSHOT_STORAGE_BYTES),
    ):
        if size > limit:
            raise _over_capacity(scope, limit, size)
    result = bounded.filter(pk=pk, account_bytes__lte=MAX_ACCOUNTS_STORAGE_BYTES,
                            total_bytes__lte=MAX_SNAPSHOT_STORAGE_BYTES).first()
    if result is None:
        raise ValidationError("Source snapshot changed during read.", code="internal_error")
    return result


def read_source_assessment(candidates):
    """Do not fetch historical assessment JSON past the bounded source budget."""
    bounded = candidates.annotate(total_bytes=_stored_total(("reference_answers", "scoring_rules")))
    row = bounded.values_list("pk", "total_bytes").first()
    if row is None:
        return None
    pk, size = row
    if size > MAX_SNAPSHOT_STORAGE_BYTES:
        raise _over_capacity("snapshot_total", MAX_SNAPSHOT_STORAGE_BYTES, size)
    return bounded.get(pk=pk, total_bytes__lte=MAX_SNAPSHOT_STORAGE_BYTES)


def _period_scalar(field):
    # Both JSON paths are constants. Non-objects, malformed JSON and non-text
    # or non-ten-character date values return NULL without a payload transfer.
    path = f"$.{field}"
    if connection.vendor == "mysql":
        return RawSQL(
            "CASE WHEN JSON_TYPE(JSON_EXTRACT(company, %s)) = 'STRING' "
            "AND CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(company, %s))) = 10 "
            "AND JSON_UNQUOTE(JSON_EXTRACT(company, %s)) REGEXP '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' "
            "THEN JSON_UNQUOTE(JSON_EXTRACT(company, %s)) END",
            (path,) * 4, output_field=models.CharField(),
        )
    return RawSQL(
        "CASE WHEN json_valid(company) THEN CASE "
        "WHEN json_type(company, %s) = 'text' AND json_extract(company, %s) GLOB %s "
        "THEN json_extract(company, %s) END END",
        (path, path, "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]", path),
        output_field=models.CharField(),
    )


def read_period_scalars(book_ids):
    """Fetch at most two small scalars per previously authorized book ID."""
    require_snapshot_backend()
    return CaseContent.objects.filter(book_id__in=book_ids).annotate(
        account_bytes=_stored_length("accounts"), total_bytes=_stored_total(SNAPSHOT_FIELDS),
    ).filter(account_bytes__lte=MAX_ACCOUNTS_STORAGE_BYTES, total_bytes__lte=MAX_SNAPSHOT_STORAGE_BYTES
             ).annotate(start=_period_scalar("period_start"), end=_period_scalar("period_end")
                        ).values_list("book_id", "start", "end")
