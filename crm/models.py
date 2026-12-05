from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone


class User(AbstractUser):
    ROLE_ADMIN = "admin"
    ROLE_FOLLOWUP = "followup"
    ROLE_CONSULTANT = "consultant"
    ROLE_CHOICES = [
        (ROLE_ADMIN, "Admin"),
        (ROLE_FOLLOWUP, "Follow-up"),
        (ROLE_CONSULTANT, "AI Consultant"),
    ]
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_FOLLOWUP)

    def save(self, *args, **kwargs):
        # Admins get full access to the Team & packages screens.
        if self.role == self.ROLE_ADMIN:
            self.is_staff = self.is_superuser = True
        super().save(*args, **kwargs)

    @property
    def effective_role(self):
        return self.ROLE_ADMIN if self.is_superuser else self.role

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def initials(self):
        name = self.display_name
        parts = [p for p in name.replace(".", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or name[:2].upper()


class Package(models.Model):
    """A course or service package. Edit names and prices in the admin."""

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return f"{self.name} (${self.price:,.2f})" if self.price else self.name


class LeadList(models.Model):
    """One uploaded prospect list."""

    name = models.CharField(max_length=200)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    row_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class Lead(models.Model):
    STAGE_NEW = "new"
    STAGE_NOT_INTERESTED = "not_interested"
    STAGE_DISCONNECTED = "disconnected"
    STAGE_OTHER = "other"
    STAGE_APPOINTMENT = "appointment"
    STAGE_WORKING = "working"
    STAGE_SOLD = "sold"
    STAGE_LOST = "lost"
    STAGE_CHOICES = [
        (STAGE_NEW, "New"),
        (STAGE_NOT_INTERESTED, "Not Interested"),
        (STAGE_DISCONNECTED, "Disconnected"),
        (STAGE_OTHER, "Other Reason"),
        (STAGE_APPOINTMENT, "Appointment Set"),
        (STAGE_WORKING, "Working"),
        (STAGE_SOLD, "Sold"),
        (STAGE_LOST, "Lost"),
    ]
    CLOSED_OUT_STAGES = [STAGE_NOT_INTERESTED, STAGE_DISCONNECTED, STAGE_OTHER]

    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=40, blank=True, db_index=True)
    email = models.EmailField(blank=True)
    company = models.CharField(max_length=200, blank=True)
    extra = models.JSONField(default=dict, blank=True, help_text="Other columns from the uploaded list")
    lead_list = models.ForeignKey(LeadList, null=True, blank=True, on_delete=models.SET_NULL, related_name="leads")
    stage = models.CharField(max_length=20, choices=STAGE_CHOICES, default=STAGE_NEW, db_index=True)
    outcome_reason = models.CharField(max_length=255, blank=True)
    consultant = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="working_leads"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    stage_changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        name = f"{self.first_name} {self.last_name}".strip()
        return name or self.company or self.phone or f"Lead #{self.pk}"

    def set_stage(self, stage, reason=""):
        self.stage = stage
        self.outcome_reason = reason
        self.stage_changed_at = timezone.now()

    def get_absolute_url(self):
        return reverse("lead_detail", args=[self.pk])

    @property
    def next_appointment(self):
        return self.appointments.filter(status=Appointment.STATUS_SCHEDULED).order_by("starts_at").first()


class Appointment(models.Model):
    STATUS_SCHEDULED = "scheduled"
    STATUS_HELD = "held"
    STATUS_CANCELED = "canceled"
    STATUS_CHOICES = [
        (STATUS_SCHEDULED, "Scheduled"),
        (STATUS_HELD, "Notes logged"),
        (STATUS_CANCELED, "Canceled"),
    ]

    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="appointments")
    starts_at = models.DateTimeField(db_index=True)
    duration_minutes = models.PositiveIntegerField(default=30)
    set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="appointments_set"
    )
    consultant = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="appointments"
    )
    followup_notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_SCHEDULED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_at"]

    def __str__(self):
        return f"{self.lead} @ {timezone.localtime(self.starts_at):%b %d %I:%M %p}"

    def get_absolute_url(self):
        return reverse("appointment_detail", args=[self.pk])


class Client(models.Model):
    lead = models.OneToOneField(Lead, null=True, blank=True, on_delete=models.SET_NULL, related_name="client")
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    company = models.CharField(max_length=200, blank=True)
    consultant = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip() or self.company or f"Client #{self.pk}"

    def get_absolute_url(self):
        return reverse("client_detail", args=[self.pk])

    @property
    def total_sold(self):
        return self.sales.aggregate(t=Sum("amount"))["t"] or Decimal("0")

    @property
    def total_collected(self):
        return self.collections.filter(status=Collection.STATUS_COLLECTED).aggregate(t=Sum("amount"))["t"] or Decimal("0")

    @property
    def total_outstanding(self):
        return self.collections.filter(status=Collection.STATUS_PENDING).aggregate(t=Sum("amount"))["t"] or Decimal("0")


