import csv
import uuid
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Sum, Min
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from office.pricing import get_courses
from core.models import Instructor, Learner, Vehicle
from core.roles import require_role, role_of
from office.models import Charge, Payment, TestAttempt
from office.services import GST_RATES, gst_breakdown, ledger_totals
from timetable.models import Lesson, ServiceLog, VehicleOutage, VehicleProfile
from timetable.services import _local_bounds
from .booking import profile
from .models import Fine, Fuel, Review


class ExpenseForm(forms.Form):
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.order_by("code"))
    amount = forms.DecimalField(label="Amount in INR", decimal_places=2, min_value=Decimal("0.01"), max_value=1000000)
    request_key = forms.CharField(max_length=64, required=False, widget=forms.HiddenInput)


class FuelForm(ExpenseForm):
    day = forms.DateField(initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    litres = forms.DecimalField(min_value=Decimal("0.01"), max_value=999, decimal_places=2)
    odometer = forms.IntegerField(label="Odometer in km", min_value=0, max_value=9999999)

    def clean_day(self):
        day = self.cleaned_data["day"]
        if day > timezone.localdate():
            raise forms.ValidationError("Fuel purchase must be dated today or earlier.")
        return day


class FineForm(ExpenseForm):
    occurred = forms.DateTimeField(widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))

    def clean_occurred(self):
        when = self.cleaned_data["occurred"]
        if when > timezone.now():
            raise forms.ValidationError("Incident must be in the past.")
        return when


class FeeForm(forms.Form):
    kind = forms.ChoiceField(choices=[("school", "Licence service"), ("gov", "Government fee")])
    amount = forms.DecimalField(decimal_places=2, min_value=Decimal("0.01"), max_value=1000000)
    key = forms.UUIDField(initial=uuid.uuid4, widget=forms.HiddenInput)


@never_cache
@require_role("admin", "learner")
@require_http_methods(["GET", "POST"])
def statement(request, pk):
    person = profile(request, pk)
    form = FeeForm()
    if request.method == "POST":
        if role_of(request.user) != "admin" or person.stage != "enrolled" or person.course_exit == Learner.Exit.WITHDRAWN:
            raise Http404
        form = FeeForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            Charge.objects.get_or_create(request_key="fee:" + data["key"].hex, defaults=dict(
                learner=person, course_code=person.course_code, charged_on=timezone.localdate(),
                amount_paise=int(data["amount"] * 100), label=Charge.Kind(data["kind"]).label,
                kind=data["kind"], created_by=request.user))
            return redirect("statement", pk)
    charges = list(person.charges.filter(voided_at__isnull=True, charged_on__lte=timezone.localdate()))
    gst_enabled = request.GET.get("gst") == "1"
    raw_rate = request.GET.get("rate", "18")
    rate_pct = int(raw_rate) if raw_rate.isdecimal() and int(raw_rate) in GST_RATES else 18
    gst = gst_breakdown(charges, rate_pct=rate_pct) if gst_enabled else None
    return render(request, "academy/statement.html", dict(person=person, form=form,
        payments=Payment.objects.filter(learner=person, status=Payment.Status.CONFIRMED, paid_on__lte=timezone.localdate()),
        demo_payments=Payment.objects.filter(learner=person, status=Payment.Status.DEMO, paid_on__lte=timezone.localdate()),
        charges=charges, gst_enabled=gst_enabled, gst=gst, gst_rate=rate_pct, gst_rates=GST_RATES,
        today=timezone.localdate(), **ledger_totals(person)))


def forecast():
    readings = defaultdict(list)
    for v, day, km in Fuel.objects.order_by("day", "odometer").values_list("vehicle_id", "day", "odometer"):
        readings[v].append((day, km))
    rows = []
    for p in VehicleProfile.objects.select_related("vehicle").filter(active=True).order_by("vehicle__code"):
        points = readings[p.vehicle_id]
        remaining = p.last_service_km + p.service_interval_km - p.odometer_km
        predicted = None
        if len(points) >= 2:
            elapsed = (points[-1][0] - points[0][0]).days
            distance = points[-1][1] - points[0][1]
            if elapsed and distance > 0:
                days = round(max(0, remaining) * elapsed / distance)
                if days <= 3650:
                    predicted = points[-1][0] + timedelta(days=days)
        due = min(filter(None, (predicted, p.next_service_due)), default=None)
        rows.append(dict(vehicle=p.vehicle, remaining=remaining, due=due, predicted=predicted))
    return rows


def match_fines_for_lesson(lesson):
    """Link any unmatched fines overlapping a newly completed lesson (driver stays unconfirmed)."""
    if lesson.status != Lesson.Status.COMPLETED:
        return 0
    return Fine.objects.filter(
        vehicle_id=lesson.vehicle_id,
        lesson__isnull=True,
        occurred__gte=lesson.start,
        occurred__lt=lesson.end,
    ).update(lesson=lesson)


