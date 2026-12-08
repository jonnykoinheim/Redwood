"""Read-only summary feed for the Command Center desktop app.

GET /api/summary/ with the header  X-Command-Key: <COMMAND_CENTER_KEY>
Returns the same numbers the dashboard shows. It changes nothing.
The feed is switched off until COMMAND_CENTER_KEY is set on the server.
"""

import hmac
import os
from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Appointment, Client, Collection, Lead, LeadList, Note, Sale


def _key_ok(request):
    expected = os.environ.get("COMMAND_CENTER_KEY", "")
    given = request.headers.get("X-Command-Key", "")
    return bool(expected) and len(expected) >= 24 and hmac.compare_digest(given, expected)


def _money(value):
    return float(value or 0)


def _name(user):
    return user.display_name if user else ""


@require_GET
def summary(request):
    if not os.environ.get("COMMAND_CENTER_KEY"):
        return JsonResponse({"error": "The Command Center feed is not switched on for this app."}, status=503)
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)

    now = timezone.localtime()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today.replace(day=1)
    week_end = today + timedelta(days=7)
    scheduled = Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED)

    sales_month = Sale.objects.filter(sold_at__gte=month_start).aggregate(n=Count("id"), t=Sum("amount"))
    stages = dict(Lead.objects.values_list("stage").annotate(n=Count("id")))

    upcoming = []
    for a in scheduled.filter(starts_at__gte=today, starts_at__lt=week_end).select_related("lead", "consultant", "set_by").order_by("starts_at")[:25]:
        start = timezone.localtime(a.starts_at)
        upcoming.append({
            "id": a.pk,
            "starts_at": start.isoformat(),
            "minutes": a.duration_minutes,
            "name": a.lead.full_name if a.lead else "",
            "company": a.lead.company if a.lead else "",
            "phone": a.lead.phone if a.lead else "",
            "consultant": _name(a.consultant),
            "set_by": _name(a.set_by),
            "path": a.get_absolute_url(),
        })

    activity = []
    for n in Note.objects.select_related("author", "lead", "client")[:20]:
        who = n.lead.full_name if n.lead else (n.client.full_name if n.client else "")
        activity.append({
            "at": timezone.localtime(n.created_at).isoformat(),
            "kind": n.get_kind_display(),
            "title": n.title,
            "body": n.body[:240],
            "about": who,
            "author": _name(n.author),
        })

    lists = [
        {"name": l.name, "total": l.total, "new": l.new}
        for l in LeadList.objects.annotate(
            total=Count("leads"),
            new=Count("leads", filter=Q(leads__stage=Lead.STAGE_NEW)),
        )[:20]
    ]

    return JsonResponse({
        "generated_at": now.isoformat(),
        "month": now.strftime("%B"),
        "kpis": {
            "new_leads": stages.get(Lead.STAGE_NEW, 0),
            "appointments_today": scheduled.filter(starts_at__gte=today, starts_at__lt=today + timedelta(days=1)).count(),
            "appointments_week": scheduled.filter(starts_at__gte=today, starts_at__lt=week_end).count(),
            "working": stages.get(Lead.STAGE_WORKING, 0),
            "clients": Client.objects.count(),
            "sales_month_count": sales_month["n"] or 0,
            "sales_month_total": _money(sales_month["t"]),
            "to_collect": _money(Collection.objects.filter(status=Collection.STATUS_PENDING).aggregate(t=Sum("amount"))["t"]),
            "collected_month": _money(Collection.objects.filter(
                status=Collection.STATUS_COLLECTED, collected_at__gte=month_start).aggregate(t=Sum("amount"))["t"]),
        },
        "pipeline": [
            {"stage": label, "key": key, "n": stages.get(key, 0)}
            for key, label in Lead.STAGE_CHOICES
        ],
        "upcoming": upcoming,
        "activity": activity,
        "lists": lists,
    })


# ---------------------------------------------------------------- Audrey: busy times and booking

def _audrey_user():
    """The CRM user Audrey's bookings are 'set by'. She can't sign in."""
    from .models import User

    user, created = User.objects.get_or_create(
        username="audrey", defaults={"first_name": "Audrey", "role": User.ROLE_FOLLOWUP, "is_active": False})
    if created:
        user.set_unusable_password()
        user.save()
    return user


