import re

from django.contrib.auth.forms import AuthenticationForm


def student_phone(value):
    compact = re.sub(r"[\s()\-]", "", value)
    match = re.fullmatch(r"(?:\+?91|0)?([0-9]{10})", compact)
    return match.group(1) if match else None


class SchoolLoginForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Check your phone number or username and password.",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Phone number or username"

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        profile = getattr(getattr(user, "instructor", None), "profile", None)
        if profile and not profile.active:
            raise self.get_invalid_login_error()

    def clean_username(self):
        value = self.cleaned_data["username"]
        return student_phone(value) or value
