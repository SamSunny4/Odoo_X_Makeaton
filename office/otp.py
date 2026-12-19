"""Phone challenges. Provider handles stay in the server-side Django session."""
import json
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import PhoneChallenge


def unavailable(request, phone):
    if settings.OTP_MODE == "offline":
        if request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1"):
            return "Offline verification is available on this computer only."
        if not phone.startswith("000"):
            return "Use a fictional 10-digit number starting with 000 for offline verification."
    elif (settings.OTP_MODE != "firebase" or not request.is_secure()
          or not all(settings.FIREBASE_WEB.values()) or not settings.FIREBASE_SERVER_KEY):
        return "SMS verification is unavailable. Contact the school."
    elif phone[0] not in "6789":
        return "Enter an Indian mobile number."
    return None


def _firebase(action, body):
    query = urlencode({"key": settings.FIREBASE_SERVER_KEY})
    request = Request(
        f"https://identitytoolkit.googleapis.com/v1/accounts:{action}?{query}",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=10) as response:
            result = json.load(response)
            return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def _digest(value):
    return salted_hmac("office.phone", value, algorithm="sha256").hexdigest()


def send(request, flow, eligible, *, session_key="phone_flow"):
    offline = flow["mode"] == "offline"
    captcha = request.POST.get("recaptcha")
    if not offline and not captcha:
        return "Complete the security check first."
    now = timezone.now()
    phone = _digest(flow["phone"])
    ip = _digest(request.META.get("REMOTE_ADDR", ""))
    with transaction.atomic():
        PhoneChallenge.objects.filter(created__lt=now - timedelta(hours=1)).delete()
        recent = PhoneChallenge.objects.filter(phone_digest=phone)
        if recent.filter(created__gt=now - timedelta(seconds=60)).exists():
            return "Wait at least 60 seconds before requesting another code."
        if recent.count() >= 5 or PhoneChallenge.objects.filter(ip_digest=ip).count() >= 20:
            return "Too many requests. Try again in an hour."
        challenge = PhoneChallenge.objects.create(phone_digest=phone, ip_digest=ip)

    handle = None
    if offline:
        handle = f"{secrets.randbelow(1000000):06d}"
    elif eligible:
        handle = _firebase("sendVerificationCode", {
            "phoneNumber": "+91" + flow["phone"], "recaptchaToken": captcha,
        }).get("sessionInfo")
        if not handle:
            return "SMS delivery failed. Wait a minute and try again."
    PhoneChallenge.objects.filter(pk=flow.get("challenge")).update(used=True)
    flow.update(challenge=challenge.pk, handle=handle, eligible=eligible)
    request.session[session_key] = flow
    return None


def verify(flow, code):
    if not re.fullmatch("[0-9]{6}", code) or not flow.get("challenge"):
        return False
    active = PhoneChallenge.objects.filter(
        pk=flow["challenge"], phone_digest=_digest(flow["phone"]), used=False,
        created__gt=timezone.now() - timedelta(minutes=5),
    )
    if not active.filter(attempts__lt=5).update(attempts=F("attempts") + 1):
        return False
    if not flow["eligible"]:
        return False
    if flow["mode"] == "offline":
        valid = secrets.compare_digest(code, flow["handle"])
    else:
        result = _firebase("signInWithPhoneNumber", {
            "sessionInfo": flow["handle"], "code": code,
        })
        valid = (result.get("idToken") and result.get("localId")
                 and result.get("phoneNumber") == "+91" + flow["phone"])
    return bool(valid and active.update(used=True))
