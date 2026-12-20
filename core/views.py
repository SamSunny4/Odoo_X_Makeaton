import csv
import json

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from office import services as office
from timetable import fleet as timetable_fleet
from timetable import services as timetable

from .models import Learner
from .roles import ROLES, require_role, role_of


ALLOWED_REVENUE_WINDOWS = {"1": 1, "7": 7, "30": 30, "90": 90, "all": None}


@never_cache
@require_role("admin")
@require_safe
def revenue(request):
    window_key = request.GET.get("days", "30")
    if window_key not in ALLOWED_REVENUE_WINDOWS:
        window_key = "30"
    days = ALLOWED_REVENUE_WINDOWS[window_key]
    today = timezone.localdate()

    rev = office.revenue_summary(days=days, today=today)
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="firstgear-revenue-{window_key}-{today}.csv"'
        writer = csv.writer(response)
        writer.writerow(["From", "Through", "Billed (INR)", "Collected (INR)"])
        for row in rev["trend"]["series"]:
            writer.writerow([row["start"], row["end"], *(
                f"{value // 100}.{value % 100:02d}" for value in (row["billed"], row["paid"])
            )])
        return response

    rev["unpaid_learners"].sort(key=lambda row: -row["outstanding_paise"])
    econ = timetable_fleet.fleet_economics(days=days, today=today)
    collected_basis = (
        rev["window_collected_paise"] if days is not None else rev["collected_paise"]
    )
    recorded_costs = econ["maintenance_window_paise"] + econ["window_operating_paise"]
    net_cash_paise = collected_basis - recorded_costs

    return render(
        request,
        "core/revenue.html",
        {
            "window_key": window_key,
            "days": days,
            "today": today,
            "rev": rev,
            "econ": econ,
            "collected_basis_paise": collected_basis,
            "recorded_costs_paise": recorded_costs,
            "net_cash_paise": net_cash_paise,
        },
    )


