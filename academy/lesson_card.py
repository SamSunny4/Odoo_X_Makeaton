from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from academy.models import Attendance, Quiz, SkillMilestone
from core.courses import COURSES, COURSE_REQUIREMENTS, CURRICULUM
from core.models import Instructor, Learner
from core.roles import require_role, role_of
from office.models import LicenceRecord
from timetable.models import Lesson

STATUS_RANK = {
    SkillMilestone.Status.NOT_STARTED: 0,
    SkillMilestone.Status.PRACTISING: 1,
    SkillMilestone.Status.CONFIDENT: 2,
    SkillMilestone.Status.TEST_READY: 3,
}


def _status_for_rating(rating):
    if rating is None:
        return SkillMilestone.Status.NOT_STARTED
    if rating >= 5:
        return SkillMilestone.Status.TEST_READY
    if rating >= 3:
        return SkillMilestone.Status.CONFIDENT
    return SkillMilestone.Status.PRACTISING


def _match_curriculum_code(course_code, skill_text):
    needle = (skill_text or "").strip().casefold()
    if not needle:
        return None
    for code, label in CURRICULUM.get(course_code, ()):
        if needle == label.casefold() or needle == code.casefold():
            return code
    return None


def sync_milestone_from_lesson(lesson):
    """Promote the matching SkillMilestone monotonically when a practice lesson is completed."""
    if lesson.purpose != Lesson.Purpose.PRACTICE or lesson.status != Lesson.Status.COMPLETED:
        return None
    code = _match_curriculum_code(lesson.learner.course_code, lesson.skill)
    if not code:
        return None
    target = _status_for_rating(lesson.rating)
    if target == SkillMilestone.Status.NOT_STARTED:
        return None
    milestone, created = SkillMilestone.objects.get_or_create(
        learner=lesson.learner,
        code=code,
        defaults={
            "status": target,
            "updated_by": lesson.resolved_by,
        },
    )
    if not created and STATUS_RANK.get(target, 0) > STATUS_RANK.get(milestone.status, 0):
        milestone.status = target
        milestone.updated_by = lesson.resolved_by
        milestone.save(update_fields=["status", "updated_by", "updated_at"])
    return milestone


