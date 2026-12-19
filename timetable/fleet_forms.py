from decimal import Decimal

from django import forms
from django.utils import timezone

from core.models import Vehicle

from .fleet import parse_optional_rupees_to_paise
from .models import InstructorProfile, ServiceLog, VehicleProfile


class VehicleCreateForm(forms.Form):
    code = forms.CharField(
        max_length=12,
        label="Vehicle code",
        widget=forms.TextInput(attrs={"placeholder": "e.g. CAR13"}),
    )
    kind = forms.ChoiceField(choices=Vehicle.Kind.choices, label="Type")
    make_model = forms.CharField(
        max_length=80,
        required=False,
        label="Make & model",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Maruti Swift LXi"}),
    )
    transmission = forms.ChoiceField(
        choices=VehicleProfile.Transmission.choices,
        required=False,
        label="Transmission",
    )
    fuel_type = forms.ChoiceField(
        choices=VehicleProfile.FuelType.choices,
        initial=VehicleProfile.FuelType.PETROL,
        label="Fuel type",
    )
    model_year = forms.IntegerField(
        required=False,
        min_value=2000,
        max_value=2035,
        label="Model year",
    )
    odometer_km = forms.IntegerField(
        required=False,
        min_value=0,
        initial=0,
        label="Current odometer (km)",
    )


