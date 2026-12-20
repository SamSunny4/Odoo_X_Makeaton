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


def allocate_payments_by_course(charges, payments):
    """Allocate each learner's confirmed payments FIFO across their non-voided charges."""
    from collections import defaultdict

    by_learner_charges = defaultdict(list)
    for charge in sorted(charges, key=lambda c: (c.charged_on, c.pk)):
        by_learner_charges[charge.learner_id].append(
            [charge.course_code or charge.learner.course_code, charge.amount_paise]
        )
    # Track total paid per learner up to each payment in chronological order.
    consumed = defaultdict(int)
    allocated = []
    for payment in sorted(payments, key=lambda p: (p.paid_on, p.pk)):
        remaining = payment.amount_paise
        buckets = by_learner_charges.get(payment.learner_id, [])
        offset = consumed[payment.learner_id]
        consumed[payment.learner_id] += payment.amount_paise
        skip = offset
        for code, amount in buckets:
            if remaining <= 0:
                break
            if skip >= amount:
                skip -= amount
                continue
            avail = amount - skip
            skip = 0
            take = min(remaining, avail)
            allocated.append((payment, code, take))
            remaining -= take
        if remaining > 0:
            allocated.append((payment, payment.learner.course_code, remaining))
    return allocated


def trend(charges, payments, today, cutoff):
    billed = Counter()
    received = Counter()
    courses = {code: {"label": info["label"], "billed": 0, "paid": 0}
               for code, info in get_courses().items()}
    for row in charges:
        billed[row.charged_on] += row.amount_paise
        courses[row.course_code or row.learner.course_code]["billed"] += row.amount_paise
    learner_ids = {p.learner_id for p in payments}
    if learner_ids:
        all_charges = list(
            Charge.objects.filter(
                learner_id__in=learner_ids, voided_at__isnull=True, charged_on__lte=today
            ).select_related("learner")
        )
        window_ids = {p.pk for p in payments}
        prior_objs = list(
            Payment.objects.filter(
                learner_id__in=learner_ids,
                status=Payment.Status.CONFIRMED,
                paid_on__lt=cutoff,
            ).select_related("learner")
        ) if cutoff is not None else []
        for payment, code, amount in allocate_payments_by_course(all_charges, prior_objs + list(payments)):
            if payment.pk in window_ids:
                received[payment.paid_on] += amount
                courses[code]["paid"] += amount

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
