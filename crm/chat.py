"""Team chat: an open #general channel (plus any channels an admin adds) and
one-to-one direct messages. Uses the same polling approach as the rest of the
app, so there is nothing extra to deploy."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import BigIntegerField, Count, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .models import ChatMessage, ChatRead, Conversation, User
from .roles import ADMIN, can, tab_required

PAGE_SIZE = 200
MAX_LEN = 4000


# ---------------------------------------------------------------- helpers

def unread_counts(user):
    """{conversation_id: unread message count} for everything the user can see."""
    ids = list(Conversation.visible_to(user).values_list("id", flat=True))
    if not ids:
        return {}
    last_read = ChatRead.objects.filter(user=user, conversation=OuterRef("conversation")).values("last_read_id")[:1]
    rows = (
        ChatMessage.objects.filter(conversation_id__in=ids)
        .exclude(sender=user)
        .annotate(lr=Coalesce(Subquery(last_read), Value(0), output_field=BigIntegerField()))
        .filter(id__gt=F("lr"))
        .values("conversation_id")
        .annotate(n=Count("id"))
        .order_by()
    )
    return {r["conversation_id"]: r["n"] for r in rows}


def latest_unread(user):
    """The newest message the user hasn't read yet (for the pop-up notice), or None."""
    counts = unread_counts(user)
    if not counts:
        return None
    msg = (
        ChatMessage.objects.filter(conversation_id__in=counts.keys())
        .exclude(sender=user)
        .select_related("sender", "conversation")
        .order_by("-id")
        .first()
    )
    if not msg:
        return None
    convo = msg.conversation
    return {
        "id": msg.id,
        "sender": msg.sender.display_name if msg.sender else "Someone",
        "where": f"#{convo.name}" if convo.is_channel else "a direct message",
        "body": msg.body[:120],
        "url": convo.get_absolute_url(),
    }


def mark_read(user, convo, upto_id):
    if not upto_id:
        return
    read, _ = ChatRead.objects.get_or_create(user=user, conversation=convo)
    if upto_id > read.last_read_id:
        read.last_read_id = upto_id
        read.save(update_fields=["last_read_id"])


def _get_convo(request, pk):
    convo = get_object_or_404(Conversation, pk=pk)
    if not convo.can_access(request.user):
        raise PermissionDenied
    return convo


def _sidebar(user, current=None):
    counts = unread_counts(user)
    channels = []
    for c in Conversation.objects.filter(kind=Conversation.KIND_CHANNEL).order_by("name"):
        channels.append({"c": c, "unread": counts.get(c.id, 0), "active": current and c.id == current.id})
    directs = []
    dm_with = {}
    for c in (
        Conversation.objects.filter(kind=Conversation.KIND_DIRECT, members=user)
        .prefetch_related("members")
        .order_by(F("last_message_at").desc(nulls_last=True))
    ):
        other = c.other_member(user)
        if other is None:
            continue
        dm_with[other.id] = c
        directs.append({"c": c, "other": other, "unread": counts.get(c.id, 0), "active": current and c.id == current.id})
    from .audrey import audrey
    aud = audrey()
    teammates = ([aud] if aud.id not in dm_with else []) + [
        u for u in User.objects.filter(is_active=True).exclude(pk=user.pk).order_by("first_name", "username")
        if u.id not in dm_with
    ]
    return {"channels": channels, "directs": directs, "teammates": teammates}


# ---------------------------------------------------------------- views

@login_required
@tab_required("chat")
def chat(request):
    """Open the conversation with the newest activity, or #general."""
    convo = (
        Conversation.visible_to(request.user)
        .filter(last_message_at__isnull=False)
        .order_by("-last_message_at")
        .first()
        or Conversation.objects.filter(kind=Conversation.KIND_CHANNEL).order_by("id").first()
    )
    if convo is None:
        convo = Conversation.objects.create(kind=Conversation.KIND_CHANNEL, name="general")
    return redirect(convo)


@login_required
@tab_required("chat")
def chat_room(request, pk):
    convo = _get_convo(request, pk)
    msgs = list(
        convo.messages.select_related("sender").order_by("-id")[:PAGE_SIZE]
    )[::-1]
    if msgs:
        mark_read(request.user, convo, msgs[-1].id)
    other = None if convo.is_channel else convo.other_member(request.user)
    return render(request, "crm/chat.html", {
        "convo": convo,
        "other": other,
        "chat_messages": [m.as_json(request.user) for m in msgs],
        "last_id": msgs[-1].id if msgs else 0,
        "can_add_channel": can(request.user, {ADMIN}),
        **_sidebar(request.user, convo),
    })


@login_required
@tab_required("chat")
def chat_dm(request, user_pk):
    other = get_object_or_404(User.objects.filter(Q(is_active=True) | Q(username="audrey")), pk=user_pk)
    if other == request.user:
        return redirect("chat")
    return redirect(Conversation.direct_between(request.user, other))


@login_required
@tab_required("chat")
@require_POST
def chat_send(request, pk):
    convo = _get_convo(request, pk)
    body = (request.POST.get("body") or "").strip()
    wants_json = request.headers.get("X-Chat") == "1"
    if not body:
        if wants_json:
            return JsonResponse({"error": "Type a message first."}, status=400)
        return redirect(convo)
    if len(body) > MAX_LEN:
        if wants_json:
            return JsonResponse({"error": f"Messages can be up to {MAX_LEN:,} characters."}, status=400)
        messages.error(request, f"Messages can be up to {MAX_LEN:,} characters.")
        return redirect(convo)
    msg = ChatMessage.objects.create(conversation=convo, sender=request.user, body=body)
    Conversation.objects.filter(pk=convo.pk).update(last_message_at=msg.created_at)
    mark_read(request.user, convo, msg.id)
    from .audrey import ask_audrey_later, wants_audrey
    if wants_audrey(convo, body, request.user):
        ask_audrey_later(convo, msg)
    if wants_json:
        return JsonResponse({"message": msg.as_json(request.user)})
    return redirect(convo)


@login_required
@tab_required("chat")
def chat_poll(request, pk):
    """New messages in this conversation since ?after=<id>, plus unread counts elsewhere."""
    convo = _get_convo(request, pk)
    try:
        after = int(request.GET.get("after", 0))
    except ValueError:
        after = 0
    new = list(convo.messages.filter(id__gt=after).select_related("sender").order_by("id")[:PAGE_SIZE])
    if new:
        mark_read(request.user, convo, new[-1].id)
    counts = unread_counts(request.user)
    return JsonResponse({
        "messages": [m.as_json(request.user) for m in new],
        "unread": {str(k): v for k, v in counts.items()},
        "total": sum(counts.values()),
    })


@login_required
@tab_required("chat")
@require_POST
def chat_channel_new(request):
    if not can(request.user, {ADMIN}):
        raise PermissionDenied
    name = slugify(request.POST.get("name", ""))[:80]
    if not name:
        messages.error(request, "Give the channel a name.")
        return redirect("chat")
    convo, created = Conversation.objects.get_or_create(
        kind=Conversation.KIND_CHANNEL, name=name,
        defaults={"description": (request.POST.get("description") or "").strip()[:200]},
    )
    if created:
        messages.success(request, f"Created #{name}.")
    return redirect(convo)
