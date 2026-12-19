from django import forms
from django.utils import timezone

from core.models import Instructor, Learner, Vehicle


class BookingForm(forms.Form):
    learner = forms.ModelChoiceField(
        queryset=Learner.objects.filter(
            stage=Learner.Stage.ENROLLED, course_exit=""
        ).order_by("name")
    )
    instructor = forms.ModelChoiceField(queryset=Instructor.objects.order_by("code"))
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.order_by("code"))
    date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    start_time = forms.TimeField(
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
    )


class MoveForm(forms.Form):
    instructor = forms.ModelChoiceField(queryset=Instructor.objects.order_by("code"))
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.order_by("code"))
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
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.order_by("code"))
    instructor = forms.ModelChoiceField(queryset=Instructor.objects.order_by("code"))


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
