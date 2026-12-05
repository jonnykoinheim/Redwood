import getpass

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.password_validation import validate_password

from crm.models import User


class Command(BaseCommand):
    help = "Create (or reset) a CRM login. Example: python manage.py create_crm_user sarah --role followup --name 'Sarah Lee'"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--role", choices=[r[0] for r in User.ROLE_CHOICES], required=True)
        parser.add_argument("--name", default="", help="Full name shown in the app")
        parser.add_argument("--password", help="Leave out to be prompted (recommended)")

    def handle(self, username, role, name, password, **opts):
        if not password:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password again: "):
                raise CommandError("Passwords didn't match.")
        user = User.objects.filter(username=username).first() or User(username=username)
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages))
        first, _, last = name.partition(" ")
        if name:
            user.first_name, user.last_name = first, last
        user.role = role
        user.is_active = True
        user.is_staff = user.is_superuser = role == User.ROLE_ADMIN
        user.set_password(password)
        created = user.pk is None
        user.save()
        self.stdout.write(self.style.SUCCESS(f"{'Created' if created else 'Updated'} {username} ({user.get_role_display()})."))
