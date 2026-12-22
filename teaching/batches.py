"""Live paging with a signed boundary for incremental HTML fragments."""
from hashlib import sha256

from django.core import signing
from django.core.exceptions import EmptyResultSet
from django.core.paginator import InvalidPage, Page, Paginator
from django.db.models import QuerySet
from django.http import Http404

BATCH_SIZE = 20
SALT = "teaching.batch.boundary.v1"
MAX_PAGE = 2**31 - 1


def _identity(row):
    # Statistics group by a unique calendar period rather than a model PK.
    return row["period"].isoformat() if isinstance(row, dict) else str(row.pk)


def _scope(records, request, section):
    # Bind the actual normalized filters/order, not raw query-string spelling.
    sql, params = records.query.get_compiler(using=records.db).as_sql()
    return sha256(repr((request.user.pk, section, sql, params)).encode()).hexdigest()


class BatchPage(Page):
    def __init__(self, rows, number, paginator, more, continuation):
        super().__init__(rows, number, paginator)
        self.more = more
        self.continuation = continuation

    def has_next(self):
        return self.more

    def next_page_number(self):
        if not self.more:
            return super().next_page_number()
        return self.number + 1

    def end_index(self):
        return self.start_index() + len(self) - 1 if self else 0


def batch(records, number=1, *, request=None, section=None):
    paginator = Paginator(records, BATCH_SIZE)
    after = request.GET.get("after") if request is not None else None
    try:
        number = int(number)
        if not 1 <= number <= MAX_PAGE:
            raise ValueError
        if after is None:
            paginator.validate_number(number)
        elif not after or number == 1 or request.GET.get("section") != section:
            raise ValueError
    except (InvalidPage, TypeError, ValueError) as exc:
        raise Http404 from exc

    scope = None
    if after is not None:
        if not isinstance(records, QuerySet):
            raise Http404
        try:
            scope = _scope(records, request, section)
            boundary = signing.loads(after, salt=SALT, max_age=3600)
        except (signing.BadSignature, EmptyResultSet) as exc:
            raise Http404 from exc
        if not isinstance(boundary, list) or len(boundary) != 3 or boundary[:2] != [scope, number]:
            raise Http404

    offset = (number - 1) * BATCH_SIZE
    # The preceding boundary and next rows must be read by the SAME SELECT.
    # Separate boundary and page queries would reopen a race between them.
    start = offset - 1 if after is not None else offset
    rows = list(records[start:offset + BATCH_SIZE + 1])
    if after is not None:
        if not rows or _identity(rows[0]) != boundary[2]:
            raise Http404("List changed; reload from the first page.")
        rows = rows[1:]
    if number > 1 and not rows:
        raise Http404("List changed; reload from the first page.")
    more = len(rows) > BATCH_SIZE
    rows = rows[:BATCH_SIZE]
    continuation = ""
    if more and request is not None and isinstance(records, QuerySet):
        scope = scope or _scope(records, request, section)
        continuation = signing.dumps([scope, number + 1, _identity(rows[-1])], salt=SALT)
    return BatchPage(rows, number, paginator, more, continuation)
