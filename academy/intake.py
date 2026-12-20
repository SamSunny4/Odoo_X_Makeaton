import hashlib
import json
import re

from django import forms
from django.contrib import messages
from core import access
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from core.courses import COURSES
from core.forms import student_phone
from core.models import Learner
from core.roles import require_role
from office.models import Callback
from office.services import schedule_callback
from office.validators import reject_id_like_text


class CallForm(forms.Form):
    payload = forms.CharField(label="Voice receptionist export", max_length=50000,
                              widget=forms.Textarea(attrs={"rows": 7}))

    def clean_payload(self):
        try:
            rows = json.loads(self.cleaned_data["payload"])
        except (ValueError, RecursionError):
            raise forms.ValidationError("Paste the exported JSON object or list.")
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
            raise forms.ValidationError("Import between one and 50 calls.")
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get("name"), str)
                    or not 2 <= len(row["name"].strip()) <= 100
                    or not isinstance(row.get("phone"), str)
                    or not re.fullmatch(r"000[0-9]{7}", row["phone"])
                    or row.get("course_code") not in tuple(COURSES)
                    or row.get("preferred_time", "") not in ("", "Morning", "Afternoon", "Evening")):
                raise forms.ValidationError("Each call needs a name, 000 demo phone, valid course and optional shift.")
            reject_id_like_text(row["name"])
        return rows


@require_role("admin")
@require_http_methods(["GET", "POST"])
def calls(request):
    form = CallForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        imported = 0
        with transaction.atomic():
            for row in form.cleaned_data["payload"]:
                key = "voice:" + hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:48]
                if Callback.objects.filter(request_key=key).exists():
                    continue
                name = row["name"].strip()
                norm_phone = student_phone(row["phone"]) or row["phone"]
                lead = next(
                    (
                        item for item in Learner.objects.filter(name__iexact=name)
                        if (student_phone(item.phone) or item.phone.strip()) == norm_phone
                    ),
                    None,
                )
                if not lead:
                    lead = Learner.objects.create(name=name, phone=norm_phone, source="call",
                        course_code=row["course_code"], has_ll=row.get("has_ll") is True,
                        preferred_time=row.get("preferred_time", ""))
                trial = row.get("wants_trial") is True
                if trial and lead.stage == "enquiry" and not lead.course_exit:
                    lead.stage = "trial"
                    lead.save(update_fields=["stage"])
                reason = "renewal" if row.get("callback_reason") == "renewal" else "enquiry"
                note = COURSES[row["course_code"]]["label"] + (" trial requested" if trial else " voice enquiry")
                schedule_callback(lead.pk, reason, timezone.localdate(), key, note=note, actor=request.user)
                imported += 1
        messages.success(request, f"Added {imported} follow-ups to today's queue.")
        return redirect("office:callbacks")
    return render(request, "academy/calls.html", {"form": form})


@require_role("admin")
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def account(request, pk):
    person = get_object_or_404(Learner.objects.select_for_update(), pk=pk)
    access.invite(request, person)
    return redirect("office:detail", pk)
