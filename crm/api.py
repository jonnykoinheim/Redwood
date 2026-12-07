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
from django.views.decorators.http import require_GET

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