def _update_avg_kmpl(profile):
    rows = list(Fuel.objects.filter(vehicle=profile.vehicle).order_by("day", "odometer"))
    if len(rows) < 2:
        return
    distance = rows[-1].odometer - rows[0].odometer
    litres = sum(r.litres for r in rows[1:])
    if distance > 0 and litres > 0:
        avg = (Decimal(distance) / litres).quantize(Decimal("0.1"))
        if Decimal("1.0") <= avg <= Decimal("200.0"):
            profile.avg_kmpl = avg
            profile.save(update_fields=["avg_kmpl"])


@never_cache
@require_role("admin")
@require_http_methods(["GET", "POST"])
def operations(request):
    action = request.POST.get("action")
    fuel = FuelForm(request.POST if action == "fuel" else None, initial={"request_key": f"fuel-{uuid.uuid4().hex}"})
    fine = FineForm(request.POST if action == "fine" else None, initial={"request_key": f"fine-{uuid.uuid4().hex}"})
    if request.method == "POST":
        with transaction.atomic():
            if action == "fuel" and fuel.is_valid():
                data = fuel.cleaned_data
                key = data.pop("request_key", "") or f"fuel-{uuid.uuid4().hex}"
                if Fuel.objects.filter(request_key=key).exists():
                    messages.info(request, "Duplicate fuel entry ignored.")
                    return redirect("operations")
                p = get_object_or_404(VehicleProfile, vehicle=data["vehicle"])
                logs = Fuel.objects.filter(vehicle=p.vehicle)
                slogs = ServiceLog.objects.filter(vehicle=p.vehicle)
                km = data["odometer"]
                if (logs.filter(day__lt=data["day"], odometer__gt=km).exists()
                        or logs.filter(day__gt=data["day"], odometer__lt=km).exists()
                        or slogs.filter(service_date__lt=data["day"], odometer_km__gt=km).exists()
                        or slogs.filter(service_date__gt=data["day"], odometer_km__lt=km).exists()):
                    fuel.add_error("odometer", "Reading conflicts with the fuel or service odometer log.")
                else:
                    Fuel.objects.create(request_key=key, paise=int(data.pop("amount") * 100), **data)
                    if km > p.odometer_km:
                        p.odometer_km = km
                        p.save(update_fields=["odometer_km"])
                    _update_avg_kmpl(p)
                    return redirect("operations")
            elif action == "fine" and fine.is_valid():
                data = fine.cleaned_data
                key = data.pop("request_key", "") or f"fine-{uuid.uuid4().hex}"
                if Fine.objects.filter(request_key=key).exists():
                    messages.info(request, "Duplicate fine entry ignored.")
                    return redirect("operations")
                lesson = Lesson.objects.filter(vehicle=data["vehicle"], status="completed",
                    start__lte=data["occurred"], end__gt=data["occurred"]).first()
                Fine.objects.create(request_key=key, lesson=lesson, paise=int(data.pop("amount") * 100), **data)
                messages.info(request, "Check the matched lesson before confirming the driver." if lesson
                              else "No completed lesson matched yet. It will re-check when lessons are completed.")
                return redirect("operations")
            elif action == "rematch":
                matched = 0
                for item in Fine.objects.filter(lesson__isnull=True):
                    lesson = Lesson.objects.filter(
                        vehicle=item.vehicle, status="completed",
                        start__lte=item.occurred, end__gt=item.occurred,
                    ).first()
                    if lesson:
                        item.lesson = lesson
                        item.save(update_fields=["lesson"])
                        matched += 1
                messages.info(request, f"Matched {matched} fine(s) to completed lessons.")
                return redirect("operations")
            elif action == "confirm":
                key = request.POST.get("fine", "")
                if not key.isdecimal() or len(key) > 18:
                    raise Http404
                record = get_object_or_404(Fine, pk=key, lesson__isnull=False)
                if request.POST.get("driver") not in ("learner", "instructor", "unknown"):
                    raise Http404
                record.driver = request.POST["driver"]
                record.confirmed_by = None if record.driver == "unknown" else request.user
                record.save()
                return redirect("operations")
    return render(request, "academy/operations.html", dict(
        fuel=fuel, fine=fine, predictions=forecast(),
        logs=Fuel.objects.select_related("vehicle").order_by("-day", "-id")[:30],
        fines=Fine.objects.select_related("vehicle", "lesson__learner", "lesson__instructor").order_by("-occurred")))


