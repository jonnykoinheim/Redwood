import calendar as pycal
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .importer import normalize_phone, parse_upload
from .timezones import also_in, in_zone
from .models import Appointment, Client, Collection, Lead, LeadList, Note, Package, Sale, User
from .roles import CAN_ADD_CONSULT_NOTES, CAN_UPLOAD_LEADS, can, has_tab, tab_required


# ---------------------------------------------------------------- helpers

def _consultants():
    return User.objects.filter(is_active=True).filter(
        Q(role=User.ROLE_CONSULTANT) | Q(role=User.ROLE_ADMIN) | Q(is_superuser=True)
    ).order_by("first_name", "username")


def _parse_amount(raw):
    try:
        amount = Decimal(str(raw).replace("$", "").replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return amount if amount > 0 else None


def _parse_when(date_str, time_str, tz=None):
    try:
        d = date.fromisoformat(date_str)
        t = time.fromisoformat(time_str)
    except (TypeError, ValueError):
        return None
    return in_zone(datetime.combine(d, t), tz)


def _back(request, fallback):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(fallback)


def _require(request, ability):
    if not can(request.user, ability):
        raise PermissionDenied


# ---------------------------------------------------------------- live updates

@login_required
def pulse(request):
    """Tiny endpoint every open page polls to know when something changed."""
    last = Note.objects.aggregate(m=Max("id"))["m"] or 0
    data = {"v": last}
    if has_tab(request.user, "chat"):
        from .chat import latest_unread, unread_counts

        data["chat"] = sum(unread_counts(request.user).values())
        data["chat_latest"] = latest_unread(request.user) if data["chat"] else None
    return JsonResponse(data)


# ---------------------------------------------------------------- dashboard

@login_required
def dashboard(request):
    now = timezone.localtime()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)
    week_end = today_start + timedelta(days=7)

    sales_month = Sale.objects.filter(sold_at__gte=month_start).aggregate(n=Count("id"), t=Sum("amount"))
    ctx = {
        "kpi_new": Lead.objects.filter(stage=Lead.STAGE_NEW).count(),
        "kpi_appts_today": Appointment.objects.filter(
            status=Appointment.STATUS_SCHEDULED, starts_at__gte=today_start, starts_at__lt=today_start + timedelta(days=1)
        ).count(),
        "kpi_appts_week": Appointment.objects.filter(
            status=Appointment.STATUS_SCHEDULED, starts_at__gte=today_start, starts_at__lt=week_end
        ).count(),
        "kpi_working": Lead.objects.filter(stage=Lead.STAGE_WORKING).count(),
        "kpi_sales_n": sales_month["n"] or 0,
        "kpi_sales_t": sales_month["t"] or 0,
        "kpi_outstanding": Collection.objects.filter(status=Collection.STATUS_PENDING).aggregate(t=Sum("amount"))["t"] or 0,
        "kpi_collected_month": Collection.objects.filter(
            status=Collection.STATUS_COLLECTED, collected_at__gte=month_start
        ).aggregate(t=Sum("amount"))["t"] or 0,
        "upcoming": Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, starts_at__gte=today_start)
        .select_related("lead", "consultant")[:8],
        "activity": Note.objects.select_related("author", "lead", "client")[:15],
        "funnel": _funnel(),
        "month_name": now.strftime("%B"),
    }
    return render(request, "crm/dashboard.html", ctx)


def _funnel():
    counts = dict(Lead.objects.values_list("stage").annotate(n=Count("id")))
    total = sum(counts.values()) or 1
    rows = []
    for key, label, cls in [
        (Lead.STAGE_NEW, "New", "new"),
        (Lead.STAGE_APPOINTMENT, "Appointment Set", "appointment"),
        (Lead.STAGE_WORKING, "Working", "working"),
        (Lead.STAGE_SOLD, "Sold", "sold"),
        (Lead.STAGE_NOT_INTERESTED, "Not Interested", "not_interested"),
        (Lead.STAGE_DISCONNECTED, "Disconnected", "disconnected"),
        (Lead.STAGE_OTHER, "Other Reason", "other"),
        (Lead.STAGE_LOST, "Lost", "lost"),
    ]:
        n = counts.get(key, 0)
        rows.append({"label": label, "n": n, "pct": round(n * 100 / total), "cls": cls})
    return rows