class Sale(models.Model):
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="sales")
    package = models.ForeignKey(Package, null=True, blank=True, on_delete=models.SET_NULL)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    sold_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    sold_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-sold_at"]

    def __str__(self):
        return f"{self.client} ${self.amount:,.2f}"


class Collection(models.Model):
    STATUS_PENDING = "pending"
    STATUS_COLLECTED = "collected"
    STATUS_CHOICES = [(STATUS_PENDING, "To collect"), (STATUS_COLLECTED, "Collected")]

    sale = models.OneToOneField(Sale, on_delete=models.CASCADE, related_name="collection")
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="collections")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    collected_at = models.DateTimeField(null=True, blank=True)
    collected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.client} ${self.amount:,.2f} ({self.get_status_display()})"


class Note(models.Model):
    """Every event and note in a prospect's or client's history.

    Each change in the app writes one of these, which also drives the
    live-update signal everyone's browser polls.
    """

    KIND_OUTCOME = "outcome"
    KIND_APPOINTMENT = "appointment"
    KIND_CONSULT = "consult"
    KIND_NOTE = "note"
    KIND_SALE = "sale"
    KIND_COLLECTION = "collection"
    KIND_SYSTEM = "system"
    KIND_CHOICES = [
        (KIND_OUTCOME, "Call outcome"),
        (KIND_APPOINTMENT, "Appointment"),
        (KIND_CONSULT, "Consultant call notes"),
        (KIND_NOTE, "Note"),
        (KIND_SALE, "Sale"),
        (KIND_COLLECTION, "Collection"),
        (KIND_SYSTEM, "System"),
    ]

    lead = models.ForeignKey(Lead, null=True, blank=True, on_delete=models.CASCADE, related_name="notes")
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.CASCADE, related_name="notes")
    appointment = models.ForeignKey(
        Appointment, null=True, blank=True, on_delete=models.SET_NULL, related_name="notes"
    )
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_NOTE)
    title = models.CharField(max_length=200, blank=True)
    body = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.title or self.body[:60]


# ---------------------------------------------------------------- team chat

class Conversation(models.Model):
    """A chat thread: either an open team channel or a direct message between two people."""

    KIND_CHANNEL = "channel"
    KIND_DIRECT = "direct"
    KIND_CHOICES = [(KIND_CHANNEL, "Team channel"), (KIND_DIRECT, "Direct message")]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_CHANNEL)
    name = models.CharField(max_length=80, blank=True, help_text="Channel name, e.g. general. Leave blank for direct messages.")
    description = models.CharField(max_length=200, blank=True)
    # Only used for direct messages; channels are open to every active user.
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="conversations")
    # "lowid:highid" for direct messages so each pair has exactly one thread.
    direct_key = models.CharField(max_length=50, unique=True, null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["kind", "name"]

    def __str__(self):
        if self.kind == self.KIND_CHANNEL:
            return f"#{self.name}"
        return "DM: " + ", ".join(u.display_name for u in self.members.all())

    def get_absolute_url(self):
        return reverse("chat_room", args=[self.pk])

    @property
    def is_channel(self):
        return self.kind == self.KIND_CHANNEL

    def can_access(self, user):
        if not user.is_authenticated or not user.is_active:
            return False
        return self.is_channel or self.members.filter(pk=user.pk).exists()

    def other_member(self, user):
        return self.members.exclude(pk=user.pk).first()

    @classmethod
    def direct_between(cls, a, b):
        lo, hi = sorted([a.pk, b.pk])
        convo, created = cls.objects.get_or_create(direct_key=f"{lo}:{hi}", defaults={"kind": cls.KIND_DIRECT})
        if created:
            convo.members.add(a, b)
        return convo

    @classmethod
    def visible_to(cls, user):
        return cls.objects.filter(models.Q(kind=cls.KIND_CHANNEL) | models.Q(members=user)).distinct()


class ChatMessage(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="chat_messages")
    body = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.body[:60]

    def as_json(self, viewer):
        local = timezone.localtime(self.created_at)
        return {
            "id": self.id,
            "sender": self.sender.display_name if self.sender else "Former user",
            "initials": self.sender.initials if self.sender else "?",
            "mine": self.sender_id == viewer.pk,
            "body": self.body,
            "time": local.strftime("%-I:%M %p"),
            "date": local.strftime("%A, %B %-d"),
        }


class ChatRead(models.Model):
    """How far each person has read in each conversation (drives unread badges)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_reads")
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="reads")
    last_read_id = models.PositiveBigIntegerField(default=0)

    class Meta:
        unique_together = [("user", "conversation")]
