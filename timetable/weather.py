"""Pune hourly forecast and lesson-specific weather decisions."""
import json
import math
from datetime import datetime, timedelta
from http.client import HTTPException
from urllib.request import urlopen

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .models import Lesson, WeatherOverride

FORECAST_URL = (
    "https://api.open-meteo.com/v1/forecast?latitude=18.52&longitude=73.86"
    "&hourly=weather_code,visibility,wind_gusts_10m&timezone=Asia%2FKolkata&forecast_days=7"
)
CACHE_KEY = "pune-hourly-v1"


def fetch_hours():
    with urlopen(FORECAST_URL, timeout=2) as response:
        data = json.load(response)
    if data["timezone"] != "Asia/Kolkata":
        raise ValueError("Unexpected forecast timezone")
    hourly = data["hourly"]
    return {
        datetime.fromisoformat(hour): (code, visibility, gust)
        for hour, code, visibility, gust in zip(
            hourly["time"], hourly["weather_code"], hourly["visibility"],
            hourly["wind_gusts_10m"], strict=True,
        )
    }


def forecast():
    if not settings.WEATHER_ENABLED:
        return {}
    hours = cache.get(CACHE_KEY)
    if hours is None:
        try:
            hours = fetch_hours()
        except (OSError, HTTPException, ValueError, TypeError, KeyError):
            hours = {}
        cache.set(CACHE_KEY, hours, timeout=600 if hours else 60)
    return hours


def conditions(lesson, hours):
    """Cover every local hour intersecting the half-open lesson interval."""
    hour = timezone.localtime(lesson.start).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    end = timezone.localtime(lesson.end).replace(tzinfo=None)
    codes, distances, gusts = set(), [], []
    missing = False
    while hour < end:
        code, distance, gust = hours.get(hour, (None, None, None))
        if isinstance(code, int) and 0 <= code <= 99:
            codes.add(code)
        else:
            missing = True
        for value, readings in ((distance, distances), (gust, gusts)):
            if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
                readings.append(value)
            else:
                missing = True
        hour += timedelta(hours=1)
    risks = []
    if codes & {95, 96, 99}:
        risks.append("Thunderstorm with hail" if codes & {96, 99} else "Thunderstorm")
    if codes & {65, 67, 82}:
        risks.append("Storm risk (heavy rain)")
    if gusts and max(gusts) >= settings.WEATHER_GUST_KMH:
        risks.append(f"Storm risk (gusts {max(gusts):g} km/h)")
    if distances and min(distances) < settings.WEATHER_VISIBILITY_M:
        risks.append(f"Low visibility ({min(distances):g} m)")
    elif codes & {45, 48}:
        risks.append("Low visibility (fog)")
    return " · ".join(risks), missing


def apply_forecast(lessons, now, *, hours=None):
    """Annotate already role-scoped bookings, keeping the credit ledger untouched."""
    upcoming = [item for item in lessons if item.status == Lesson.Status.BOOKED and item.end > now]
    if not upcoming:
        return None
    if hours is None:
        hours = forecast()
    alerts = []
    incomplete = False
    for item in upcoming:
        item.weather_alert, missing = conditions(item, hours)
        incomplete |= missing
        item.weather_hold = bool(item.weather_alert)
        if item.weather_hold:
            alerts.append(item)
    if alerts:
        decisions = WeatherOverride.objects.filter(lesson_id__in=[item.pk for item in alerts])
        allowed = {(d.lesson_id, d.lesson_version, d.conditions): d for d in decisions}
        for item in alerts:
            item.weather_override = allowed.get((item.pk, item.updated_at, item.weather_alert))
            item.weather_hold = item.weather_override is None
    return {
        "unavailable": not hours,
        "incomplete": incomplete,
        "holds": [item for item in alerts if item.weather_hold],
        "alerts": alerts,
    }
