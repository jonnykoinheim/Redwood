"""Audrey in the team chat.

Message Audrey directly, or @audrey in a channel. The CRM passes the conversation and the
person's own upcoming appointments to Audrey's brain in the AI Chat app, then posts her reply.
Anything that does something (booking, texting a client, reminders) she sends to Jonny's
Command Center for approval first; she never books or texts on a teammate's say-so alone.
"""
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from datetime import timedelta

from django.db import close_old_connections, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .api import _audrey_user, _key_ok
from .models import Appointment, ChatMessage, Client, Conversation

CRM_CODE = "rw"
AUDREY_URL = os.environ.get("AUDREY_URL", "https://ai-chat-hovt.onrender.com")
log = logging.getLogger(__name__)


def audrey():
    return _audrey_user()


def wants_audrey(convo, body, sender):
    if sender is None or sender.username == "audrey":
        return False
    if convo.is_channel:
        return "@audrey" in body.lower()
    return convo.members.filter(username="audrey").exists()


def post_as_audrey(convo, body):
    msg = ChatMessage.objects.create(conversation=convo, sender=audrey(), body=body[:4000])
    Conversation.objects.filter(pk=convo.pk).update(last_message_at=msg.created_at)
    return msg


def _appointments_for(user, days=14):
    now = timezone.now()
    qs = (Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, starts_at__gte=now - timedelta(hours=2),
                                     starts_at__lt=now + timedelta(days=days))
          .filter(consultant=user).select_related("lead").order_by("starts_at"))
    return [{"when": timezone.localtime(a.starts_at).strftime("%a %b %-d, %-I:%M %p"), "minutes": a.duration_minutes,
             "client": a.lead.full_name, "phone": a.lead.phone, "company": a.lead.company,
             "notes": a.followup_notes[:200]} for a in qs[:40]]


def _ask(convo_id, msg_id):
    convo = Conversation.objects.get(pk=convo_id)
    trigger = ChatMessage.objects.select_related("sender").get(pk=msg_id)
    user = trigger.sender
    history = [{"who": m.sender.display_name if m.sender else "Someone", "audrey": bool(m.sender and m.sender.username == "audrey"),
                "body": m.body} for m in convo.messages.select_related("sender").order_by("-id")[:20]][::-1]
    clients = [{"name": c.full_name, "phone": c.phone, "company": c.company}
               for c in Client.objects.filter(consultant=user)[:50]]
    payload = {
        "crm": CRM_CODE, "conversation_id": convo.pk,
        "where": f"#{convo.name}" if convo.is_channel else "a direct message",
        "user": {"name": user.display_name, "username": user.username, "role": user.get_role_display()},
        "now": timezone.localtime().strftime("%A %B %-d, %Y, %-I:%M %p"),
        "appointments": _appointments_for(user), "clients": clients, "history": history,
    }
    req = urllib.request.Request(AUDREY_URL.rstrip("/") + "/api/audrey/crm-chat/", data=json.dumps(payload).encode(),
                                 headers={"X-Command-Key": os.environ.get("COMMAND_CENTER_KEY", ""),
                                          "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            reply = json.loads(r.read() or b"{}").get("reply")
    except (urllib.error.URLError, ValueError, TimeoutError) as e:
        log.warning("Audrey unreachable: %s", e)
        reply = "Sorry, I can't reach my notes right now. Try me again in a minute."
    if reply:
        post_as_audrey(convo, reply)


def ask_audrey_later(convo, msg):
    def run():
        try:
            _ask(convo.pk, msg.pk)
        except Exception:
            log.exception("Audrey chat failed")
        finally:
            close_old_connections()

    if os.environ.get("AUDREY_SYNC") == "1":
        return _ask(convo.pk, msg.pk)
    transaction.on_commit(lambda: threading.Thread(target=run, daemon=True).start())


# ---------------------------------------------------------------- endpoints for Audrey's brain

@csrf_exempt
@require_POST
def post(request):
    """Audrey posts a message (for example 'Jonny approved your request') into a conversation."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"error": "Bad JSON."}, status=400)
    convo = Conversation.objects.filter(pk=data.get("conversation_id")).first()
    body = str(data.get("body") or "").strip()
    if not convo or not body:
        return JsonResponse({"error": "Need conversation_id and body."}, status=400)
    return JsonResponse({"ok": True, "id": post_as_audrey(convo, body).pk})


@require_GET
def appointments(request):
    """Upcoming appointments for one teammate (by username), for reminder texts."""
    if not _key_ok(request):
        return JsonResponse({"error": "Wrong or missing key."}, status=401)
    from .models import User

    user = User.objects.filter(username=request.GET.get("user", "")).first()
    if not user:
        return JsonResponse({"appointments": []})
    now = timezone.now()
    qs = (Appointment.objects.filter(status=Appointment.STATUS_SCHEDULED, consultant=user, starts_at__gte=now - timedelta(minutes=5),
                                     starts_at__lt=now + timedelta(days=2)).select_related("lead").order_by("starts_at"))
    return JsonResponse({"appointments": [
        {"id": a.pk, "start": timezone.localtime(a.starts_at).isoformat(), "minutes": a.duration_minutes,
         "client": a.lead.full_name, "phone": a.lead.phone, "email": a.lead.email, "company": a.lead.company,
         "notes": a.followup_notes[:300]} for a in qs]})
