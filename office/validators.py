import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

ID_PATTERNS = (
    # Aadhaar-like 12 digits (continuous or grouped 4-4-4)
    re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
    # PAN-like identifier
    re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b"),
    # Indian driving-licence-like code
    re.compile(r"\b[A-Za-z]{2}[\s-]?\d{2}[\s-]?(?:19|20)\d{2}\d{7}\b"),
    re.compile(r"\b[A-Za-z]{2}\d{13}\b"),
    # Card-like 13-19 digits (with optional single spaces or hyphens)
    re.compile(r"(?<!\d)(?:\d[\s-]?){12,18}\d(?!\d)"),
)

AMOUNT_PATTERN = re.compile(r"^\d+(?:\.\d{1,2})?$")
REQUEST_KEY_PATTERN = re.compile(r"^[A-Za-z0-9:_-]{8,64}$")

PHONE_PATTERN = re.compile(r"^[0-9+\-\s()]{7,20}$")


def reject_id_like_text(value):
    if not value:
        return value
    text = str(value).strip()
    for pattern in ID_PATTERNS:
        if pattern.search(text):
            raise ValidationError("Do not enter government ID numbers or payment numbers.")
    return text


def validate_synthetic_phone(value):
    text = reject_id_like_text((value or "").strip())
    if not PHONE_PATTERN.match(text):
        raise ValidationError("Enter a fictional phone token with 7 to 20 digits or phone symbols.")
    return text


def parse_rupees_to_paise(raw_value):
    text = (raw_value or "").strip()
    if not AMOUNT_PATTERN.match(text):
        raise ValidationError("Enter a positive amount in rupees with at most 2 decimal places.")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValidationError("Enter a valid amount in rupees.") from exc
    paise = int((amount * 100).to_integral_exact())
    if paise <= 0:
        raise ValidationError("Amount must be greater than zero.")
    return paise


def validate_request_key(value):
    key = (value or "").strip()
    if not REQUEST_KEY_PATTERN.match(key):
        raise ValidationError("Invalid form submission key. Please reload and try again.")
    return key