# ---------------------------------------------------------------- new leads

@login_required
@tab_required("leads")
def leads(request):
    view = request.GET.get("view", "new")
    q = request.GET.get("q", "").strip()
    list_id = request.GET.get("list", "")
    qs = Lead.objects.select_related("lead_list")
    if view == "called":
        qs = qs.filter(stage__in=Lead.CLOSED_OUT_STAGES).order_by("-stage_changed_at")
    elif view == "booked":
        qs = qs.exclude(stage__in=Lead.CLOSED_OUT_STAGES + [Lead.STAGE_NEW]).order_by("-stage_changed_at")
    else:
        view = "new"
        qs = qs.filter(stage=Lead.STAGE_NEW)
    if list_id.isdigit():
        qs = qs.filter(lead_list_id=int(list_id))
    if q:
        digits = normalize_phone(q)
        cond = Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q) | Q(company__icontains=q)
        if len(digits) >= 3:
            cond |= Q(phone__icontains=digits[-4:])
        qs = qs.filter(cond)
    ctx = {
        "leads": qs[:300],
        "total": qs.count(),
        "view": view,
        "q": q,
        "list_id": list_id,
        "lead_lists": LeadList.objects.all()[:50],
        "consultants": _consultants(),
        "counts": {
            "new": Lead.objects.filter(stage=Lead.STAGE_NEW).count(),
            "called": Lead.objects.filter(stage__in=Lead.CLOSED_OUT_STAGES).count(),
            "booked": Lead.objects.exclude(stage__in=Lead.CLOSED_OUT_STAGES + [Lead.STAGE_NEW]).count(),
        },
        "today": timezone.localdate().isoformat(),
    }
    return render(request, "crm/leads.html", ctx)


@login_required
@require_POST
def leads_upload(request):
    _require(request, CAN_UPLOAD_LEADS)
    f = request.FILES.get("file")
    if not f:
        messages.error(request, "Choose a CSV or Excel file to upload.")
        return redirect("leads")
    try:
        rows = parse_upload(f.name, f.read())
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("leads")
    except Exception:
        messages.error(request, "That file couldn't be read. Save it as .csv or .xlsx and try again.")
        return redirect("leads")

    skip_dupes = request.POST.get("skip_duplicates") == "on"
    existing = set()
    if skip_dupes:
        existing = {normalize_phone(p) for p in Lead.objects.exclude(phone="").values_list("phone", flat=True)}

    with transaction.atomic():
        lead_list = LeadList.objects.create(
            name=request.POST.get("name", "").strip() or f.name, uploaded_by=request.user
        )
        to_create, skipped = [], 0
        for rec in rows:
            key = normalize_phone(rec["phone"])
            if skip_dupes and key and key in existing:
                skipped += 1
                continue
            existing.add(key)
            to_create.append(Lead(lead_list=lead_list, **rec))
        Lead.objects.bulk_create(to_create)
        lead_list.row_count = len(to_create)
        lead_list.skipped_count = skipped
        lead_list.save()
        Note.objects.create(
            author=request.user,
            kind=Note.KIND_SYSTEM,
            title=f"Uploaded list “{lead_list.name}”",
            body=f"{len(to_create)} new prospects added" + (f", {skipped} duplicates skipped" if skipped else ""),
        )
    msg = f"Added {len(to_create)} prospects from {lead_list.name}."
    if skipped:
        msg += f" Skipped {skipped} already in the system."
    messages.success(request, msg)
    return redirect("leads")


