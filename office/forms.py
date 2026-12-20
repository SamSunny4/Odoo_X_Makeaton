from datetime import timedelta

from django import forms

from .services import add_six_calendar_months
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.templatetags.core_money import rupees
from .pricing import extra_lesson_paise, get_courses, refresher_lesson_paise
from core.forms import student_phone
from core.models import Instructor, Learner

from .models import Callback, Charge, LicenceRecord, Payment, SchoolRegistration
from .validators import (
    parse_rupees_to_paise,
    reject_id_like_text,
    validate_request_key,
    validate_synthetic_phone,
)

def course_choices():
    return [(code, course["label"]) for code, course in get_courses().items()]


def public_course_choices():
    return [("", "Choose a course"), *course_choices()]


class PublicEnquiryForm(forms.Form):
    name = forms.CharField(
        max_length=100,
        label="Learner name",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Aarav Kulkarni"}),
    )
    phone = forms.CharField(
        max_length=20,
        label="Phone number",
        widget=forms.TextInput(attrs={"placeholder": "e.g. 0000000101"}),
    )
    course_code = forms.ChoiceField(
        choices=public_course_choices, label="Course"
    )
    preferred_time = forms.ChoiceField(
        choices=[
            ("", "Choose preferred time"),
            ("Morning", "Morning"),
            ("Afternoon", "Afternoon"),
            ("Evening", "Evening"),
        ],
        required=False,
        label="Preferred lesson time",
    )

    def clean_name(self):
        return reject_id_like_text(self.cleaned_data.get("name", "").strip())

    def clean_phone(self):
        raw = self.cleaned_data.get("phone", "").strip()
        if not raw:
            return ""
        validated = validate_synthetic_phone(raw)
        return student_phone(validated) or validated

    def clean_preferred_time(self):
        return reject_id_like_text(self.cleaned_data.get("preferred_time", "").strip())


class OfflineLeadForm(forms.Form):
    name = forms.CharField(max_length=100, label="Learner name")
    phone = forms.CharField(max_length=20, label="Phone number")
    source = forms.ChoiceField(choices=Learner.Source.choices, label="Enquiry source")
    course_code = forms.ChoiceField(choices=course_choices, label="Course")
    has_ll = forms.BooleanField(required=False, label="Has learner's licence")
    preferred_time = forms.CharField(
        max_length=80, required=False, label="Preferred time"
    )
    pickup = forms.CharField(
        max_length=200, required=False, label="Pickup point"
    )
    instructor_preference = forms.CharField(
        max_length=100, required=False, label="Instructor preference"
    )

    def clean_name(self):
        return reject_id_like_text(self.cleaned_data.get("name", "").strip())

    def clean_phone(self):
        raw = self.cleaned_data.get("phone", "").strip()
        if not raw:
            return ""
        validated = validate_synthetic_phone(raw)
        return student_phone(validated) or validated

    def clean_preferred_time(self):
        return reject_id_like_text(self.cleaned_data.get("preferred_time", "").strip())

    def clean_pickup(self):
        return reject_id_like_text(self.cleaned_data.get("pickup", "").strip())

    def clean_instructor_preference(self):
        return reject_id_like_text(
            self.cleaned_data.get("instructor_preference", "").strip()
        )


class RegistrationForm(PublicEnquiryForm):
    photo = forms.FileField(
        label="Passport-size photo",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png", "aria-describedby": "photo-help"}),
        error_messages={"required": "Choose a passport-size photo."},
    )

    def clean_photo(self):
        from academy.portraits import prepare_photo
        return prepare_photo(self.cleaned_data["photo"])

    GENDER_CHOICES = [
        ("", "Choose gender"),
        ("female", "Female"),
        ("male", "Male"),
        ("prefer_not_to_say", "Prefer not to say"),
    ]
    request_key = forms.UUIDField(widget=forms.HiddenInput)
    state = forms.ChoiceField(choices=[("", "Choose your state"), *SchoolRegistration.STATES],
                              label="State or union territory")
    has_ll = forms.ChoiceField(label="Do you have a learner’s licence?",
        choices=[("yes", "Yes, I have one"), ("no", "No, I need one")], widget=forms.RadioSelect)
    gender = forms.ChoiceField(choices=GENDER_CHOICES, label="Gender")
    pickup = forms.CharField(label="Pickup area", max_length=200, required=False,
                             validators=[reject_id_like_text])
    instructor_preference = forms.BooleanField(
        label="Prefer woman instructor", required=False
    )

    def clean_phone(self):
        value = student_phone(self.cleaned_data["phone"])
        if not value:
            raise ValidationError("Enter a 10-digit phone number, optionally starting with +91.")
        return value

    def clean(self):
        cleaned = super().clean()
        gender = cleaned.get("gender")
        wants_woman = bool(cleaned.get("instructor_preference"))
        if gender in ("female", "prefer_not_to_say") and wants_woman:
            cleaned["instructor_preference"] = "Woman instructor"
        else:
            cleaned["instructor_preference"] = ""
        return cleaned


