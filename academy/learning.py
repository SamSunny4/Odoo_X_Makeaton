import uuid
from collections import defaultdict
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.templatetags.static import static
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.models import Learner
from core.roles import require_role, role_of
from office.models import Callback
from office.services import schedule_callback
from office.validators import reject_id_like_text
from timetable.models import Lesson

from .booking import profile
from .models import Attendance, EnrolmentFile, FamilyAccess, Quiz, Review
from .portraits import prepare_photo, save_photo
from .signs import GROUPS, PREVIEWS, QUESTIONS


@never_cache
@require_role("learner")
@require_safe
def road_signs(request):
    person = get_object_or_404(Learner, user=request.user)
    return render(request, "academy/signs.html", {
        "person": person, "groups": GROUPS, "count": sum(map(len, GROUPS.values())),
    })


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ["rating", "comment", "interested"]

    rating = forms.IntegerField(min_value=1, max_value=5, label="School rating out of 5")
    comment = forms.CharField(max_length=300, validators=[reject_id_like_text])
    interested = forms.BooleanField(required=False, label="Call me about a refresher lesson")


class AttendanceForm(forms.ModelForm):
    class Meta:
        model = Attendance
        fields = ["subject", "day"]
        widgets = {"day": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_day(self):
        day = self.cleaned_data["day"]
        if day > timezone.localdate():
            raise forms.ValidationError("Record attendance after the class.")
        return day


def progress(person, *, course_code=None):
    from django.db.models import Q

    skills = defaultdict(list)
    lessons = Lesson.objects.filter(learner=person, status="completed", purpose="practice")
    if course_code:
        if course_code == person.course_code:
            lessons = lessons.filter(Q(enrolment__isnull=True) | Q(enrolment__course_code=course_code))
        else:
            lessons = lessons.filter(enrolment__course_code=course_code)
    for skill, rating in lessons.values_list("skill", "rating"):
        if rating:
            skills[skill.strip().capitalize() or "General driving"].append(rating)
    scores = sorted([(name, round(sum(values) * 20 / len(values))) for name, values in skills.items()],
                    key=lambda pair: pair[1])
    practical = round(sum(score for _, score in scores) / len(scores)) if scores else None
    quizzes = list(Quiz.objects.filter(learner=person).order_by("-taken", "-pk")[:5])
    latest = quizzes[0] if quizzes else None
    change = latest.percent - quizzes[-1].percent if len(quizzes) > 1 else None
    combined = round((practical + latest.percent) / 2) if latest and scores else None
    return dict(scores=scores, practical=practical, latest=latest, combined=combined,
                weak=[name for name, score in scores if score < 80][:2],
                completed=lessons.count(), quizzes=quizzes[::-1], change=change,
                attendance=Attendance.objects.filter(learner=person).order_by("-day"))


@never_cache
@require_role("learner", "admin")
@require_http_methods(["GET", "POST"])
def learning(request, pk):
    person = profile(request, pk)
    admin = role_of(request.user) == "admin"
    record = getattr(person, "licence_record", None)
    passed = record and record.test_result == "pass"
    review = ReviewForm(instance=getattr(person, "review", None))
    attendance = AttendanceForm(initial={"day": timezone.localdate()})
    feedback = []
    result_key = f"sign_result_{person.pk}"
    if request.method == "POST":
        action = request.POST.get("action")
        if admin and action == "attendance":
            if person.stage != Learner.Stage.ENROLLED or person.course_exit == Learner.Exit.WITHDRAWN:
                messages.error(request, "Attendance applies only to active enrolled learners.")
                return redirect("learn", pk)
            attendance = AttendanceForm(request.POST)
            if attendance.is_valid():
                _, added = Attendance.objects.get_or_create(learner=person, **attendance.cleaned_data)
                messages.info(request, "Attendance saved." if added else "Already counted for that day.")
                return redirect("learn", pk)
        elif admin and action == "remove_attendance":
            entry_id = request.POST.get("entry_id", "")
            if entry_id.isdecimal():
                Attendance.objects.filter(learner=person, pk=int(entry_id)).delete()
                messages.success(request, "Attendance entry removed.")
            return redirect(reverse("learn", args=[pk]) + "#attendance")
        elif not admin and action == "quiz":
            answers = [request.POST.get(f"q{i}") for i in range(len(QUESTIONS))]
            if any(a not in ("0", "1", "2") for a in answers):
                messages.error(request, "Answer all questions to receive a score.")
                return redirect(reverse("learn", args=[pk]) + "#test")
            correct = sum(int(a) == q.key for a, q in zip(answers, QUESTIONS))
            Quiz.objects.create(learner=person, percent=round(100 * correct / len(QUESTIONS)))
            request.session[result_key] = answers
            return redirect(reverse("learn", args=[pk]) + "#test")
        elif action in ("share", "revoke"):
            if action == "share":
                if person.course_exit == Learner.Exit.WITHDRAWN:
                    messages.error(request, "Cannot share progress after withdrawal.")
                else:
                    _, created = FamilyAccess.objects.update_or_create(learner=person, defaults={
                        "token": uuid.uuid4(), "expires": timezone.now() + timedelta(days=7)})
                    messages.success(request, "Parent access link created (valid for 7 days)." if created else "Parent access link replaced (valid for 7 days).")
            else:
                FamilyAccess.objects.filter(learner=person).delete()
                messages.success(request, "Parent access link revoked.")
            return redirect(reverse("learn", args=[pk]) + "#family")
        elif not admin and action == "review" and passed:
            review = ReviewForm(request.POST, instance=getattr(person, "review", None))
            if review.is_valid():
                with transaction.atomic():
                    review.instance.learner = person
                    review.save()
                    if review.instance.interested:
                        schedule_callback(person.pk, Callback.Reason.ENQUIRY, timezone.localdate(),
                                          f"refresher:{pk}", note="Requested refresher after passing")
                messages.success(request, "Thank you for reviewing FirstGear.")
                return redirect("learn", pk)
        else:
            raise Http404
    access = FamilyAccess.objects.filter(learner=person, expires__gt=timezone.now()).first()
    if not admin:
        answers = request.session.pop(result_key, [])
        feedback = [(q.sign, q.choices[int(a)], int(a) == q.key) for q, a in zip(QUESTIONS, answers)]
    from office.pricing import get_course
    selected_course = (request.GET.get("course") or "").strip() or None
    return render(request, "academy/learning.html", dict(
        refresher=get_course("refresh"),
        person=person, previews=PREVIEWS, questions=QUESTIONS, review=review, feedback=feedback,
        record=record, passed=passed, attendance_form=attendance, access=access,
        files=EnrolmentFile.objects.filter(learner=person).defer("content"),
        selected_course=selected_course,
        **progress(person, course_code=selected_course)))


@never_cache
@require_safe
def family(request, token):
    access = get_object_or_404(FamilyAccess, token=token, expires__gt=timezone.now())
    response = render(request, "academy/family.html", dict(
        expires=access.expires, **progress(access.learner)))
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex"
    return response


@never_cache
@require_role("learner", "admin", "instructor")
@require_safe
def portrait(request, pk):
    # This route can never serve a proof or a signature.
    role = role_of(request.user)
    learners = Learner.objects.filter(pk=pk)
    if role == "learner":
        learners = learners.filter(user=request.user)
    elif role == "instructor":
        learners = learners.filter(lessons__instructor__user=request.user,
                                   lessons__status__in=("booked", "needs_reschedule"))
    if not learners.exists():
        raise Http404
    from django.db.models import Q
    active_learners = learners.filter(
        Q(course_exit="") | Q(course_exit="completed", enrolments__is_primary=False, enrolments__course_exit="")
    )
    photo = EnrolmentFile.objects.filter(
        learner__in=active_learners, kind=EnrolmentFile.Kind.PHOTO,
        mime__in=("image/jpeg", "image/png"),
    ).first()
    if not photo:
        return redirect(static("brand/learner-placeholder.svg"))
    response = HttpResponse(bytes(photo.content), content_type=photo.mime)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@require_role("learner", "admin")
@require_POST
def documents(request, pk):
    person = profile(request, pk)
    if person.course_exit == Learner.Exit.WITHDRAWN:
        messages.error(request, "This learner has withdrawn. Documents are read-only.")
        return redirect(reverse("learn", args=[pk]) + "#documents")
    kind = request.POST.get("kind")
    if kind not in EnrolmentFile.Kind.values:
        raise Http404
    records = EnrolmentFile.objects.filter(learner=person, kind=kind)
    if request.POST.get("remove"):
        if kind == EnrolmentFile.Kind.SIGNATURE:
            messages.error(request, "Signed enrolment records cannot be deleted.")
        else:
            records.delete()
            if kind in (EnrolmentFile.Kind.ID, EnrolmentFile.Kind.ADDRESS, EnrolmentFile.Kind.PHOTO):
                from office.models import LicenceRecord
                field = {"id": "id_seen", "address": "address_proof_seen", "photo": "photo_seen"}[kind]
                LicenceRecord.objects.filter(learner=person).update(**{field: False})
            messages.success(request, "File removed.")
    elif kind == "photo":
        try:
            save_photo(person, prepare_photo(request.FILES.get("proof")))
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            from office.models import LicenceRecord
            LicenceRecord.objects.filter(learner=person).update(photo_seen=False)
            messages.success(request, "Passport photo updated. Office will re-verify it.")
    elif kind == "signature":
        if (role_of(request.user) != "learner" or not request.POST.get("consent")
                or request.POST.get("name", "").strip().casefold() != person.name.casefold()):
            messages.error(request, "Confirm your enrolment and type your registered name.")
        else:
            text = f"I confirm enrolment in {person.get_course_code_display()}. Signed by {person.name} on {timezone.localtime().isoformat()}"
            EnrolmentFile.objects.update_or_create(learner=person, kind=kind, defaults={
                "content": text.encode(), "mime": "text/plain"})
            messages.success(request, "Enrolment signed.")
    else:
        file = request.FILES.get("proof")
        data = file.read() if file else b""
        allowed = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png", b"%PDF-": "application/pdf"}
        mime = next((v for k, v in allowed.items() if data.startswith(k)), None)
        if not mime or len(data) > 2_000_000:
            messages.error(request, "Choose a JPEG, PNG or document PDF under 2 MB.")
        else:
            EnrolmentFile.objects.update_or_create(learner=person, kind=kind, defaults={
                "content": data, "mime": mime})
            from office.models import LicenceRecord
            field = "id_seen" if kind == "id" else "address_proof_seen"
            LicenceRecord.objects.filter(learner=person).update(**{field: False})
            messages.success(request, "Private demo document saved. Office will re-verify it.")
    return redirect(reverse("learn", args=[pk]) + "#documents")


@never_cache
@require_role("learner", "admin")
@require_safe
def download(request, pk, kind):
    item = get_object_or_404(EnrolmentFile, learner=profile(request, pk), kind=kind)
    ext = {"application/pdf": "pdf", "image/jpeg": "jpg", "text/plain": "txt", "image/png": "png"}[item.mime]
    response = HttpResponse(bytes(item.content), content_type="application/octet-stream")
    response["Content-Disposition"] = f'attachment; filename="{item.kind}.{ext}"'
    return response
