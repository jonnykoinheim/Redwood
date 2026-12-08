from django.urls import path

from . import api, audrey, chat, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("api/pulse/", views.pulse, name="pulse"),
    path("api/summary/", api.summary, name="api_summary"),
    path("api/busy/", api.busy, name="api_busy"),
    path("api/book/", api.book, name="api_book"),
    path("api/calendar/", api.appointments, name="api_calendar"),
    path("api/reschedule/", api.reschedule, name="api_reschedule"),
    path("api/audrey/post/", audrey.post, name="api_audrey_post"),
    path("api/appointments/", audrey.appointments, name="api_appointments"),
    path("leads/", views.leads, name="leads"),
    path("leads/upload/", views.leads_upload, name="leads_upload"),
    path("leads/<int:pk>/", views.lead_detail, name="lead_detail"),
    path("leads/<int:pk>/outcome/", views.lead_outcome, name="lead_outcome"),
    path("leads/<int:pk>/sale/", views.mark_sale, name="mark_sale"),
    path("calendar/", views.calendar_view, name="calendar"),
    path("appointments/<int:pk>/", views.appointment_detail, name="appointment_detail"),
    path("working/", views.working, name="working"),
    path("clients/", views.clients, name="clients"),
    path("clients/<int:pk>/", views.client_detail, name="client_detail"),
    path("collecting/", views.collections, name="collections"),
    path("collecting/<int:pk>/", views.collection_update, name="collection_update"),
    path("chat/", chat.chat, name="chat"),
    path("chat/new-channel/", chat.chat_channel_new, name="chat_channel_new"),
    path("chat/with/<int:user_pk>/", chat.chat_dm, name="chat_dm"),
    path("chat/<int:pk>/", chat.chat_room, name="chat_room"),
    path("chat/<int:pk>/send/", chat.chat_send, name="chat_send"),
    path("chat/<int:pk>/poll/", chat.chat_poll, name="chat_poll"),
]
