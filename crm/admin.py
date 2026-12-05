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


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone", "email", "company", "consultant", "created_at")
    search_fields = ("first_name", "last_name", "phone", "email", "company")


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