def _find_lead(phone, email):
    from .importer import normalize_phone

    digits = normalize_phone(phone)
    if len(digits) >= 7:
        for lead in Lead.objects.filter(phone__endswith=digits[-4:]):
            if normalize_phone(lead.phone) == digits:
                return lead
        for c in Client.objects.filter(phone__endswith=digits[-4:]).select_related("lead"):
            if normalize_phone(c.phone) == digits:
                return c.lead or _lead_for_client(c)
    if email:
        lead = Lead.objects.filter(email__iexact=email).first()
        if lead:
            return lead
        c = Client.objects.filter(email__iexact=email).select_related("lead").first()
        if c:
            return c.lead or _lead_for_client(c)
    return None


def _lead_for_client(c):
    lead = Lead.objects.create(first_name=c.first_name, last_name=c.last_name, phone=c.phone, email=c.email,
                               company=c.company, consultant=c.consultant, stage=Lead.STAGE_SOLD)
    c.lead = lead
    c.save(update_fields=["lead"])
    return lead


@require_GET
def busy(request):
    """Scheduled appointments in the next `days` days, so Audrey doesn't double-book."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    from .models import User

    days = min(int(request.GET.get("days") or 14), 60)
    now = timezone.now()
    slots = [
        {"start": timezone.localtime(a.starts_at).isoformat(),
         "end": timezone.localtime(a.starts_at + timedelta(minutes=a.duration_minutes)).isoformat(),
         "consultant": _name(a.consultant)}
        for a in Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, starts_at__gte=now,
                                            starts_at__lt=now + timedelta(days=days)).select_related("consultant")
    ]
    consultants = [u.display_name for u in User.objects.filter(is_active=True, role=User.ROLE_CONSULTANT)]
    return JsonResponse({"time_zone": str(timezone.get_current_timezone()), "busy": slots, "consultants": consultants})


@csrf_exempt
@require_POST
def book(request):
    """Book an appointment for a person, adding them as a lead if they're new. Set by Audrey."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    import json

    from django.db import transaction
    from django.utils.dateparse import parse_datetime

    from .importer import format_phone
    from .models import User
    from .timezones import in_zone

    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"error": "Bad JSON."}, status=400)
    when = parse_datetime(str(data.get("when") or ""))
    if when is None:
        return JsonResponse({"error": "Give 'when' as YYYY-MM-DDTHH:MM."}, status=400)
    if timezone.is_naive(when):
        when = in_zone(when, data.get("tz"))
    if when < timezone.now() - timedelta(minutes=5):
        return JsonResponse({"error": "That time is in the past."}, status=400)
    duration = int(data.get("minutes") or 30)
    clash = Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, starts_at__lt=when + timedelta(minutes=duration),
                                       starts_at__gt=when - timedelta(minutes=120))
    clash = [a for a in clash if a.starts_at + timedelta(minutes=a.duration_minutes) > when]
    consultant = None
    if data.get("consultant"):
        name = str(data["consultant"]).strip().lower()
        people = list(User.objects.filter(is_active=True))
        consultant = next((u for u in people if name == u.username.lower()), None) or next(
            (u for u in people if name in (u.display_name.lower(), u.first_name.lower())), None)
    if clash and (consultant is None or any(a.consultant_id in (None, consultant.pk) for a in clash)):
        return JsonResponse({"error": "That time is already booked.", "clash": True}, status=409)

    audrey = _audrey_user()
    name = str(data.get("name") or "").strip()
    first, _, last = name.partition(" ")
    with transaction.atomic():
        lead = _find_lead(data.get("phone"), data.get("email"))
        created = lead is None
        if created:
            lst, _ = LeadList.objects.get_or_create(name="Booked by Audrey")
            lead = Lead.objects.create(first_name=first[:100], last_name=last[:100], phone=format_phone(data.get("phone") or ""),
                                       email=str(data.get("email") or "")[:254], lead_list=lst)
        appt = Appointment.objects.create(lead=lead, starts_at=when, duration_minutes=duration, set_by=audrey,
                                          consultant=consultant, followup_notes=str(data.get("notes") or "")[:4000])
        if lead.stage in (Lead.STAGE_NEW, *Lead.CLOSED_OUT_STAGES):
            lead.set_stage(Lead.STAGE_APPOINTMENT)
        if consultant:
            lead.consultant = consultant
        lead.save()
        Note.objects.create(lead=lead, appointment=appt, author=audrey, kind=Note.KIND_APPOINTMENT,
                            title=f"Audrey booked {timezone.localtime(when):%a %b %d, %I:%M %p}"
                            + (f" with {consultant.display_name}" if consultant else "") + " (by text)",
                            body=str(data.get("notes") or ""))
    return JsonResponse({"ok": True, "appointment": appt.pk, "lead": lead.pk, "new_lead": created,
                         "when": timezone.localtime(when).isoformat(), "path": appt.get_absolute_url()})