class VehicleProfileForm(forms.Form):
    make_model = forms.CharField(max_length=80, required=False, label="Make & model")
    transmission = forms.ChoiceField(
        choices=VehicleProfile.Transmission.choices, label="Transmission"
    )
    fuel_type = forms.ChoiceField(
        choices=VehicleProfile.FuelType.choices, label="Fuel type"
    )
    model_year = forms.IntegerField(
        required=False, min_value=2000, max_value=2035, label="Model year"
    )
    colour = forms.CharField(max_length=30, required=False, label="Colour")
    active = forms.BooleanField(required=False, label="Active in fleet & replacements")

    dual_control_fitted = forms.BooleanField(
        required=False, label="Dual-control pedals fitted (cars)"
    )
    l_plate_displayed = forms.BooleanField(
        required=False, label="Red 'L' plates front & rear"
    )
    branding_displayed = forms.BooleanField(
        required=False, label="School name, address & phone displayed"
    )
    rc_verified = forms.BooleanField(
        required=False, label="RC verified (checkbox only — no RC number)"
    )

    insurance_provider = forms.CharField(
        max_length=80,
        required=False,
        label="Insurance provider (label only — no policy number)",
    )
    insurance_valid_until = forms.DateField(
        required=False,
        label="Insurance valid until",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    puc_valid_until = forms.DateField(
        required=False,
        label="PUC valid until",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    fitness_valid_until = forms.DateField(
        required=False,
        label="RTO Fitness certificate valid until",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    road_tax_valid_until = forms.DateField(
        required=False,
        label="Road tax valid until",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    odometer_km = forms.IntegerField(min_value=0, label="Current odometer (km)")
    confirm_odometer_reset = forms.BooleanField(
        required=False, label="Confirm odometer correction if lower than recorded history"
    )
    last_service_km = forms.IntegerField(min_value=0, label="Last service odometer (km)")
    service_interval_km = forms.IntegerField(
        min_value=500, max_value=50000, label="Service interval (km)"
    )
    next_service_due = forms.DateField(
        required=False,
        label="Next service due date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    avg_kmpl = forms.DecimalField(
        required=False,
        min_value=Decimal("1.0"),
        max_value=Decimal("200.0"),
        max_digits=5,
        decimal_places=1,
        label="Average mileage (km/L or km/kg)",
    )
    daily_cost = forms.CharField(
        required=False,
        max_length=16,
        label="Est. daily operating cost (₹)",
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "e.g. 250.00"}),
    )
    notes = forms.CharField(max_length=200, required=False, label="Short operational note")

    def clean_daily_cost(self):
        return self.cleaned_data.get("daily_cost", "")

    def clean(self):
        cleaned = super().clean()
        if "daily_cost" in cleaned:
            from .services import ScheduleError

            try:
                cleaned["daily_cost_paise"] = parse_optional_rupees_to_paise(
                    cleaned["daily_cost"]
                )
            except ScheduleError as exc:
                self.add_error("daily_cost", str(exc))
        return cleaned


class ServiceLogForm(forms.Form):
    service_date = forms.DateField(
        initial=timezone.localdate,
        label="Service date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    odometer_km = forms.IntegerField(min_value=0, label="Odometer at service (km)")
    kind = forms.ChoiceField(choices=ServiceLog.Kind.choices, label="Work type")
    cost = forms.CharField(
        required=False,
        max_length=16,
        label="Cost (₹)",
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "e.g. 3200"}),
    )
    summary = forms.CharField(
        max_length=200,
        label="Summary",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Oil, filter & clutch adjustment"}),
    )
    next_service_due = forms.DateField(
        required=False,
        label="Next service due date (optional)",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def clean(self):
        cleaned = super().clean()
        if "cost" in cleaned:
            from .services import ScheduleError

            try:
                cleaned["cost_paise"] = parse_optional_rupees_to_paise(cleaned["cost"])
            except ScheduleError as exc:
                self.add_error("cost", str(exc))
        return cleaned


class InstructorCreateForm(forms.Form):
    code = forms.CharField(
        max_length=12,
        label="Instructor code",
        widget=forms.TextInput(attrs={"placeholder": "e.g. I11"}),
    )
    name = forms.CharField(
        max_length=100,
        label="Full name",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Rohan Deshmukh"}),
    )
    shift_start = forms.TimeField(
        label="Shift start",
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    shift_end = forms.TimeField(
        label="Shift end",
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    phone = forms.CharField(
        max_length=20,
        required=False,
        label="Phone number",
        widget=forms.TextInput(attrs={"placeholder": "10-digit mobile"}),
    )
    experience_years = forms.IntegerField(
        required=False, min_value=0, max_value=60, initial=5, label="Driving experience (yrs)"
    )
    teaches_car = forms.BooleanField(required=False, initial=True, label="Teaches car")
    teaches_scooter = forms.BooleanField(required=False, label="Teaches scooter")


class InstructorDetailForm(forms.Form):
    woman_instructor = forms.BooleanField(required=False, label="Available for woman instructor requests")
    hourly_rate = forms.DecimalField(required=False, min_value=0, max_value=100000, decimal_places=2, label="Hourly rate (INR)")
    name = forms.CharField(max_length=100, label="Full name")
    shift_start = forms.TimeField(
        label="Shift start (06:00–20:00)",
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    shift_end = forms.TimeField(
        label="Shift end (06:00–20:00)",
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    phone = forms.CharField(
        max_length=20,
        required=False,
        label="Phone number",
    )
    teaches_car = forms.BooleanField(required=False, label="Teaches car")
    teaches_scooter = forms.BooleanField(required=False, label="Teaches scooter")
    languages = forms.CharField(max_length=80, required=False, label="Languages")
    active = forms.BooleanField(required=False, label="Active instructor")

    experience_years = forms.IntegerField(
        min_value=0, max_value=60, label="Driving experience (years)"
    )
    qualification_10th_seen = forms.BooleanField(
        required=False, label="10th pass certificate seen (checkbox only)"
    )
    mechanic_cert_seen = forms.BooleanField(
        required=False, label="Motor mechanic certificate seen (checkbox only)"
    )
    instructor_licence_seen = forms.BooleanField(
        required=False, label="Instructor licence seen (checkbox only — no DL/badge number)"
    )
    instructor_licence_valid_until = forms.DateField(
        required=False,
        label="Instructor licence valid until",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    traffic_rules_assessed = forms.BooleanField(
        required=False, label="Traffic rules & road signs assessed"
    )
    notes = forms.CharField(max_length=200, required=False, label="Short operational note")
