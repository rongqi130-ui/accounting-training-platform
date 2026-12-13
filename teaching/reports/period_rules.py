"""Independent eligibility for year opening and current-year cumulative values."""

from uuid import UUID

from ..case_design import read_date

CROSS_YEAR = "cross_year_period_unsupported"
AFTER_JANUARY_START = "period_not_start_from_january"
OPENING_INCOMPLETE = "opening_incomplete"
ANNUAL_ACTIVITY_INCOMPLETE = "annual_activity_incomplete"


def activity_manifest(transactions, start, end):
    """Return dated business IDs declared by the frozen case, or None on uncertainty."""
    if not isinstance(transactions, list) or not transactions:
        return None
    manifest = {}
    for row in transactions:
        if not isinstance(row, dict):
            return None
        day = read_date(row.get("date"))
        try:
            key = str(UUID(row["id"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        if day is None or not start <= day <= end or key in manifest:
            return None
        manifest[key] = day.isoformat()
    return manifest


def activity_is_complete(manifest, vouchers, *, has_drafts, has_late_ready):
    """Check coverage of the declared case businesses by the validated voucher set."""
    return (manifest is not None and not has_drafts and not has_late_ready
            and {voucher["business_id"] for voucher in vouchers} == manifest.keys())


def annual_column_flags(start, end, *, opening_complete, activity_complete):
    """Return flags and source keys. An unavailable column has no amount source."""
    date_reason = None
    if start.year != end.year:
        date_reason = CROSS_YEAR
    elif (start.month, start.day) != (1, 1):
        date_reason = AFTER_JANUARY_START

    opening_reason = date_reason or (None if opening_complete else OPENING_INCOMPLETE)
    cumulative_reason = date_reason or (None if activity_complete else ANNUAL_ACTIVITY_INCOMPLETE)
    return {
        "year_opening_available": opening_reason is None,
        "year_opening_reason": opening_reason,
        "year_opening_source": "opening" if opening_reason is None else None,
        "cumulative_available": cumulative_reason is None,
        "cumulative_reason": cumulative_reason,
        "cumulative_source": "period" if cumulative_reason is None else None,
    }