class SearchForm(forms.Form):
    q = forms.CharField(
        max_length=100,
        required=False,
        label="Search by name or phone",
        widget=forms.TextInput(attrs={"placeholder": "Name or phone number"}),
    )

    def clean_q(self):
        return reject_id_like_text(self.cleaned_data.get("q", "").strip())


class IntakeUpdateForm(forms.Form):
    name = forms.CharField(max_length=100, required=False, label="Learner name")
    phone = forms.CharField(max_length=20, required=False, label="Phone number")
    source = forms.ChoiceField(
        choices=[("", "Keep current"), *Learner.Source.choices],
        required=False,
        label="Enquiry source",
    )
    pickup_minutes = forms.IntegerField(required=False, min_value=0, max_value=60,
                                        label="Pickup time before each lesson (minutes)")
    course_code = forms.ChoiceField(
        choices=course_choices, required=False, label="Course"
    )
    has_ll = forms.BooleanField(required=False, label="Has learner's licence")
    preferred_time = forms.CharField(
        max_length=80, required=False, label="Preferred time"
    )
    pickup = forms.CharField(
        max_length=200, required=False, label="Pickup point"
    )
    instructor_preference = forms.CharField(
        max_length=100, required=False, label="Instructor preference"
    )
    preferred_instructor = forms.ModelChoiceField(
        queryset=Instructor.objects.order_by("name", "code"),
        required=False,
        empty_label="Any available instructor",
        label="Preferred instructor",
    )

    def __init__(self, *args, enrolled=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.enrolled = enrolled
        if enrolled:
            self.fields["course_code"].disabled = True

    def clean_name(self):
        return reject_id_like_text(self.cleaned_data.get("name", "").strip())

    def clean_phone(self):
        raw = self.cleaned_data.get("phone", "").strip()
        if not raw:
            return ""
        validated = validate_synthetic_phone(raw)
        return student_phone(validated) or validated

    def clean_preferred_time(self):
        return reject_id_like_text(self.cleaned_data.get("preferred_time", "").strip())

    def clean_pickup(self):
        return reject_id_like_text(self.cleaned_data.get("pickup", "").strip())

    def clean_instructor_preference(self):
        return reject_id_like_text(
            self.cleaned_data.get("instructor_preference", "").strip()
        )


class StageActionForm(forms.Form):
    action = forms.ChoiceField(
        choices=[("mark_trial", "Mark trial requested"), ("enrol", "Enrol learner")]
    )
    request_key = forms.CharField(max_length=64, required=False, widget=forms.HiddenInput)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("action") == "enrol":
            cleaned["request_key"] = validate_request_key(cleaned.get("request_key"))
        return cleaned


class LicenceRecordForm(forms.ModelForm):
    class Meta:
        model = LicenceRecord
        fields = [
            "id_seen",
            "address_proof_seen",
            "photo_seen",
            "ll_issue_date",
            "test_date",
            "test_result",
        ]
        labels = {
            "id_seen": "ID seen (checkbox only)",
            "address_proof_seen": "Address proof seen (checkbox only)",
            "photo_seen": "Photo seen (checkbox only)",
            "ll_issue_date": "Learner's licence issue date",
            "test_date": "Driving test date",
            "test_result": "Test result",
        }
        widgets = {
            "ll_issue_date": forms.DateInput(attrs={"type": "date"}),
            "test_date": forms.DateInput(attrs={"type": "date"}),
        }

    def clean(self):
        cleaned = super().clean()
        issue = cleaned.get("ll_issue_date")
        test = cleaned.get("test_date")
        result = cleaned.get("test_result")
        if result and result != LicenceRecord.TestResult.PENDING:
            if not issue:
                self.add_error("ll_issue_date", "Enter the issue date before recording a result.")
            if not test:
                self.add_error("test_date", "Enter the test date before recording a result.")
            elif test > timezone.localdate():
                self.add_error("test_date", "A future test must remain pending.")
            elif issue and not (issue + timedelta(days=30) <= test <= add_six_calendar_months(issue)):
                self.add_error("test_date", "Result must fall within the eligible test window.")
        elif issue is not None and test is not None and test < issue:
            self.add_error(
                "test_date",
                "Test date cannot be earlier than the learner's licence issue date.",
            )
        return cleaned


class PaymentForm(forms.Form):
    amount = forms.CharField(
        max_length=20,
        label="Amount (₹)",
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "e.g. 3750"}),
    )
    mode = forms.ChoiceField(choices=Payment.Mode.choices, label="Mode")
    paid_on = forms.DateField(
        label="Payment date",
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    request_key = forms.CharField(max_length=64, widget=forms.HiddenInput)

    def clean_amount(self):
        return parse_rupees_to_paise(self.cleaned_data["amount"])

    def clean_request_key(self):
        return validate_request_key(self.cleaned_data["request_key"])


class LearnerPayForm(forms.Form):
    ONLINE_MODES = [
        (Payment.Mode.UPI, "UPI (Razorpay — coming later)"),
        (Payment.Mode.CARD, "Card (Razorpay — coming later)"),
    ]
    amount = forms.CharField(
        max_length=20,
        label="Amount to pay (₹)",
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "e.g. 3750"}),
    )
    mode = forms.ChoiceField(choices=ONLINE_MODES, label="Payment method", initial=Payment.Mode.UPI)
    request_key = forms.CharField(max_length=64, widget=forms.HiddenInput)

    def clean_amount(self):
        return parse_rupees_to_paise(self.cleaned_data["amount"])

    def clean_request_key(self):
        return validate_request_key(self.cleaned_data["request_key"])


