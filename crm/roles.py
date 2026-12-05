"""Which roles can see which tabs.

Change this one table to give a role more (or fewer) tabs.
"""
from functools import wraps

from django.core.exceptions import PermissionDenied

ADMIN, FOLLOWUP, CONSULTANT = "admin", "followup", "consultant"

TABS = [
    # (key, label, url name, icon, roles)
    ("dashboard", "Dashboard", "dashboard", "grid", {ADMIN, FOLLOWUP, CONSULTANT}),
    ("leads", "New Leads", "leads", "inbox", {ADMIN, FOLLOWUP}),
    ("calendar", "Company Calendar", "calendar", "calendar", {ADMIN, FOLLOWUP, CONSULTANT}),
    ("working", "Working", "working", "flame", {ADMIN, CONSULTANT}),
    ("clients", "Clients", "clients", "users", {ADMIN, CONSULTANT}),
    ("collections", "Collecting", "collections", "dollar", {ADMIN, CONSULTANT}),
    ("chat", "Team Chat", "chat", "message", {ADMIN, FOLLOWUP, CONSULTANT}),
]

# Extra abilities that are not whole tabs.
CAN_UPLOAD_LEADS = {ADMIN, FOLLOWUP}
CAN_ADD_CONSULT_NOTES = {ADMIN, CONSULTANT}


def user_tabs(user):
    role = user.effective_role
    return [t for t in TABS if role in t[4]]


def can(user, ability_roles):
    return user.is_authenticated and user.effective_role in ability_roles


def has_tab(user, key):
    return user.is_authenticated and any(t[0] == key for t in user_tabs(user))


def tab_required(key):
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not has_tab(request.user, key):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return deco