def _digits(phone):
    d = "".join(ch for ch in str(phone or "") if ch.isdigit())
    return d[-10:]


def _appt_json(a):
    lead = a.lead
    return {"id": a.pk, "start": timezone.localtime(a.starts_at).isoformat(),
            "end": timezone.localtime(a.starts_at + timedelta(minutes=a.duration_minutes)).isoformat(),
            "minutes": a.duration_minutes, "consultant": _name(a.consultant), "who": lead.full_name,
            "phone": lead.phone, "company": getattr(lead, "company", "") or "", "path": a.get_absolute_url(),
            "status": a.status, "past": a.starts_at < timezone.now()}


@require_GET
def appointments(request):
    """Appointments from the start of today (or ?past= days before) through ?days= ahead, with who they're with,
    for Audrey. Includes ones already held today. ?phone= limits it to one person."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    days = min(int(request.GET.get("days") or 14), 60)
    past = min(int(request.GET.get("past") or 0), 60)
    now = timezone.now()
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    qs = (Appointment.objects.filter(status__in=[Appointment.STATUS_SCHEDULED, Appointment.STATUS_HELD],
                                     starts_at__gte=today - timedelta(days=past),
                                     starts_at__lt=now + timedelta(days=days)).select_related("lead", "consultant").order_by("starts_at"))
    phone = _digits(request.GET.get("phone"))
    rows = [a for a in qs if not phone or _digits(a.lead.phone) == phone]
    return JsonResponse({"time_zone": str(timezone.get_current_timezone()), "appointments": [_appt_json(a) for a in rows]})


@csrf_exempt
@require_POST
def reschedule(request):
    """Move a scheduled appointment to a new time (Audrey, when the person asks). Same clash rules as booking."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    import json

    from django.utils.dateparse import parse_datetime

    from .timezones import in_zone

    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"error": "Bad JSON."}, status=400)
    appt = Appointment.objects.filter(pk=data.get("id"), status=Appointment.STATUS_SCHEDULED).select_related("lead", "consultant").first()
    if not appt:
        return JsonResponse({"error": "No scheduled appointment with that id."}, status=404)
    if data.get("phone") and _digits(data["phone"]) != _digits(appt.lead.phone):
        return JsonResponse({"error": "That appointment belongs to someone else."}, status=403)
    when = parse_datetime(str(data.get("when") or ""))
    if when is None:
        return JsonResponse({"error": "Give 'when' as YYYY-MM-DDTHH:MM."}, status=400)
    if timezone.is_naive(when):
        when = in_zone(when, data.get("tz"))
    if when < timezone.now() - timedelta(minutes=5):
        return JsonResponse({"error": "That time is in the past."}, status=400)
    duration = appt.duration_minutes
    clash = (Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, starts_at__lt=when + timedelta(minutes=duration),
                                        starts_at__gt=when - timedelta(minutes=120)).exclude(pk=appt.pk))
    clash = [a for a in clash if a.starts_at + timedelta(minutes=a.duration_minutes) > when]
    if clash and (appt.consultant_id is None or any(a.consultant_id in (None, appt.consultant_id) for a in clash)):
        return JsonResponse({"error": "That time is already booked.", "clash": True}, status=409)
    old = appt.starts_at
    appt.starts_at = when
    appt.save(update_fields=["starts_at"])
    how = str(data.get("by") or "by text")[:40]
    Note.objects.create(lead=appt.lead, appointment=appt, author=_audrey_user(), kind=Note.KIND_APPOINTMENT,
                        title=f"Audrey moved the appointment from {timezone.localtime(old):%a %b %d, %I:%M %p} "
                              f"to {timezone.localtime(when):%a %b %d, %I:%M %p} ({how})",
                        body=str(data.get("notes") or ""))
    return JsonResponse({"ok": True, "appointment": _appt_json(appt), "was": timezone.localtime(old).isoformat()})