@login_required
@require_POST
@tab_required("leads")
def lead_outcome(request, pk):
    lead = get_object_or_404(Lead, pk=pk)
    outcome = request.POST.get("outcome")
    reason = request.POST.get("reason", "").strip()
    notes = request.POST.get("notes", "").strip()

    if outcome in (Lead.STAGE_NOT_INTERESTED, Lead.STAGE_DISCONNECTED, Lead.STAGE_OTHER):
        if outcome == Lead.STAGE_OTHER and not reason:
            messages.error(request, "Add a short reason for “Other Reason”.")
            return _back(request, "leads")
        lead.set_stage(outcome, reason)
        lead.save()
        Note.objects.create(
            lead=lead, author=request.user, kind=Note.KIND_OUTCOME,
            title=f"Marked {lead.get_stage_display()}", body="\n".join(x for x in [reason, notes] if x),
        )
        messages.success(request, f"{lead.full_name} marked {lead.get_stage_display()}.")
        return _back(request, "leads")

    if outcome == Lead.STAGE_APPOINTMENT:
        tz = request.POST.get("tz")
        when = _parse_when(request.POST.get("date"), request.POST.get("time"), tz)
        if not when:
            messages.error(request, "Pick a date and time for the appointment.")
            return _back(request, "leads")
        consultant = None
        cid = request.POST.get("consultant")
        if cid and cid.isdigit():
            consultant = _consultants().filter(pk=int(cid)).first()
        with transaction.atomic():
            appt = Appointment.objects.create(
                lead=lead, starts_at=when, set_by=request.user, consultant=consultant,
                followup_notes=notes, duration_minutes=int(request.POST.get("duration") or 30),
            )
            lead.set_stage(Lead.STAGE_APPOINTMENT)
            if consultant:
                lead.consultant = consultant
            lead.save()
            Note.objects.create(
                lead=lead, appointment=appt, author=request.user, kind=Note.KIND_APPOINTMENT,
                title=f"Appointment set for {timezone.localtime(when):%a %b %d, %I:%M %p}{also_in(when, tz)}"
                + (f" with {consultant.display_name}" if consultant else ""),
                body=notes,
            )
        messages.success(request, f"Appointment with {lead.full_name} added to the company calendar.")
        return _back(request, "leads")

    if outcome == "reopen":
        lead.set_stage(Lead.STAGE_NEW)
        lead.save()
        Note.objects.create(lead=lead, author=request.user, kind=Note.KIND_SYSTEM, title="Moved back to New Leads")
        messages.success(request, f"{lead.full_name} is back in New Leads.")
        return _back(request, "leads")

    messages.error(request, "Unknown outcome.")
    return _back(request, "leads")


# ---------------------------------------------------------------- calendar

@login_required
@tab_required("calendar")
def calendar_view(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get("y", today.year))
        month = int(request.GET.get("m", today.month))
        first = date(year, month, 1)
    except ValueError:
        first = today.replace(day=1)
    weeks = pycal.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month)
    range_start = timezone.make_aware(datetime.combine(weeks[0][0], time.min))
    range_end = timezone.make_aware(datetime.combine(weeks[-1][-1] + timedelta(days=1), time.min))

    appts = Appointment.objects.filter(starts_at__gte=range_start, starts_at__lt=range_end).exclude(
        status=Appointment.STATUS_CANCELED
    ).select_related("lead", "consultant")
    if request.GET.get("mine") == "1":
        appts = appts.filter(consultant=request.user)
    by_day = {}
    for a in appts:
        by_day.setdefault(timezone.localtime(a.starts_at).date(), []).append(a)

    grid = [[{"date": d, "in_month": d.month == first.month, "is_today": d == today, "appts": by_day.get(d, [])}
             for d in week] for week in weeks]
    prev_m = (first - timedelta(days=1)).replace(day=1)
    next_m = (first + timedelta(days=32)).replace(day=1)
    upcoming = Appointment.objects.filter(
        status=Appointment.STATUS_SCHEDULED, starts_at__gte=timezone.now() - timedelta(hours=2)
    ).select_related("lead", "consultant")
    if request.GET.get("mine") == "1":
        upcoming = upcoming.filter(consultant=request.user)
    return render(request, "crm/calendar.html", {
        "grid": grid, "month": first, "prev": prev_m, "next": next_m, "today": today,
        "upcoming": upcoming[:12], "mine": request.GET.get("mine") == "1",
        "weekdays": ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
    })


