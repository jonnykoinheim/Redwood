from django import forms
from django.db import models
from django.http import JsonResponse
from django.urls import path
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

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


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("lead", "starts_at", "consultant", "status", "set_by")
    list_filter = ("status", "consultant")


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