class ExtraChargeForm(forms.Form):
    kind = forms.ChoiceField(label="Add-on lesson")
    course_code = forms.ChoiceField(required=False, label="For course")
    charged_on = forms.DateField(
        label="Charge date",
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    request_key = forms.CharField(max_length=64, widget=forms.HiddenInput)

    def __init__(self, *args, course_code=None, course_codes=None, **kwargs):
        super().__init__(*args, **kwargs)
        courses = get_courses()
        codes = list(course_codes) if course_codes else ([course_code] if course_code else list(courses))
        choices = []
        if any(code != "refresh" for code in codes):
            if len(codes) == 1 and codes[0] != "refresh":
                choices.append((Charge.Kind.EXTRA, f"Extra lesson ({rupees(extra_lesson_paise(codes[0]))})"))
            else:
                choices.append((Charge.Kind.EXTRA, f"Extra lesson ({rupees(extra_lesson_paise(course_code))})"))
        if "refresh" in codes or course_code in {None, "refresh"}:
            choices.append((Charge.Kind.REFRESHER, f"Additional refresher lesson ({rupees(refresher_lesson_paise())})"))
        self.fields["kind"].choices = choices
        if len(codes) > 1:
            self.fields["course_code"].choices = [
                (
                    code,
                    f"{courses[code]['label']} ({rupees(extra_lesson_paise(code))}/extra)"
                    if code != "refresh"
                    else f"{courses[code]['label']} ({rupees(refresher_lesson_paise())}/lesson)",
                )
                for code in codes
                if code in courses
            ]
            self.fields["course_code"].initial = course_code or codes[0]
        else:
            self.fields["course_code"].choices = [(code, courses[code]["label"]) for code in codes if code in courses]
            self.fields["course_code"].initial = codes[0] if codes else (course_code or "")
            self.fields["course_code"].widget = forms.HiddenInput()

    def clean_request_key(self):
        return validate_request_key(self.cleaned_data["request_key"])

    def clean_kind(self):
        value = self.cleaned_data["kind"]
        if value not in {Charge.Kind.EXTRA, Charge.Kind.REFRESHER}:
            raise ValidationError("Select a valid add-on lesson.")
        return value

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("kind")
        course_code = cleaned.get("course_code") or ""
        if kind and course_code:
            if course_code == "refresh" and kind != Charge.Kind.REFRESHER:
                self.add_error("kind", "Choose Additional refresher lesson for the Refresher course.")
            elif course_code != "refresh" and kind != Charge.Kind.EXTRA:
                self.add_error("kind", "Choose Extra lesson for Two-Wheeler or Car courses.")
        return cleaned


class CallbackCreateForm(forms.Form):
    learner = forms.ModelChoiceField(
        queryset=Learner.objects.order_by("name", "pk"),
        label="Learner",
    )
    reason = forms.ChoiceField(choices=Callback.Reason.choices, label="Reason")
    due_date = forms.DateField(
        label="Follow-up due date",
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    note = forms.CharField(
        max_length=200,
        required=False,
        label="Short operational note",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Confirm morning slot"}),
    )
    request_key = forms.CharField(max_length=64, widget=forms.HiddenInput)

    def clean_note(self):
        return reject_id_like_text(self.cleaned_data.get("note", "").strip())

    def clean_request_key(self):
        return validate_request_key(self.cleaned_data["request_key"])


class CallbackUpdateForm(forms.Form):
    outcome = forms.ChoiceField(choices=Callback.Outcome.choices, label="Outcome")
    due_date = forms.DateField(
        required=False,
        label="Due date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    note = forms.CharField(
        max_length=200,
        required=False,
        label="Note",
    )

    def clean_note(self):
        raw = self.cleaned_data.get("note")
        if raw is None:
            return None
        return reject_id_like_text(raw.strip())