@login_required
@tab_required("calendar")
def appointment_detail(request, pk):
    appt = get_object_or_404(Appointment.objects.select_related("lead", "consultant", "set_by"), pk=pk)
    lead = appt.lead
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "note":
            _require(request, CAN_ADD_CONSULT_NOTES)
            body = request.POST.get("body", "").strip()
            if not body:
                messages.error(request, "Write a note before saving.")
                return redirect(appt)
            with transaction.atomic():
                Note.objects.create(
                    lead=lead, appointment=appt, author=request.user, kind=Note.KIND_CONSULT,
                    title="Consultant call notes", body=body,
                )
                appt.status = Appointment.STATUS_HELD
                if not appt.consultant:
                    appt.consultant = request.user
                appt.save()
                moved = lead.stage in (Lead.STAGE_APPOINTMENT, Lead.STAGE_NEW)
                if moved:
                    lead.set_stage(Lead.STAGE_WORKING)
                if not lead.consultant:
                    lead.consultant = request.user
                lead.save()
                if moved:
                    Note.objects.create(lead=lead, author=request.user, kind=Note.KIND_SYSTEM,
                                        title="Moved to Working")
            messages.success(request, "Notes saved." + (f" {lead.full_name} is now in Working." if moved else ""))
            return redirect(appt)
        if action == "reschedule":
            tz = request.POST.get("tz")
            when = _parse_when(request.POST.get("date"), request.POST.get("time"), tz)
            if not when:
                messages.error(request, "Pick a valid date and time.")
                return redirect(appt)
            cid = request.POST.get("consultant")
            appt.consultant = _consultants().filter(pk=int(cid)).first() if cid and cid.isdigit() else None
            appt.starts_at = when
            appt.status = Appointment.STATUS_SCHEDULED if appt.status == Appointment.STATUS_CANCELED else appt.status
            appt.save()
            Note.objects.create(
                lead=lead, appointment=appt, author=request.user, kind=Note.KIND_APPOINTMENT,
                title=f"Appointment moved to {timezone.localtime(when):%a %b %d, %I:%M %p}{also_in(when, tz)}"
                + (f" with {appt.consultant.display_name}" if appt.consultant else ""),
            )
            messages.success(request, "Appointment updated.")
            return redirect(appt)
        if action == "cancel":
            appt.status = Appointment.STATUS_CANCELED
            appt.save()
            Note.objects.create(lead=lead, appointment=appt, author=request.user, kind=Note.KIND_APPOINTMENT,
                                title="Appointment canceled", body=request.POST.get("reason", "").strip())
            messages.success(request, "Appointment canceled and removed from the calendar.")
            return redirect("calendar")
    local = timezone.localtime(appt.starts_at)
    return render(request, "crm/appointment.html", {
        "appt": appt, "lead": lead, "local": local,
        "notes": lead.notes.select_related("author")[:50],
        "consultants": _consultants(),
    })


# ---------------------------------------------------------------- working

@login_required
@tab_required("working")
def working(request):
    qs = Lead.objects.filter(stage=Lead.STAGE_WORKING).select_related("consultant").annotate(
        last_note=Max("notes__created_at")
    ).order_by("-last_note")
    mine = request.GET.get("mine") == "1"
    if mine:
        qs = qs.filter(consultant=request.user)
    leads_list = list(qs)
    latest = {}
    for n in Note.objects.filter(lead__in=leads_list).exclude(kind=Note.KIND_SYSTEM).order_by("lead_id", "-created_at"):
        latest.setdefault(n.lead_id, n)
    for lead in leads_list:
        lead.latest_note = latest.get(lead.pk)
    return render(request, "crm/working.html", {
        "leads": leads_list, "mine": mine, "packages": Package.objects.filter(is_active=True),
    })


