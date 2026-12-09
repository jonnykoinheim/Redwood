"""
The Command Center's "Going in" call cockpit:
- GET  /api/people/?q=   find a person by name, company, phone or email (leads and clients);
                         with no q, lists the people being worked right now.
- POST /api/outcome/     log a call outcome from the cockpit: Booked / Follow up / Not interested, with notes.
Both need the Command Center key, like the rest of the API.
"""
import json
from datetime import timedelta

from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .api import _digits, _key_ok, _name
from .models import Appointment, Client, Lead, Note

WORKING_STAGES = [Lead.STAGE_NEW, Lead.STAGE_APPOINTMENT, Lead.STAGE_WORKING]


def _person_json(lead, with_notes=True):
    now = timezone.now()
    upcoming = (lead.appointments.filter(status=Appointment.STATUS_SCHEDULED, starts_at__gte=now - timedelta(hours=1))
                .select_related("consultant").order_by("starts_at")[:3])
    row = {
        "id": lead.pk, "name": lead.full_name, "company": lead.company, "phone": lead.phone, "email": lead.email,
        "stage": lead.get_stage_display(), "stage_key": lead.stage, "consultant": _name(lead.consultant),
        "list": lead.lead_list.name if lead.lead_list_id else "", "path": lead.get_absolute_url(),
        "updated": timezone.localtime(lead.updated_at).isoformat(),
        "appointments": [{"id": a.pk, "start": timezone.localtime(a.starts_at).isoformat(), "minutes": a.duration_minutes,
                          "consultant": _name(a.consultant), "path": a.get_absolute_url()} for a in upcoming],
    }
    if with_notes:
        row["notes"] = [{"at": timezone.localtime(n.created_at).isoformat(), "kind": n.get_kind_display(),
                         "title": n.title, "body": n.body[:400], "author": _name(n.author)}
                        for n in lead.notes.select_related("author").order_by("-created_at")[:4]]
    return row


@require_GET
def people(request):
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    q = (request.GET.get("q") or "").strip()
    leads = Lead.objects.select_related("consultant", "lead_list")
    if q:
        digits = _digits(q) if sum(c.isdigit() for c in q) >= 4 else ""
        if digits:
            tail = digits[-4:]
            found = [l for l in leads.filter(phone__contains=tail) if digits in "".join(c for c in l.phone if c.isdigit())]
            for c in Client.objects.filter(phone__contains=tail).select_related("lead"):
                if c.lead_id and digits in "".join(ch for ch in c.phone if ch.isdigit()):
                    found.append(c.lead)
        else:
            words = q.split()
            cond = Q()
            for w in words:
                cond &= (Q(first_name__icontains=w) | Q(last_name__icontains=w) | Q(company__icontains=w) | Q(email__icontains=w))
            found = list(leads.filter(cond).order_by("-updated_at")[:20])
            ccond = Q()
            for w in words:
                ccond &= (Q(first_name__icontains=w) | Q(last_name__icontains=w) | Q(company__icontains=w) | Q(email__icontains=w))
            found += [c.lead for c in Client.objects.filter(ccond).select_related("lead")[:10] if c.lead_id]
        seen, rows = set(), []
        for lead in found:
            if lead.pk not in seen:
                seen.add(lead.pk)
                rows.append(_person_json(lead))
        return JsonResponse({"people": rows[:20]})
    # No search: the people being worked (appointment set or working), most recently touched first.
    rows = [_person_json(l, with_notes=False) for l in
            leads.filter(stage__in=[Lead.STAGE_APPOINTMENT, Lead.STAGE_WORKING]).order_by("-updated_at")[:40]]
    return JsonResponse({"people": rows, "new_untouched": Lead.objects.filter(stage=Lead.STAGE_NEW, consultant__isnull=True).count()})


def _author(username):
    from .models import User
    users = User.objects.filter(is_active=True)
    if username:
        u = users.filter(username__iexact=username).first()
        if u:
            return u
    return users.filter(is_superuser=True).order_by("id").first() or users.filter(role=User.ROLE_ADMIN).first()


@csrf_exempt
@require_POST
def outcome(request):
    """Log a call outcome. booked: stage Appointment Set (and an appointment if 'when' is given);
    follow_up: stage Working; not_interested: stage Not Interested. Notes go on the person as a call outcome."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    from django.utils.dateparse import parse_datetime

    from .timezones import in_zone

    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"error": "Bad JSON."}, status=400)
    lead = Lead.objects.filter(pk=data.get("id")).first()
    if not lead:
        return JsonResponse({"error": "No such person."}, status=404)
    kind = str(data.get("outcome") or "")
    labels = {"booked": "Booked", "follow_up": "Follow up", "not_interested": "Not interested"}
    if kind not in labels:
        return JsonResponse({"error": "outcome must be booked, follow_up or not_interested."}, status=400)
    author = _author(str(data.get("by") or ""))
    notes = str(data.get("notes") or "")[:4000]
    appt = None
    if kind == "booked" and data.get("when"):
        when = parse_datetime(str(data["when"]))
        if when is None:
            return JsonResponse({"error": "Give 'when' as YYYY-MM-DDTHH:MM."}, status=400)
        if timezone.is_naive(when):
            when = in_zone(when, data.get("tz"))
        if when < timezone.now() - timedelta(minutes=5):
            return JsonResponse({"error": "That time is in the past."}, status=400)
        minutes = int(data.get("minutes") or 30)
        from .models import User
        consultant = None
        if data.get("consultant"):
            name = str(data["consultant"]).strip().lower()
            people = list(User.objects.filter(is_active=True))
            consultant = next((u for u in people if name in (u.username.lower(), u.display_name.lower(), u.first_name.lower())), None)
        clash = [a for a in Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, starts_at__lt=when + timedelta(minutes=minutes),
                                                       starts_at__gt=when - timedelta(minutes=120))
                 if a.starts_at + timedelta(minutes=a.duration_minutes) > when]
        if clash and (consultant is None or any(a.consultant_id in (None, consultant.pk) for a in clash)):
            return JsonResponse({"error": "That time is already booked.", "clash": True}, status=409)
        appt = Appointment.objects.create(lead=lead, starts_at=when, duration_minutes=minutes, set_by=author,
                                          consultant=consultant, followup_notes=notes)
        if consultant:
            lead.consultant = consultant
    stage = {"booked": Lead.STAGE_APPOINTMENT, "follow_up": Lead.STAGE_WORKING, "not_interested": Lead.STAGE_NOT_INTERESTED}[kind]
    if lead.stage != Lead.STAGE_SOLD:
        lead.set_stage(stage, notes[:255] if kind == "not_interested" else "")
    lead.save()
    title = f"Call outcome: {labels[kind]}"
    if appt:
        title += f", {timezone.localtime(appt.starts_at):%a %b %d, %I:%M %p}"
    Note.objects.create(lead=lead, appointment=appt, author=author, kind=Note.KIND_OUTCOME, title=title + " (Command Center)", body=notes)
    return JsonResponse({"ok": True, "person": _person_json(lead), "appointment": appt.pk if appt else None})
