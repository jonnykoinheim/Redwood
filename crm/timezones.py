"""Time zones you can book an appointment in. Times are stored once and shown in the app's own zone."""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

TZ_CHOICES = [
    ("America/Phoenix", "Arizona"),
    ("America/Los_Angeles", "Pacific"),
    ("America/Denver", "Mountain"),
    ("America/Chicago", "Central"),
    ("America/New_York", "Eastern"),
    ("America/Anchorage", "Alaska"),
    ("Pacific/Honolulu", "Hawaii"),
]
TZ_LABELS = dict(TZ_CHOICES)


def default_tz():
    return settings.TIME_ZONE if settings.TIME_ZONE in TZ_LABELS else TZ_CHOICES[0][0]


def zone(name):
    """The ZoneInfo for a name from the list, or the app's default."""
    return ZoneInfo(name if name in TZ_LABELS else default_tz())


def in_zone(naive, name):
    """Treat a date-time with no zone as wall-clock time in `name`."""
    return timezone.make_aware(naive, zone(name))


def reinterpret(aware, name):
    """Keep the wall-clock time someone typed but in zone `name` (Django parsed it in the app's zone)."""
    if aware is None or not name or name not in TZ_LABELS or name == settings.TIME_ZONE:
        return aware
    naive = timezone.localtime(aware).replace(tzinfo=None)
    return in_zone(naive, name)


def also_in(when, name):
    """' (11:00 AM Eastern)' when the booking zone differs from the app's, else ''."""
    if not name or name not in TZ_LABELS or name == settings.TIME_ZONE:
        return ""
    local = when.astimezone(zone(name))
    return f" ({local:%I:%M %p} {TZ_LABELS[name]})".replace(" 0", " ", 1)


def tz_select(selected=None):
    """Options for a <select name="tz">."""
    selected = selected or default_tz()
    return [(v, label, v == selected) for v, label in TZ_CHOICES]