@login_required
def lead_detail(request, pk):
    lead = get_object_or_404(Lead.objects.select_related("consultant", "lead_list"), pk=pk)
    if not (has_tab(request.user, "working") or has_tab(request.user, "leads")):
        raise PermissionDenied
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "note":
            body = request.POST.get("body", "").strip()
            if body:
                Note.objects.create(lead=lead, client=getattr(lead, "client", None), author=request.user,
                                    kind=Note.KIND_NOTE, title="Note", body=body)
                messages.success(request, "Note added.")
            return redirect(lead)
        if action == "lost":
            _require(request, CAN_ADD_CONSULT_NOTES)
            lead.set_stage(Lead.STAGE_LOST, request.POST.get("reason", "").strip())
            lead.save()
            Note.objects.create(lead=lead, author=request.user, kind=Note.KIND_OUTCOME,
                                title="Marked Lost", body=lead.outcome_reason)
            messages.success(request, f"{lead.full_name} marked lost.")
            return redirect("working")
        if action == "rework":
            _require(request, CAN_ADD_CONSULT_NOTES)
            lead.set_stage(Lead.STAGE_WORKING)
            lead.save()
            Note.objects.create(lead=lead, author=request.user, kind=Note.KIND_SYSTEM, title="Moved back to Working")
            return redirect(lead)
        if action == "assign":
            _require(request, CAN_ADD_CONSULT_NOTES)
            cid = request.POST.get("consultant")
            lead.consultant = _consultants().filter(pk=int(cid)).first() if cid and cid.isdigit() else None
            lead.save()
            Note.objects.create(lead=lead, author=request.user, kind=Note.KIND_SYSTEM,
                                title=f"Assigned to {lead.consultant.display_name if lead.consultant else 'nobody'}")
            return redirect(lead)
    return render(request, "crm/lead_detail.html", {
        "lead": lead,
        "notes": lead.notes.select_related("author"),
        "appointments": lead.appointments.select_related("consultant"),
        "packages": Package.objects.filter(is_active=True),
        "consultants": _consultants(),
        "client": getattr(lead, "client", None),
    })


@login_required
@require_POST
def mark_sale(request, pk):
    """Record a verbal commitment: creates/updates the client, the sale and the collection."""
    _require(request, CAN_ADD_CONSULT_NOTES)
    lead = get_object_or_404(Lead, pk=pk)
    amount = _parse_amount(request.POST.get("amount"))
    if not amount:
        messages.error(request, "Enter the sale amount.")
        return _back(request, lead.get_absolute_url())
    package = None
    pid = request.POST.get("package")
    if pid and pid.isdigit():
        package = Package.objects.filter(pk=int(pid)).first()
    notes = request.POST.get("notes", "").strip()
    with transaction.atomic():
        client = _record_sale(request.user, lead=lead, package=package, amount=amount, notes=notes)
    messages.success(request, f"Sale logged. {client.full_name} is now in Clients and Collecting.")
    return redirect(client)


def _record_sale(user, *, amount, package=None, notes="", lead=None, client=None):
    if client is None:
        client, created = Client.objects.get_or_create(
            lead=lead,
            defaults=dict(first_name=lead.first_name, last_name=lead.last_name, phone=lead.phone,
                          email=lead.email, company=lead.company, consultant=lead.consultant or user),
        )
        Note.objects.filter(lead=lead, client__isnull=True).update(client=client)
    sale = Sale.objects.create(client=client, package=package, amount=amount, sold_by=user, notes=notes)
    Collection.objects.create(sale=sale, client=client, amount=amount, notes=notes)
    if lead:
        lead.set_stage(Lead.STAGE_SOLD)
        lead.save()
    Note.objects.create(
        lead=client.lead, client=client, author=user, kind=Note.KIND_SALE,
        title=f"Sale: ${amount:,.2f}" + (f" for {package.name}" if package else ""), body=notes,
    )
    return client


# ---------------------------------------------------------------- clients

@login_required
@tab_required("clients")
def clients(request):
    q = request.GET.get("q", "").strip()
    qs = Client.objects.select_related("consultant").annotate(
        sold=Sum("sales__amount"),
    )
    if q:
        digits = normalize_phone(q)
        cond = (Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q)
                | Q(company__icontains=q) | Q(sales__package__name__icontains=q))
        if " " in q:
            first, last = q.split(None, 1)
            cond |= Q(first_name__icontains=first, last_name__icontains=last)
        if len(digits) >= 3:
            cond |= Q(phone__icontains=digits[-4:])
        qs = qs.filter(cond).distinct()
    outstanding = dict(
        Collection.objects.filter(status=Collection.STATUS_PENDING).values_list("client").annotate(t=Sum("amount"))
    )
    rows = list(qs[:500])
    for c in rows:
        c.outstanding = outstanding.get(c.pk, 0)
    return render(request, "crm/clients.html", {"clients": rows, "q": q})


