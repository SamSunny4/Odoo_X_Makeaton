"""Small server-side guards for free text in timetable notes and reasons."""
import re

ID_PATTERNS = [
    re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"),  # Aadhaar-like 12 digits
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE),  # PAN-like
    re.compile(r"\b[A-Z]{2}[ -]?\d{2}[ -]?\d{4}[ -]?\d{7}\b", re.IGNORECASE),
    re.compile(r"\b[A-Z]{2}[ -]?\d{2}[ -]?[A-Z]{1,3}[ -]?\d{4}\b", re.IGNORECASE),
    re.compile(r"\b\d{8,}\b"),  # long digit runs
    re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{10,}\b", re.IGNORECASE),
]


class FreeTextError(ValueError):
    pass


def clean_free_text(value, *, field_name, max_length, required=True):
    text = (value or "").strip()
    if not text:
        if required:
            raise FreeTextError(f"Enter a short {field_name}.")
        return ""
    if len(text) > max_length:
        raise FreeTextError(f"Keep the {field_name} under {max_length} characters.")
    if any(pattern.search(text) for pattern in ID_PATTERNS):
        raise FreeTextError(
            f"Remove ID-like numbers or codes from the {field_name}."
        )
    return text
