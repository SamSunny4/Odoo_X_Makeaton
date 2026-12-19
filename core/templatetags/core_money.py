from django import template

register = template.Library()


@register.filter
def rupees(paise):
    if paise is None or paise == "":
        return "—"
    whole, fraction = divmod(abs(paise), 100)
    sign = "-" if paise < 0 else ""
    suffix = f".{fraction:02d}" if fraction else ""
    return f"{sign}₹{whole:,}{suffix}"