def report_data(days):
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    lower, upper = _local_bounds(start)[0], _local_bounds(today)[1]
    cohort = Learner.objects.filter(created_at__gte=lower, created_at__lt=upper)
    first = TestAttempt.objects.values("learner_id").annotate(first=Min("test_date")).filter(first__range=(start, today))
    attempts = list(TestAttempt.objects.filter(learner_id__in=first.values("learner_id"))
                    .order_by("learner_id", "test_date").values_list("learner_id", "result"))
    results = {}
    for learner_id, result in attempts:
        results.setdefault(learner_id, result)
    from office.revenue import allocate_payments_by_course

    window_payments = list(
        Payment.objects.filter(status=Payment.Status.CONFIRMED, paid_on__range=(start, today))
        .select_related("learner")
    )
    paid = Counter()
    if window_payments:
        lids = {p.learner_id for p in window_payments}
        all_charges = list(
            Charge.objects.filter(
                learner_id__in=lids, voided_at__isnull=True, charged_on__lte=today
            ).select_related("learner")
        )
        prior = list(
            Payment.objects.filter(
                learner_id__in=lids, status=Payment.Status.CONFIRMED, paid_on__lt=start
            ).select_related("learner")
        )
        window_ids = {p.pk for p in window_payments}
        for payment, code, amount in allocate_payments_by_course(all_charges, prior + window_payments):
            if payment.pk in window_ids:
                paid[code] += amount
    minutes = Counter()
    pay_paise = Counter()
    rates = {
        coach.pk: getattr(getattr(coach, "profile", None), "hourly_paise", 0) or 0
        for coach in Instructor.objects.select_related("profile").order_by("code")
    }
    for coach, a, b, snapshot in Lesson.objects.filter(
        status="completed", start__gte=lower, start__lt=upper
    ).values_list("instructor_id", "start", "end", "instructor_rate_paise"):
        mins = int((b - a).total_seconds() / 60)
        rate = snapshot if snapshot is not None else rates.get(coach, 0)
        minutes[coach] += mins
        pay_paise[coach] += (mins * rate + 30) // 60
    payroll = [
        (coach.code, minutes[coach.pk], rates.get(coach.pk, 0), pay_paise[coach.pk])
        for coach in Instructor.objects.select_related("profile").order_by("code")
    ]
    outages = Counter(VehicleOutage.objects.filter(starts_at__gte=lower, starts_at__lt=upper)
                      .values_list("vehicle_id", flat=True))
    fuel = dict(Fuel.objects.filter(day__range=(start, today)).values("vehicle_id")
                .annotate(cost=Sum("paise")).values_list("vehicle_id", "cost"))
    service = dict(ServiceLog.objects.filter(service_date__range=(start, today)).values("vehicle_id")
                   .annotate(cost=Sum("cost_paise")).values_list("vehicle_id", "cost"))
    fines = dict(Fine.objects.filter(occurred__gte=lower, occurred__lt=upper).values("vehicle_id")
                 .annotate(cost=Sum("paise")).values_list("vehicle_id", "cost"))
    fleet = [
        (
            v.code, outages[v.pk], fuel.get(v.pk, 0),
            service.get(v.pk, 0), fines.get(v.pk, 0),
            fuel.get(v.pk, 0) + service.get(v.pk, 0) + fines.get(v.pk, 0),
        )
        for v in Vehicle.objects.order_by("code")
    ]
    return dict(
        days=days, start=start, today=today, leads=cohort.count(),
        converted=cohort.filter(stage="enrolled").exclude(course_exit=Learner.Exit.WITHDRAWN).count(),
        withdrawn_cohort=cohort.filter(stage="enrolled", course_exit=Learner.Exit.WITHDRAWN).count(),
        tested=len(results), passed=sum(r == "pass" for r in results.values()),
        payroll=payroll, total_pay=sum(r[-1] for r in payroll),
        fuel_total=sum(fuel.values()), service_total=sum(service.values()),
        fine_total=sum(fines.values()),
        combined_fleet_total=sum(r[-1] for r in fleet),
        courses=[(v["label"], paid.get(k, 0)) for k, v in get_courses().items()],
        fleet=fleet,
    )


@never_cache
@require_role("admin")
@require_safe
def reports(request):
    window = request.GET.get("days", "30")
    data = report_data(int(window) if window in ("1", "7", "30", "90") else 30)
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="firstgear.csv"'
        writer = csv.writer(response)
        writer.writerow(["Start", "End", "Enquiries", "Converted", "First tests", "First passes"])
        writer.writerow([data[k] for k in ("start", "today", "leads", "converted", "tested", "passed")])
        for key, columns in (("courses", ["Course", "Collected paise"]),
                ("payroll", ["Coach", "Minutes", "Rate paise/hr", "Pay paise"]),
                ("fleet", ["Vehicle", "Outages", "Fuel paise", "Service paise", "Fine paise", "Combined paise"])):
            writer.writerow(columns)
            for row in data[key]:
                writer.writerow(["'" + x if isinstance(x, str) and x.startswith(("=", "-", "+", "@")) else x for x in row])
        return response
    data["reviews"] = Review.objects.select_related("learner").order_by("-pk")[:10]
    return render(request, "academy/reports.html", data)


@never_cache
@require_role("admin", "learner")
@require_safe
def certificate(request, pk):
    person = profile(request, pk)
    code = request.GET.get("course") or person.course_code
    if person.course_exit == Learner.Exit.WITHDRAWN:
        raise Http404
    if code == person.course_code:
        if person.course_exit != Learner.Exit.COMPLETED:
            raise Http404
        label = person.get_course_code_display()
    else:
        enrolment = get_object_or_404(
            person.enrolments, course_code=code, is_primary=False, course_exit=Learner.Exit.COMPLETED
        )
        label = enrolment.get_course_code_display()
    return render(request, "academy/certificate.html", {
        "person": person, "course_label": label, "course_code": code, "issued": timezone.localdate(),
    })