@never_cache
@require_role(*ROLES)
@require_safe
def home(request):
    role = role_of(request.user)
    context = {"today": timezone.localdate()}
    if role == "learner":
        profile = getattr(request.user, "learner", None)
    elif role == "instructor":
        profile = getattr(request.user, "instructor", None)
    else:
        profile = None
    if role != "admin" and profile is None:
        return render(request, "core/home.html", {"missing_profile": True, **context})

    from datetime import timedelta
    from timetable.models import Lesson
    tomorrow = context["today"] + timedelta(days=1)
    reminders = Lesson.objects.filter(start__date=tomorrow, status="booked", change_pending=False).select_related(
        "vehicle", "instructor", "learner")
    if role == "learner":
        reminders = reminders.filter(learner=profile)
        context["licence_result"] = getattr(getattr(profile, "licence_record", None), "test_result", None)
    elif role == "instructor":
        reminders = reminders.filter(instructor=profile)
    context["reminders"] = reminders
    schedule = timetable.summary(request.user)
    context["schedule"] = schedule
    if role == "admin":
        from django.db.models import Q
        from timetable.models import LeaveRequest, TestChecklist, VehicleIssue
        now = timezone.now()
        context["alerts"] = office.summary(request.user)["expiry_alerts"]
        context["actionable_callbacks"] = office.active_callback_count(context["today"])
        context["overdue_installments"] = office.overdue_installment_summary(context["today"])
        context["pending_leave_count"] = LeaveRequest.objects.filter(
            status="pending", date__gte=context["today"], instructor__profile__active=True
        ).count()
        context["open_issues_count"] = (
            VehicleIssue.objects.filter(reviewed_at__isnull=True).count()
            + TestChecklist.objects.filter(has_issue=True, reviewed_at__isnull=True).count()
        )
        context["overdue_outcomes_count"] = Lesson.objects.filter(
            status=Lesson.Status.BOOKED, change_pending=False
        ).filter(
            Q(outcome_review_needed=True) | Q(end__lte=now - timedelta(hours=2))
        ).count()
    elif role == "instructor":
        from timetable import weather
        from timetable.fleet import instructor_compliance
        from timetable.models import InstructorLeave, InstructorProfile

        now = timezone.now()
        assigned = Lesson.objects.filter(instructor=profile)
        pending, tests = timetable.instructor_tasks(profile, now)
        context.update(
            now=now,
            tomorrow=tomorrow,
            next_lesson=assigned.filter(status=Lesson.Status.BOOKED, end__gt=now)
            .select_related("vehicle", "learner").first(),
            pending_count=pending.count(),
            test_count=tests.count(),
        )
        inst_profile = InstructorProfile.objects.filter(instructor=profile).first()
        on_leave_today = InstructorLeave.objects.filter(
            instructor=profile, date=context["today"]
        ).exists()
        context.update(
            {
                "instructor_profile": inst_profile,
                "instructor_on_leave_today": on_leave_today,
                "instructor_compliance": instructor_compliance(
                    profile,
                    inst_profile,
                    today=context["today"],
                    on_leave_today=on_leave_today,
                ),
                "instructor_upcoming_leaves": list(
                    InstructorLeave.objects.filter(
                        instructor=profile, date__gte=context["today"]
                    ).order_by("date")[:5]
                ),
            }
        )
        if context["next_lesson"]:
            weather.apply_forecast([context["next_lesson"]], now)
            context["next_lesson_day"] = timezone.localdate(context["next_lesson"].start)
        return render(request, "core/instructor_home.html", context)
    elif role == "learner":
        from academy.models import Quiz
        from academy.signs import PREVIEWS
        context["previews"] = PREVIEWS
        context["latest"] = Quiz.objects.filter(learner=profile).order_by("-taken", "-pk").first()
        context["balance"] = office.summary(request.user)["balance_paise"]
        if profile.stage == Learner.Stage.ENROLLED:
            enrolments = office.learner_enrolments(profile)
            context["enrolments"] = enrolments
            context["active_enrolment"] = next(
                (item for item in enrolments if item["course_exit"] == ""), None
            )
            if schedule["available"] is not None and schedule["reserved"] is not None:
                context["unused"] = schedule["available"] + schedule["reserved"]
                context["credits"] = timetable.credit_breakdown(profile, schedule)
    return render(request, "core/home.html", context)


@require_safe
def manifest(request):
    data = {
        "name": "FirstGear · Pune Driving School",
        "short_name": "FirstGear",
        "description": "Driving lessons, timetables, learner records, and fleet compliance for FirstGear Pune.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#0a0a0b",
        "theme_color": "#0a0a0b",
        "icons": [
            {
                "src": "/static/brand/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/brand/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/brand/icon-512-maskable.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
        "shortcuts": [
            {"name": "Student Register", "url": "/register/", "short_name": "Register"},
            {"name": "Sign In", "url": "/login/", "short_name": "Sign in"},
        ],
    }
    return HttpResponse(
        json.dumps(data, indent=2),
        content_type="application/manifest+json; charset=utf-8",
    )


@require_safe
def service_worker(request):
    # Cache only public static assets and the offline fallback; never cache authenticated HTML or POST forms.
    js = """const CACHE_NAME = "firstgear-static-v4";
const PRECACHE_URLS = [
  "/offline/",
  "/static/core/base.css?v=4",
  "/static/core/mobile.js",
  "/static/core/manrope.woff2",
  "/static/brand/lesson-car.webp",
  "/static/brand/learner-placeholder.svg",
  "/static/core/theme.js",
  "/static/core/pwa.js",
  "/static/office/landing.css",
  "/static/brand/firstgear-favicon.svg",
  "/static/brand/icon-192.png",
  "/static/brand/icon-512.png",
  "/static/brand/apple-touch-icon.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_URLS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(req).then((cached) => {
        const fetched = fetch(req).then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return res;
        }).catch(() => cached);
        return cached || fetched;
      })
    );
    return;
  }

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(() => caches.match("/offline/"))
    );
  }
});
"""
    response = HttpResponse(js, content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


@require_safe
def offline(request):
    return render(request, "core/offline.html")
