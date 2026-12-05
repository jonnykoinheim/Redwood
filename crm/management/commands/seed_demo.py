"""Fill a local database with sample data so you can click around. Never run on the live server."""
import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from crm.models import Appointment, ChatMessage, Conversation, Client, Collection, Lead, LeadList, Note, Package, Sale, User

FIRST = "Ava Liam Mia Noah Zoe Ethan Isla Lucas Chloe Mason Leah Owen Ruby Caleb Nora Eli Jade Miles Ivy Leo".split()
LAST = "Carter Nguyen Brooks Patel Rivera Bennett Kim Foster Diaz Hayes Morgan Ellis Reyes Shaw Price Wells Ortiz Grant".split()


class Command(BaseCommand):
    help = "Create demo users (password: demo-pass-123) and sample prospects for local testing."

    def handle(self, **opts):
        def mk(username, first, last, role):
            u, _ = User.objects.get_or_create(username=username, defaults=dict(first_name=first, last_name=last, role=role))
            u.role = role
            u.is_staff = u.is_superuser = role == User.ROLE_ADMIN
            u.set_password("demo-pass-123")
            u.save()
            return u

        admin = mk("jonny", "Jonny", "", User.ROLE_ADMIN)
        fu = mk("followup", "Fran", "Follow-up", User.ROLE_FOLLOWUP)
        c1 = mk("consultant1", "Casey", "Consultant", User.ROLE_CONSULTANT)
        c2 = mk("consultant2", "Jordan", "Consultant", User.ROLE_CONSULTANT)
        pkgs = list(Package.objects.all())
        rnd = random.Random(7)
        ll = LeadList.objects.create(name="Demo list", uploaded_by=admin)
        leads = []
        for i in range(24):
            f, l = rnd.choice(FIRST), rnd.choice(LAST)
            leads.append(Lead.objects.create(first_name=f, last_name=l, phone=f"(555) {rnd.randint(200,999)}-{rnd.randint(1000,9999)}",
                                             email=f"{f.lower()}.{l.lower()}@example.com", lead_list=ll,
                                             extra={"Source": rnd.choice(["Webinar", "Facebook ad", "Referral"])}))
        ll.row_count = len(leads)
        ll.save()
        now = timezone.localtime().replace(minute=0, second=0, microsecond=0)
        for i, lead in enumerate(leads[:6]):
            lead.set_stage([Lead.STAGE_NOT_INTERESTED, Lead.STAGE_DISCONNECTED, Lead.STAGE_OTHER][i % 3], "Call back in spring" if i % 3 == 2 else "")
            lead.save()
            Note.objects.create(lead=lead, author=fu, kind=Note.KIND_OUTCOME, title=f"Marked {lead.get_stage_display()}")
        for i, lead in enumerate(leads[6:16]):
            cons = [c1, c2][i % 2]
            when = now + timedelta(days=i - 4, hours=(i % 4) - 1)
            a = Appointment.objects.create(lead=lead, starts_at=when, set_by=fu, consultant=cons,
                                           followup_notes="Interested in the beginner course. Prefers afternoons.")
            lead.set_stage(Lead.STAGE_APPOINTMENT)
            lead.consultant = cons
            lead.save()
            Note.objects.create(lead=lead, appointment=a, author=fu, kind=Note.KIND_APPOINTMENT,
                                title=f"Appointment set for {timezone.localtime(when):%a %b %d, %I:%M %p}", body=a.followup_notes)
            if i < 5:
                Note.objects.create(lead=lead, appointment=a, author=cons, kind=Note.KIND_CONSULT, title="Consultant call notes",
                                    body="Walked through the course levels. Wants to talk to their partner before committing.")
                a.status = Appointment.STATUS_HELD
                a.save()
                lead.set_stage(Lead.STAGE_WORKING)
                lead.save()
            if i < 2:
                pkg = pkgs[i % len(pkgs)] if pkgs else None
                amount = (pkg.price if pkg and pkg.price else Decimal("1500"))
                client = Client.objects.create(lead=lead, first_name=lead.first_name, last_name=lead.last_name,
                                               phone=lead.phone, email=lead.email, consultant=cons)
                Note.objects.filter(lead=lead).update(client=client)
                sale = Sale.objects.create(client=client, package=pkg, amount=amount, sold_by=cons)
                Collection.objects.create(sale=sale, client=client, amount=amount,
                                          status=Collection.STATUS_COLLECTED if i == 0 else Collection.STATUS_PENDING,
                                          collected_at=timezone.now() if i == 0 else None, collected_by=admin if i == 0 else None)
                lead.set_stage(Lead.STAGE_SOLD)
                lead.save()
                Note.objects.create(lead=lead, client=client, author=cons, kind=Note.KIND_SALE, title=f"Sale: ${amount:,.2f}")
        # A little team chat history.
        if not ChatMessage.objects.exists():
            general = Conversation.objects.filter(kind=Conversation.KIND_CHANNEL).order_by("id").first() or \
                Conversation.objects.create(kind=Conversation.KIND_CHANNEL, name="general")
            for author, body in [
                (admin, "Morning team! New lead list is up in New Leads."),
                (fu, "On it. I'll start calling after the 9am huddle."),
                (c1, "I have two openings this afternoon if anyone books a hot one."),
            ]:
                m = ChatMessage.objects.create(conversation=general, sender=author, body=body)
            general.last_message_at = m.created_at
            general.save(update_fields=["last_message_at"])
            dm = Conversation.direct_between(fu, c1)
            m = ChatMessage.objects.create(conversation=dm, sender=fu,
                                           body="Just booked you a 2:30 with a restaurant owner. Notes are on the calendar.")
            dm.last_message_at = m.created_at
            dm.save(update_fields=["last_message_at"])
        self.stdout.write(self.style.SUCCESS("Demo data ready. Sign in as jonny / followup / consultant1 with password demo-pass-123"))
