from django import forms
from django.utils import timezone

from core.models import Instructor, Learner, Vehicle


class BookingForm(forms.Form):
    learner = forms.ModelChoiceField(
        queryset=Learner.objects.filter(stage=Learner.Stage.ENROLLED).order_by("name")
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