@login_required
@tab_required("clients")
def client_detail(request, pk):
    client = get_object_or_404(Client.objects.select_related("lead", "consultant"), pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "note":
            body = request.POST.get("body", "").strip()
            if body:
                Note.objects.create(client=client, lead=client.lead, author=request.user,
                                    kind=Note.KIND_NOTE, title="Note", body=body)
                messages.success(request, "Note added to the client file.")
        elif action == "edit":
            for f in ("first_name", "last_name", "phone", "email", "company"):
                setattr(client, f, request.POST.get(f, "").strip()[:200])
            client.save()
            Note.objects.create(client=client, lead=client.lead, author=request.user, kind=Note.KIND_SYSTEM,
                                title="Contact details updated")
            messages.success(request, "Client details saved.")
        elif action == "sale":
            _require(request, CAN_ADD_CONSULT_NOTES)
            amount = _parse_amount(request.POST.get("amount"))
            if not amount:
                messages.error(request, "Enter the sale amount.")
            else:
                pid = request.POST.get("package")
                package = Package.objects.filter(pk=int(pid)).first() if pid and pid.isdigit() else None
                with transaction.atomic():
                    _record_sale(request.user, client=client, package=package, amount=amount,
                                 notes=request.POST.get("notes", "").strip())
                messages.success(request, "Additional sale logged and added to Collecting.")
        return redirect(client)
    timeline = Note.objects.filter(Q(client=client) | (Q(lead=client.lead) if client.lead_id else Q(pk__in=[]))
                                   ).select_related("author").distinct()
    return render(request, "crm/client_detail.html", {
        "client": client,
        "sales": client.sales.select_related("package", "sold_by", "collection"),
        "timeline": timeline,
        "packages": Package.objects.filter(is_active=True),
        "appointments": client.lead.appointments.select_related("consultant") if client.lead_id else [],
    })


# ---------------------------------------------------------------- collections

@login_required
@tab_required("collections")
def collections(request):
    view = request.GET.get("view", "pending")
    if view == "collected":
        qs = Collection.objects.filter(status=Collection.STATUS_COLLECTED).order_by("-collected_at")
    else:
        view = "pending"
        qs = Collection.objects.filter(status=Collection.STATUS_PENDING).order_by("created_at")
    qs = qs.select_related("client", "sale__package", "sale__sold_by", "collected_by")
    return render(request, "crm/collections.html", {
        "items": qs[:300],
        "view": view,
        "pending_total": Collection.objects.filter(status=Collection.STATUS_PENDING).aggregate(t=Sum("amount"))["t"] or 0,
        "pending_count": Collection.objects.filter(status=Collection.STATUS_PENDING).count(),
        "collected_total": Collection.objects.filter(status=Collection.STATUS_COLLECTED).aggregate(t=Sum("amount"))["t"] or 0,
    })


@login_required
@require_POST
@tab_required("collections")
def collection_update(request, pk):
    item = get_object_or_404(Collection.objects.select_related("client"), pk=pk)
    action = request.POST.get("action")
    notes = request.POST.get("notes", "").strip()
    if action == "notes":
        item.notes = notes
        item.save()
        Note.objects.create(client=item.client, lead=item.client.lead, author=request.user, kind=Note.KIND_COLLECTION,
                            title=f"Collection note (${item.amount:,.2f})", body=notes)
        messages.success(request, "Collection notes saved.")
    elif action == "collect":
        if notes:
            item.notes = notes
        item.status = Collection.STATUS_COLLECTED
        item.collected_at = timezone.now()
        item.collected_by = request.user
        item.save()
        Note.objects.create(client=item.client, lead=item.client.lead, author=request.user, kind=Note.KIND_COLLECTION,
                            title=f"Collected ${item.amount:,.2f}", body=notes)
        messages.success(request, f"${item.amount:,.2f} from {item.client.full_name} marked collected.")
    elif action == "undo":
        item.status = Collection.STATUS_PENDING
        item.collected_at = None
        item.collected_by = None
        item.save()
        Note.objects.create(client=item.client, lead=item.client.lead, author=request.user, kind=Note.KIND_COLLECTION,
                            title=f"Collection of ${item.amount:,.2f} reopened")
        messages.success(request, "Moved back to To Collect.")
    return _back(request, "collections")
