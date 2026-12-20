"""Prepare date-aligned, integer-paise series for the office dashboard."""

from collections import Counter
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Sum

from office.pricing import get_courses
from .models import Charge, Payment


def compare(model, field, current, cutoff, days, **extra):
    if not days:
        return None
    previous = model.objects.filter(**{
        field + "__gte": cutoff - timedelta(days=days),
        field + "__lt": cutoff,
        **extra,
    }).aggregate(total=Sum("amount_paise"))["total"] or 0
    return {"previous": previous, "delta": current - previous}


def trend(charges, payments, today, cutoff):
    billed = Counter()
    received = Counter()
    courses = {code: {"label": info["label"], "billed": 0, "paid": 0}
               for code, info in get_courses().items()}
    for row in charges:
        billed[row.charged_on] += row.amount_paise
        courses[row.course_code or row.learner.course_code]["billed"] += row.amount_paise
    for row in payments:
        received[row.paid_on] += row.amount_paise
        courses[row.learner.course_code]["paid"] += row.amount_paise

    first = cutoff or min([today, *billed, *received])
    span = (today - first).days + 1
    # Bound the number of plotted points even on long-running installations.
    step = max(1, (span + 89) // 90)
    series = []
    for offset in range(0, span, step):
        start = first + timedelta(days=offset)
        end = first + timedelta(days=min(offset + step, span) - 1)
        series.append({"start": start.isoformat(), "end": end.isoformat(),
                       "billed": 0, "paid": 0})
    for field, totals in (("billed", billed), ("paid", received)):
        for day, amount in totals.items():
            series[(day - first).days // step][field] += amount
    ranked = sorted(courses.values(), key=lambda row: (-row["paid"], -row["billed"]))
    peak = max((max(row["paid"], row["billed"]) for row in ranked), default=0)
    for row in ranked:
        for field in ("paid", "billed"):
            row[field + "_width"] = round(100 * row[field] / peak, 2) if peak else 0
    return {"series": series, "step": step, "first": first, "courses": ranked,
            "payments": len(payments), "charges": len(charges),
            "average": int((Decimal(sum(received.values())) / len(payments)).to_integral_value(rounding=ROUND_HALF_UP)) if payments else 0}