def build_lesson_card(learner):
    from office.pricing import get_courses

    course_code = learner.course_code
    course = get_courses().get(course_code, {"label": course_code, "included": 0})
    curriculum = CURRICULUM.get(course_code, ())
    reqs = COURSE_REQUIREMENTS.get(course_code, {"theory": 0, "signs": 0, "simulator": 0})

    saved = {
        row.code: row
        for row in SkillMilestone.objects.filter(learner=learner).select_related("updated_by")
    }
    lessons = list(
        Lesson.objects.filter(
            learner=learner,
            purpose=Lesson.Purpose.PRACTICE,
            status=Lesson.Status.COMPLETED,
        )
        .select_related("instructor")
        .order_by("start", "pk")
    )

    by_code = {}
    extra_by_skill = {}
    for lesson in lessons:
        code = _match_curriculum_code(course_code, lesson.skill)
        if code:
            by_code.setdefault(code, []).append(lesson)
        elif (lesson.skill or "").strip():
            key = lesson.skill.strip()
            extra_by_skill.setdefault(key, []).append(lesson)

    status_labels = dict(SkillMilestone.Status.choices)
    items = []
    for code, label in curriculum:
        row = saved.get(code)
        history = by_code.get(code, [])
        latest = history[-1] if history else None
        derived = _status_for_rating(latest.rating) if latest else SkillMilestone.Status.NOT_STARTED
        saved_status = row.status if row else SkillMilestone.Status.NOT_STARTED
        if STATUS_RANK.get(derived, 0) > STATUS_RANK.get(saved_status, 0):
            effective = derived
        else:
            effective = saved_status
        items.append(
            {
                "code": code,
                "label": label,
                "status": effective,
                "status_label": status_labels.get(effective, effective),
                "attempts": len(history),
                "rating": latest.rating if latest else None,
                "last_date": latest.start if latest else None,
                "last_coach": latest.instructor.code if latest else "",
                "last_note": latest.note if latest else "",
                "updated_at": row.updated_at if row else (latest.completed_at if latest else None),
            }
        )

    extra_skills = [
        {
            "label": label,
            "attempts": len(history),
            "rating": history[-1].rating,
            "last_date": history[-1].start,
            "last_coach": history[-1].instructor.code,
            "last_note": history[-1].note,
        }
        for label, history in sorted(extra_by_skill.items(), key=lambda pair: pair[0].casefold())
    ]

    attendance_counts = {"theory": 0, "signs": 0, "simulator": 0}
    for subject in Attendance.objects.filter(learner=learner).values_list("subject", flat=True):
        if subject in attendance_counts:
            attendance_counts[subject] += 1
    latest_quiz = Quiz.objects.filter(learner=learner).order_by("-taken", "-pk").first()
    signs_done = max(attendance_counts["signs"], 1 if latest_quiz else 0)
    theory_done = attendance_counts["theory"]
    simulator_done = attendance_counts["simulator"]

    completed_lessons = len(lessons)
    required_lessons = course["included"]
    skills_ready = sum(1 for item in items if item["status"] == SkillMilestone.Status.TEST_READY)
    skills_confident = sum(
        1
        for item in items
        if item["status"] in (SkillMilestone.Status.CONFIDENT, SkillMilestone.Status.TEST_READY)
    )
    skills_total = len(items)

    blockers = []
    if required_lessons and completed_lessons < required_lessons:
        remaining = required_lessons - completed_lessons
        blockers.append(f"{remaining} more practice lesson{'s' if remaining != 1 else ''} remaining ({completed_lessons}/{required_lessons}).")
    if reqs["theory"] and theory_done < reqs["theory"]:
        blockers.append(f"Theory class attendance incomplete ({theory_done}/{reqs['theory']}).")
    if reqs["signs"] and signs_done < reqs["signs"]:
        blockers.append(f"Road signs class or quiz not recorded ({signs_done}/{reqs['signs']}).")
    if reqs["simulator"] and simulator_done < reqs["simulator"]:
        blockers.append(f"Simulator sessions incomplete ({simulator_done}/{reqs['simulator']}).")
    if skills_total and skills_ready < skills_total:
        remaining_skills = skills_total - skills_ready
        blockers.append(f"{remaining_skills} curriculum skill{'s' if remaining_skills != 1 else ''} not yet marked Test-ready ({skills_ready}/{skills_total}).")

    readiness = {
        "completed_lessons": completed_lessons,
        "required_lessons": required_lessons,
        "theory_done": theory_done,
        "theory_required": reqs["theory"],
        "signs_done": signs_done,
        "signs_required": reqs["signs"],
        "simulator_done": simulator_done,
        "simulator_required": reqs["simulator"],
        "skills_ready": skills_ready,
        "skills_confident": skills_confident,
        "skills_total": skills_total,
        "ready": not blockers,
        "blockers": blockers,
    }
    return {
        "course": course,
        "items": items,
        "extra_skills": extra_skills,
        "readiness": readiness,
        "status_choices": SkillMilestone.Status.choices,
        "record": LicenceRecord.objects.filter(learner=learner).first(),
        "latest_quiz": latest_quiz,
    }


def _scoped_learner(request, pk):
    role = role_of(request.user)
    if role == "admin":
        return get_object_or_404(Learner, pk=pk), role
    if role == "learner":
        return get_object_or_404(Learner, pk=pk, user=request.user), role
    instructor = Instructor.objects.filter(user=request.user).first()
    if instructor is None:
        raise PermissionDenied
    learner = get_object_or_404(Learner, pk=pk)
    assigned = Lesson.objects.filter(
        learner=learner,
        instructor=instructor,
        status__in=(Lesson.Status.BOOKED, Lesson.Status.NEEDS_RESCHEDULE),
    ).exists()
    if not assigned:
        raise PermissionDenied
    return learner, role


@never_cache
@require_role("admin", "learner", "instructor")
@require_http_methods(["GET", "POST"])
def view(request, pk):
    learner, role = _scoped_learner(request, pk)
    can_edit = role in ("admin", "instructor") and learner.course_exit != Learner.Exit.WITHDRAWN
    if request.method == "POST":
        if role == "learner":
            raise PermissionDenied
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            messages.error(request, "This learner has withdrawn. Milestones are read-only.")
            return redirect("lesson_card", pk=learner.pk)
        code = request.POST.get("code", "")
        status = request.POST.get("status", "")
        valid_codes = {item[0] for item in CURRICULUM.get(learner.course_code, ())}
        if code not in valid_codes or status not in SkillMilestone.Status.values:
            messages.error(request, "Select a valid skill milestone and status.")
            return redirect("lesson_card", pk=learner.pk)
        SkillMilestone.objects.update_or_create(
            learner=learner,
            code=code,
            defaults={"status": status, "updated_by": request.user},
        )
        messages.success(request, "Lesson card milestone updated.")
        return redirect("lesson_card", pk=learner.pk)

    context = build_lesson_card(learner)
    context.update(
        person=learner,
        role=role,
        can_edit=can_edit,
        today=timezone.localdate(),
    )
    return render(request, "academy/lesson_card.html", context)
