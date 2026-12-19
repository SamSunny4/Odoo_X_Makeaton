import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

ID_PATTERNS = (
    # Aadhaar-like 12 ASCII digits (continuous or grouped 4-4-4)
    re.compile(r"\b[0-9]{4}[\s-]?[0-9]{4}[\s-]?[0-9]{4}\b", re.ASCII),
    # PAN-like identifier
    re.compile(r"\b[A-Za-z]{5}[0-9]{4}[A-Za-z]\b", re.ASCII),
    # Indian driving-licence-like code
    re.compile(r"\b[A-Za-z]{2}[\s-]?[0-9]{2}[\s-]?(?:19|20)[0-9]{2}[0-9]{7}\b", re.ASCII),
    re.compile(r"\b[A-Za-z]{2}[0-9]{13}\b", re.ASCII),
    # Card-like 13-19 ASCII digits (with optional single spaces or hyphens)
    re.compile(r"(?<![0-9])(?:[0-9][\s-]?){12,18}[0-9](?![0-9])", re.ASCII),
)

AMOUNT_PATTERN = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$", re.ASCII)
REQUEST_KEY_PATTERN = re.compile(r"^[A-Za-z0-9:_-]{8,64}$", re.ASCII)
PHONE_PATTERN = re.compile(r"^[0-9+\-\s()]{7,20}$", re.ASCII)
MAX_AMOUNT_PAISE = 100_000_000  # ₹10,00,000 safety ceiling for demo entries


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
    if paise > MAX_AMOUNT_PAISE:
        raise ValidationError("Amount exceeds the demo limit.")
    return paise


def validate_request_key(value):
    key = (value or "").strip()
    if not REQUEST_KEY_PATTERN.match(key):
        raise ValidationError("Invalid form submission key. Please reload and try again.")
    return key
