from django import forms
from django.db import models
from django.http import JsonResponse
from django.urls import path
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .timezones import TZ_CHOICES, default_tz, reinterpret
from .models import Appointment, ChatMessage, Conversation, Client, Collection, Lead, LeadList, Note, Package, Sale, User


@admin.register(User)
class CrmUserAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "is_active", "last_login")
    list_filter = ("role", "is_active")
    fieldsets = UserAdmin.fieldsets + (("CRM role", {"fields": ("role",)}),)
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "first_name", "last_name", "role", "password1", "password2"),
            },
        ),
    )


@admin.register(Package)
class PackageAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "is_active", "sort_order")
    list_editable = ("price", "is_active", "sort_order")


@admin.register(LeadList)
class LeadListAdmin(admin.ModelAdmin):
    list_display = ("name", "uploaded_by", "created_at", "row_count", "skipped_count")


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone", "email", "stage", "consultant", "lead_list", "created_at")
    list_filter = ("stage", "lead_list", "consultant")
    search_fields = ("first_name", "last_name", "phone", "email", "company")


class AppointmentAdminForm(forms.ModelForm):
    """Appointment form: pick a lead list (or Existing clients), then search for the person."""

    lead_list = forms.ChoiceField(
        required=False,
        label="Find in",
        help_text="Pick a lead list, or Existing clients, then search below.",
    )
    client = forms.ModelChoiceField(
        queryset=Client.objects.all(),
        required=False,
        label="Client",
        help_text="Book with an existing client.",
    )

    timezone = forms.ChoiceField(
        choices=TZ_CHOICES,
        required=False,
        label="Time zone",
        help_text="The time above is in this zone. The calendar shows it in Arizona time.",
    )

    class Meta:
        model = Appointment
        fields = ["lead_list", "lead", "client", "starts_at", "timezone", "duration_minutes", "consultant", "set_by",
                  "followup_notes", "status"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["timezone"].initial = default_tz()
        self.fields["lead_list"].choices = (
            [("", "All leads"), ("clients", "Existing clients")]
            + [(str(l.pk), l.name) for l in LeadList.objects.all()]
        )
        if "lead" in self.fields:
            self.fields["lead"].required = False
            self.fields["lead"].queryset = Lead.objects.select_related("lead_list").order_by("last_name", "first_name")
        if "set_by" in self.fields:
            self.fields["set_by"].required = False
            self.fields["set_by"].help_text = "Left blank, it will be you."

    def clean(self):
        data = super().clean()
        if data.get("starts_at"):
            data["starts_at"] = reinterpret(data["starts_at"], data.get("timezone"))
            self.instance.starts_at = data["starts_at"]
        if not data.get("lead") and not data.get("client"):
            raise forms.ValidationError("Pick a lead or an existing client for this appointment.")
        return data


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    form = AppointmentAdminForm
    list_display = ("lead", "starts_at", "consultant", "status", "set_by")
    list_filter = ("status", "consultant")

    class Media:
        js = ("crm/appointment_admin.js",)

    def get_urls(self):
        extra = [
            path("people/", self.admin_site.admin_view(self.people_view), name="crm_appointment_people"),
        ]
        return extra + super().get_urls()

    def people_view(self, request):
        """JSON for the person picker: leads (optionally one list) or existing clients."""
        if not self.has_add_permission(request) and not self.has_change_permission(request):
            return JsonResponse({"error": "forbidden"}, status=403)
        which = request.GET.get("list", "")
        if which == "clients":
            people = [
                {"id": c.pk, "label": str(c), "detail": " · ".join(x for x in [c.company, c.phone] if x)}
                for c in Client.objects.order_by("last_name", "first_name")
            ]
            return JsonResponse({"kind": "client", "people": people})
        qs = Lead.objects.order_by("last_name", "first_name")
        if which.isdigit():
            qs = qs.filter(lead_list_id=int(which))
        people = [
            {"id": l.pk, "label": str(l), "detail": " · ".join(x for x in [l.company, l.phone, l.email] if x)}
            for l in qs.only("id", "first_name", "last_name", "phone", "email", "company")
        ]
        return JsonResponse({"kind": "lead", "people": people})

    def save_model(self, request, obj, form, change):
        client = form.cleaned_data.get("client")
        if client and not obj.lead_id:
            lead = client.lead
            if lead is None:
                lead = Lead.objects.create(
                    first_name=client.first_name, last_name=client.last_name, phone=client.phone,
                    email=client.email, company=client.company, consultant=client.consultant,
                    stage=Lead.STAGE_SOLD,
                )
                client.lead = lead
                client.save(update_fields=["lead"])
            obj.lead = lead
        if not obj.set_by_id:
            obj.set_by = request.user
        super().save_model(request, obj, form, change)


class ClientAdminForm(forms.ModelForm):
    """Client form with a lead-list picker that filters the lead dropdown."""

    lead_list = forms.ModelChoiceField(
        queryset=LeadList.objects.all(),
        required=False,
        empty_label="All lists",
        label="Lead list",
        help_text="Pick a list to only show the people on it.",
    )

    class Meta:
        model = Client
        fields = ["lead_list", "lead", "first_name", "last_name", "phone", "email", "company", "consultant"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "lead" in self.fields:
            # Only leads that aren't a client yet (plus this client's own lead when editing).
            qs = Lead.objects.filter(client__isnull=True)
            if self.instance and self.instance.lead_id:
                qs = Lead.objects.filter(models.Q(client__isnull=True) | models.Q(pk=self.instance.lead_id))
            self.fields["lead"].queryset = qs.select_related("lead_list").order_by("last_name", "first_name")
            self.fields["lead"].help_text = "Picking a lead fills in the contact details below. You can still edit them."
            if self.instance and self.instance.lead_id and self.instance.lead and self.instance.lead.lead_list_id:
                self.fields["lead_list"].initial = self.instance.lead.lead_list_id


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    form = ClientAdminForm
    list_display = ("full_name", "phone", "email", "company", "consultant", "created_at")
    search_fields = ("first_name", "last_name", "phone", "email", "company")

    class Media:
        js = ("crm/client_admin.js",)

    def get_urls(self):
        extra = [
            path(
                "lead-options/",
                self.admin_site.admin_view(self.lead_options_view),
                name="crm_client_lead_options",
            ),
        ]
        return extra + super().get_urls()

    def lead_options_view(self, request):
        """JSON list of leads (optionally for one list) with their contact details."""
        if not self.has_add_permission(request) and not self.has_change_permission(request):
            return JsonResponse({"error": "forbidden"}, status=403)
        qs = Lead.objects.filter(client__isnull=True)
        keep = request.GET.get("keep")
        if keep and keep.isdigit():
            qs = Lead.objects.filter(models.Q(client__isnull=True) | models.Q(pk=int(keep)))
        list_id = request.GET.get("list")
        if list_id and list_id.isdigit():
            qs = qs.filter(lead_list_id=int(list_id))
        qs = qs.order_by("last_name", "first_name")
        leads = [
            {
                "id": lead.pk,
                "label": str(lead),
                "first_name": lead.first_name,
                "last_name": lead.last_name,
                "phone": lead.phone,
                "email": lead.email,
                "company": lead.company,
            }
            for lead in qs.only("id", "first_name", "last_name", "phone", "email", "company")
        ]
        return JsonResponse({"leads": leads})


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("client", "package", "amount", "sold_by", "sold_at")


@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    list_display = ("client", "amount", "status", "collected_at", "collected_by")
    list_filter = ("status",)


@admin.register(Note)
class NoteAdmin(admin.ModelAdmin):
    list_display = ("created_at", "kind", "title", "author", "lead", "client")
    list_filter = ("kind",)
    search_fields = ("title", "body")


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("__str__", "kind", "description", "last_message_at")
    list_filter = ("kind",)
    filter_horizontal = ("members",)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("created_at", "conversation", "sender", "body")
    list_filter = ("conversation",)
    search_fields = ("body",)
