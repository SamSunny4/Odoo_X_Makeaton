from django import forms
from django.db.models import Q
from django.utils import timezone

from core.models import Instructor, Learner, Vehicle

from .models import Lesson


class _LearnerChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        if obj.stage == Learner.Stage.TRIAL:
            return f"{obj.name} (Trial)"
        return obj.name


class _InstructorChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        tags = []
        profile = getattr(obj, "profile", None)
        user = getattr(obj, "user", None)
        if not profile or not profile.active:
            tags.append("inactive")
        elif not (user and user.is_active and user.has_usable_password()):
            tags.append("no login")
        suffix = f" ({', '.join(tags)})" if tags else ""
        return f"{obj.code} · {obj.name}{suffix}"


class _VehicleSelect(forms.Select):
    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        if hasattr(value, "instance"):
            option["attrs"]["data-kind"] = value.instance.kind
        return option


class _VehicleChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        profile = getattr(obj, "profile", None)
        suffix = " (inactive)" if (profile and not profile.active) else ""
        return f"{obj.code} · {obj.get_kind_display()}{suffix}"


class BookingForm(forms.Form):
    def __init__(self, *args, **kwargs):
        from office.pricing import get_courses

        super().__init__(*args, **kwargs)
        self.fields["course_code"].choices = [
            ("", "Auto-match vehicle"),
            *((code, course["label"]) for code, course in get_courses().items()),
        ]

    learner = _LearnerChoiceField(
        queryset=Learner.objects.filter(
            Q(stage=Learner.Stage.ENROLLED) | Q(stage=Learner.Stage.TRIAL),
            Q(course_exit="") | Q(course_exit=Learner.Exit.COMPLETED, enrolments__is_primary=False, enrolments__course_exit=""),
        ).distinct().order_by("name")
    )
    purpose = forms.ChoiceField(
        choices=Lesson.Purpose.choices,
        initial=Lesson.Purpose.PRACTICE,
        required=False,
        label="Lesson type",
    )
    course_code = forms.ChoiceField(
        required=False,
        label="Course (multi-course)",
    )
    instructor = _InstructorChoiceField(
        queryset=Instructor.objects.select_related("profile", "user").order_by("code")
    )
    vehicle = _VehicleChoiceField(
        widget=_VehicleSelect,
        queryset=Vehicle.objects.select_related("profile").order_by("code")
    )
    date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    start_time = forms.TimeField(
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
    )


class MoveForm(forms.Form):
    instructor = _InstructorChoiceField(
        queryset=Instructor.objects.select_related("profile", "user").order_by("code")
    )
    vehicle = _VehicleChoiceField(
        queryset=Vehicle.objects.select_related("profile").order_by("code")
    )
    date = forms.DateField()
    start_time = forms.TimeField()


class LeaveForm(forms.Form):
    instructor = forms.ModelChoiceField(queryset=Instructor.objects.order_by("code"))
    date = forms.DateField(
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    reason = forms.CharField(max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].widget.attrs["min"] = timezone.localdate().isoformat()


class OutageForm(forms.Form):
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.order_by("code"))
    ends_at = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
        ),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"],
    )
    reason = forms.CharField(max_length=200, required=False)


class ResolveForm(forms.Form):
    date = forms.DateField(required=False)
    start_time = forms.TimeField(required=False)
    vehicle = _VehicleChoiceField(
        queryset=Vehicle.objects.select_related("profile").order_by("code")
    )
    instructor = _InstructorChoiceField(
        queryset=Instructor.objects.select_related("profile", "user").order_by("code")
    )


class ReleaseForm(forms.Form):
    reason = forms.CharField(max_length=200, required=False)


class CompleteForm(forms.Form):
    skill = forms.CharField(max_length=100)
    rating = forms.TypedChoiceField(
        choices=[(value, str(value)) for value in range(1, 6)], coerce=int
    )
    note = forms.CharField(
        max_length=400, widget=forms.Textarea(attrs={"rows": 2, "maxlength": 400})
    )


class TestChecklistForm(forms.Form):
    # Vehicle & safety checks
    chk_mirrors_seat = forms.BooleanField(
        required=False, label="Mirrors & seat adjusted"
    )
    chk_l_plate_docs = forms.BooleanField(
        required=False, label="L-plate & documents on board"
    )
    chk_brakes_handbrake = forms.BooleanField(
        required=False, label="Brakes & handbrake working"
    )
    chk_lights_indicators = forms.BooleanField(
        required=False, label="Lights, horn & indicators OK"
    )
    chk_tyres_fuel = forms.BooleanField(
        required=False, label="Tyres & fuel level OK"
    )
    chk_dual_controls = forms.BooleanField(
        required=False, label="Dual controls / controls responsive"
    )

    # Driving test maneuver checks
    chk_start_moveoff = forms.BooleanField(
        required=False, label="Smooth start & move-off"
    )
    chk_lane_signals = forms.BooleanField(
        required=False, label="Signals, mirrors & lane discipline"
    )
    chk_parking_reverse = forms.BooleanField(
        required=False, label="Parking / reversing maneuver"
    )
    chk_emergency_stop = forms.BooleanField(
        required=False, label="Controlled braking / stop"
    )

    notes = forms.CharField(
        required=False,
        max_length=400,
        label="Test notes",
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "maxlength": 400,
                "placeholder": "Observations during the test (no ID or phone numbers).",
            }
        ),
    )

    # Post-test vehicle update
    odometer_after_km = forms.IntegerField(
        required=False,
        min_value=0,
        max_value=9999999,
        label="Odometer after test (km)",
    )
    has_issue = forms.BooleanField(
        required=False,
        label="Report a vehicle issue after this trip",
    )
    issue_note = forms.CharField(
        required=False,
        max_length=200,
        label="Issue details",
        widget=forms.Textarea(
            attrs={
                "rows": 2,
                "maxlength": 200,
                "placeholder": "e.g. Clutch feels soft, left indicator bulb out.",
            }
        ),
    )
    mark_outage = forms.BooleanField(
        required=False,
        label="Take vehicle out of service now (flags future bookings)",
    )
