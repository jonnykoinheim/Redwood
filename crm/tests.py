from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Appointment, Client, Collection, Lead, Note, Package, User


class WorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x-pass-12345", role=User.ROLE_ADMIN, is_staff=True)
        self.fu = User.objects.create_user("fu", password="x-pass-12345", role=User.ROLE_FOLLOWUP)
        self.cons = User.objects.create_user("cons", password="x-pass-12345", role=User.ROLE_CONSULTANT)

    def login(self, user):
        self.client.force_login(user)

    def test_full_pipeline(self):
        # 1. Follow-up uploads a list
        self.login(self.fu)
        csv = b"Name,Phone Number,Email,Source\nJane Doe,555-123-4567,jane@x.com,Webinar\nBob Smith,(555) 222-3333,bad-email,Ad\n,,,\n"
        r = self.client.post(reverse("leads_upload"), {"name": "Dec list", "skip_duplicates": "on",
                                                       "file": SimpleUploadedFile("list.csv", csv)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Lead.objects.count(), 2)
        jane = Lead.objects.get(first_name="Jane")
        self.assertEqual(jane.phone, "(555) 123-4567")
        self.assertEqual(jane.extra, {"Source": "Webinar"})
        bob = Lead.objects.get(first_name="Bob")
        self.assertEqual(bob.email, "")

        # duplicate upload is skipped
        self.client.post(reverse("leads_upload"), {"skip_duplicates": "on", "file": SimpleUploadedFile("again.csv", csv)})
        self.assertEqual(Lead.objects.count(), 2)

        # 2. Outcomes
        self.client.post(reverse("lead_outcome", args=[bob.pk]), {"outcome": "disconnected"})
        bob.refresh_from_db()
        self.assertEqual(bob.stage, Lead.STAGE_DISCONNECTED)

        r = self.client.post(reverse("lead_outcome", args=[jane.pk]), {
            "outcome": "appointment", "date": "2026-12-10", "time": "14:30",
            "consultant": str(self.cons.pk), "notes": "Wants the pro course",
        })
        jane.refresh_from_db()
        self.assertEqual(jane.stage, Lead.STAGE_APPOINTMENT)
        appt = Appointment.objects.get(lead=jane)
        self.assertEqual(appt.consultant, self.cons)

        # 3. Everyone sees it on the calendar
        r = self.client.get(reverse("calendar") + "?y=2026&m=12")
        self.assertContains(r, "Jane Doe")
        # follow-up can't see Working
        self.assertEqual(self.client.get(reverse("working")).status_code, 403)

        # 4. Consultant leaves notes -> Working
        self.login(self.cons)
        self.client.post(reverse("appointment_detail", args=[appt.pk]), {"action": "note", "body": "Great call"})
        jane.refresh_from_db()
        self.assertEqual(jane.stage, Lead.STAGE_WORKING)
        self.assertContains(self.client.get(reverse("working")), "Jane Doe")

        # 5. Mark sale
        pkg = Package.objects.first()
        r = self.client.post(reverse("mark_sale", args=[jane.pk]), {"package": pkg.pk, "amount": "$2,500.00", "notes": "2 payments"})
        client = Client.objects.get(lead=jane)
        self.assertRedirects(r, client.get_absolute_url())
        jane.refresh_from_db()
        self.assertEqual(jane.stage, Lead.STAGE_SOLD)
        col = Collection.objects.get(client=client)
        self.assertEqual(col.amount, Decimal("2500.00"))

        # 6. Searchable clients
        self.assertContains(self.client.get(reverse("clients") + "?q=jane"), "Jane Doe")
        self.assertContains(self.client.get(reverse("clients") + "?q=4567"), "Jane Doe")
        self.assertNotContains(self.client.get(reverse("clients") + "?q=zzz"), "Jane Doe")

        # 7. Collecting
        self.assertContains(self.client.get(reverse("collections")), "2,500.00")
        self.client.post(reverse("collection_update", args=[col.pk]), {"action": "notes", "notes": "Paying Friday"})
        self.client.post(reverse("collection_update", args=[col.pk]), {"action": "collect", "notes": "Paid by card"})
        col.refresh_from_db()
        self.assertEqual(col.status, Collection.STATUS_COLLECTED)
        self.assertEqual(col.collected_by, self.cons)

        # 8. History stays in client file
        r = self.client.get(client.get_absolute_url())
        for text in ["Appointment set", "Great call", "Sale: $2,500.00", "Collected $2,500.00", "Paying Friday"]:
            self.assertContains(r, text)

        # every page renders for every role
        for user in (self.admin, self.fu, self.cons):
            self.login(user)
            for name in ("dashboard", "leads", "calendar", "working", "clients", "collections"):
                code = self.client.get(reverse(name)).status_code
                self.assertIn(code, (200, 403), (user.username, name))
            self.assertEqual(self.client.get(reverse("pulse")).status_code, 200)
        self.login(self.admin)
        for url in (jane.get_absolute_url(), appt.get_absolute_url(), client.get_absolute_url()):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Note.objects.filter(client=client, kind=Note.KIND_OUTCOME).count() == 0)

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(self.client.get(reverse("pulse")).status_code, 302)

    def test_xlsx_upload(self):
        from io import BytesIO
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["First Name", "Last Name", "Cell", "Company"])
        ws.append(["Ann", "Lee", 15551234567, "Acme"])
        buf = BytesIO()
        wb.save(buf)
        self.login(self.admin)
        self.client.post(reverse("leads_upload"), {"file": SimpleUploadedFile("l.xlsx", buf.getvalue())})
        lead = Lead.objects.get()
        self.assertEqual((lead.full_name, lead.phone, lead.company), ("Ann Lee", "(555) 123-4567", "Acme"))


class ChatTests(TestCase):
    def setUp(self):
        from .models import Conversation
        self.Conversation = Conversation
        self.admin = User.objects.create_user("boss", password="x-pass-12345", role=User.ROLE_ADMIN, first_name="Jo", last_name="Boss")
        self.fu = User.objects.create_user("fu", password="x-pass-12345", role=User.ROLE_FOLLOWUP, first_name="Fran")
        self.cons = User.objects.create_user("cons", password="x-pass-12345", role=User.ROLE_CONSULTANT, first_name="Cole")

    def test_general_channel_and_unread(self):
        general = self.Conversation.objects.get(kind="channel", name="general")
        self.client.force_login(self.fu)
        r = self.client.get(reverse("chat"))
        self.assertRedirects(r, general.get_absolute_url())
        r = self.client.post(reverse("chat_send", args=[general.pk]), {"body": "Hi <b>team</b>"}, HTTP_X_CHAT="1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["message"]["body"], "Hi <b>team</b>")
        # The sender has nothing unread; the others see a badge and a pop-up.
        self.assertEqual(self.client.get(reverse("pulse")).json()["chat"], 0)
        self.client.force_login(self.cons)
        data = self.client.get(reverse("pulse")).json()
        self.assertEqual(data["chat"], 1)
        self.assertEqual(data["chat_latest"]["sender"], "Fran")
        r = self.client.get(reverse("dashboard"))
        self.assertContains(r, 'data-tab="chat"')
        # Opening the room marks it read, and the message is escaped in the page.
        r = self.client.get(general.get_absolute_url())
        self.assertContains(r, "Hi \\u003Cb\\u003Eteam\\u003C/b\\u003E")
        self.assertNotContains(r, "Hi <b>team</b>")
        self.assertEqual(self.client.get(reverse("pulse")).json()["chat"], 0)
        # Polling returns only newer messages.
        first_id = general.messages.get().id
        self.client.force_login(self.admin)
        self.client.post(reverse("chat_send", args=[general.pk]), {"body": "Welcome"})
        self.client.force_login(self.cons)
        data = self.client.get(reverse("chat_poll", args=[general.pk]) + f"?after={first_id}").json()
        self.assertEqual([m["body"] for m in data["messages"]], ["Welcome"])
        self.assertEqual(data["total"], 0)

    def test_direct_messages_are_private(self):
        self.client.force_login(self.fu)
        r = self.client.get(reverse("chat_dm", args=[self.cons.pk]))
        dm = self.Conversation.objects.get(kind="direct")
        self.assertRedirects(r, dm.get_absolute_url())
        # Same pair -> same conversation, from either side.
        self.client.force_login(self.cons)
        self.client.get(reverse("chat_dm", args=[self.fu.pk]))
        self.assertEqual(self.Conversation.objects.filter(kind="direct").count(), 1)
        self.client.post(reverse("chat_send", args=[dm.pk]), {"body": "Can you call Jane back?"})
        self.client.force_login(self.fu)
        self.assertEqual(self.client.get(reverse("pulse")).json()["chat"], 1)
        self.assertContains(self.client.get(dm.get_absolute_url()), "Can you call Jane back?")
        # Admin (not a member) cannot read or post in someone else's DM.
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(dm.get_absolute_url()).status_code, 403)
        self.assertEqual(self.client.get(reverse("chat_poll", args=[dm.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("chat_send", args=[dm.pk]), {"body": "x"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("pulse")).json()["chat"], 0)

    def test_channels_admin_only_and_validation(self):
        self.client.force_login(self.fu)
        self.assertEqual(self.client.post(reverse("chat_channel_new"), {"name": "sales"}).status_code, 403)
        general = self.Conversation.objects.get(name="general")
        r = self.client.post(reverse("chat_send", args=[general.pk]), {"body": "   "}, HTTP_X_CHAT="1")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(reverse("chat_send", args=[general.pk]), {"body": "x" * 4001}, HTTP_X_CHAT="1")
        self.assertEqual(r.status_code, 400)
        self.client.force_login(self.admin)
        r = self.client.post(reverse("chat_channel_new"), {"name": "Funding Team", "description": "Deals"})
        ch = self.Conversation.objects.get(name="funding-team")
        self.assertRedirects(r, ch.get_absolute_url())
        self.client.force_login(self.cons)
        self.assertEqual(self.client.get(ch.get_absolute_url()).status_code, 200)

    def test_chat_requires_login(self):
        self.assertEqual(self.client.get(reverse("chat")).status_code, 302)


class ClientAdminLeadPickerTests(TestCase):
    def setUp(self):
        from .models import LeadList

        self.admin = User.objects.create_superuser("boss", "boss@example.com", "pw-12345")
        self.client.force_login(self.admin)
        self.list_a = LeadList.objects.create(name="List A")
        self.list_b = LeadList.objects.create(name="List B")
        self.ann = Lead.objects.create(first_name="Ann", last_name="Able", phone="555-0101",
                                       email="ann@example.com", company="Acme", lead_list=self.list_a)
        self.bob = Lead.objects.create(first_name="Bob", last_name="Baker", phone="555-0202",
                                       lead_list=self.list_b)
        self.taken = Lead.objects.create(first_name="Cy", last_name="Client", lead_list=self.list_a)
        Client.objects.create(lead=self.taken, first_name="Cy", last_name="Client")

    def test_add_page_has_list_picker(self):
        r = self.client.get("/admin/crm/client/add/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="lead_list"')
        self.assertContains(r, "client_admin.js")

    def test_options_filter_by_list_and_include_details(self):
        r = self.client.get("/admin/crm/client/lead-options/", {"list": self.list_a.pk})
        leads = r.json()["leads"]
        self.assertEqual([l["id"] for l in leads], [self.ann.pk])  # Bob is on list B, Cy is already a client
        self.assertEqual(leads[0]["phone"], "555-0101")
        self.assertEqual(leads[0]["company"], "Acme")
        all_ids = {l["id"] for l in self.client.get("/admin/crm/client/lead-options/").json()["leads"]}
        self.assertEqual(all_ids, {self.ann.pk, self.bob.pk})

    def test_options_need_login(self):
        self.client.logout()
        r = self.client.get("/admin/crm/client/lead-options/")
        self.assertNotEqual(r.status_code, 200)

    def test_save_client_from_lead(self):
        r = self.client.post("/admin/crm/client/add/", {
            "lead_list": self.list_a.pk, "lead": self.ann.pk, "first_name": "Ann", "last_name": "Able",
            "phone": "555-0101", "email": "ann@example.com", "company": "Acme", "consultant": "",
        })
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Client.objects.filter(lead=self.ann, phone="555-0101").exists())


class CommandCenterFeedTests(TestCase):
    KEY = "test-key-0123456789abcdefghij"

    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import LeadList
        lst = LeadList.objects.create(name="ITX")
        self.lead = Lead.objects.create(first_name="Pat", last_name="Lee", phone="555", lead_list=lst)
        Lead.objects.create(first_name="New", lead_list=lst)
        Appointment.objects.create(lead=self.lead, starts_at=timezone.now() + timedelta(hours=1))

    def test_off_without_key_setting(self):
        import os
        os.environ.pop("COMMAND_CENTER_KEY", None)
        self.assertEqual(self.client.get("/api/summary/").status_code, 503)

    def test_wrong_key_refused(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"COMMAND_CENTER_KEY": self.KEY}):
            self.assertEqual(self.client.get("/api/summary/").status_code, 401)
            self.assertEqual(self.client.get("/api/summary/", HTTP_X_COMMAND_KEY="nope").status_code, 401)

    def test_summary_with_key(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"COMMAND_CENTER_KEY": self.KEY}):
            r = self.client.get("/api/summary/", HTTP_X_COMMAND_KEY=self.KEY)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["kpis"]["new_leads"], 2)
        self.assertEqual(d["kpis"]["appointments_week"], 1)
        self.assertEqual(d["upcoming"][0]["name"], "Pat Lee")
        self.assertEqual(d["lists"][0], {"name": "ITX", "total": 2, "new": 2})


class AppointmentAdminPickerTests(TestCase):
    def setUp(self):
        from .models import LeadList
        self.admin = User.objects.create_superuser("boss2", "b2@example.com", "pw-12345")
        self.client.force_login(self.admin)
        self.lst = LeadList.objects.create(name="List A")
        self.ann = Lead.objects.create(first_name="Ann", last_name="Able", phone="555-0101", lead_list=self.lst)
        self.solo = Client.objects.create(first_name="Sol", last_name="Owner", phone="555-0909", company="Solo LLC")

    def test_people_lists_and_clients(self):
        r = self.client.get("/admin/crm/appointment/people/", {"list": self.lst.pk}).json()
        self.assertEqual(r["kind"], "lead")
        self.assertEqual([p["id"] for p in r["people"]], [self.ann.pk])
        r = self.client.get("/admin/crm/appointment/people/", {"list": "clients"}).json()
        self.assertEqual(r["kind"], "client")
        self.assertIn("Solo LLC", r["people"][0]["detail"])

    def test_add_page(self):
        r = self.client.get("/admin/crm/appointment/add/")
        self.assertContains(r, 'name="lead_list"')
        self.assertContains(r, "appointment_admin.js")

    def _post(self, **extra):
        data = {"lead_list": "", "starts_at_0": "2030-01-02", "starts_at_1": "09:00:00",
                "duration_minutes": "30", "consultant": "", "set_by": "", "followup_notes": "", "status": "scheduled"}
        data.update(extra)
        return self.client.post("/admin/crm/appointment/add/", data)

    def test_book_with_lead(self):
        r = self._post(lead=self.ann.pk)
        self.assertEqual(r.status_code, 302)
        appt = Appointment.objects.get(lead=self.ann)
        self.assertEqual(appt.set_by, self.admin)

    def test_book_with_client_without_lead(self):
        r = self._post(lead_list="clients", client=self.solo.pk)
        self.assertEqual(r.status_code, 302)
        self.solo.refresh_from_db()
        self.assertIsNotNone(self.solo.lead)
        self.assertEqual(self.solo.lead.phone, "555-0909")
        self.assertTrue(Appointment.objects.filter(lead=self.solo.lead).exists())

    def test_needs_someone(self):
        r = self._post()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Pick a lead or an existing client")


class TimeZoneBookingTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("tzboss", "tz@example.com", "pw-12345")
        self.client.force_login(self.admin)
        self.lead = Lead.objects.create(first_name="Eve", last_name="East", phone="555-1212")

    def _local(self, appt):
        from django.utils import timezone
        return timezone.localtime(appt.starts_at).strftime("%H:%M")

    def test_lead_booking_in_eastern(self):
        r = self.client.post(reverse("lead_outcome", args=[self.lead.pk]), {
            "outcome": "appointment", "date": "2030-12-10", "time": "10:00", "tz": "America/New_York", "duration": "30"})
        self.assertEqual(r.status_code, 302)
        appt = Appointment.objects.get(lead=self.lead)
        self.assertEqual(self._local(appt), "08:00")  # 10 AM Eastern is 8 AM in Arizona in December
        self.assertIn("10:00 AM Eastern", Note.objects.filter(appointment=appt).first().title)

    def test_default_is_arizona(self):
        self.client.post(reverse("lead_outcome", args=[self.lead.pk]), {
            "outcome": "appointment", "date": "2030-12-10", "time": "10:00", "duration": "30"})
        self.assertEqual(self._local(Appointment.objects.get(lead=self.lead)), "10:00")

    def test_admin_booking_in_pacific(self):
        r = self.client.post("/admin/crm/appointment/add/", {
            "lead_list": "", "lead": self.lead.pk, "starts_at_0": "2030-12-10", "starts_at_1": "09:00:00",
            "timezone": "America/Los_Angeles", "duration_minutes": "30", "consultant": "", "set_by": "",
            "followup_notes": "", "status": "scheduled"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self._local(Appointment.objects.get(lead=self.lead)), "10:00")  # 9 AM Pacific = 10 AM Arizona

    def test_forms_show_dropdown(self):
        self.assertContains(self.client.get(reverse("leads")), 'name="tz"')
        self.assertContains(self.client.get("/admin/crm/appointment/add/"), 'name="timezone"')


class AudreyBookingTests(TestCase):
    KEY = "test-key-0123456789abcdefghij"

    def setUp(self):
        from unittest import mock
        self.env = mock.patch.dict("os.environ", {"COMMAND_CENTER_KEY": self.KEY})
        self.env.start()
        self.addCleanup(self.env.stop)

    def post(self, data):
        import json
        return self.client.post("/api/book/", json.dumps(data), content_type="application/json", HTTP_X_COMMAND_KEY=self.KEY)

    def test_key(self):
        self.assertEqual(self.client.post("/api/book/", "{}", content_type="application/json").status_code, 401)
        self.assertEqual(self.client.get("/api/busy/").status_code, 401)

    def test_books_existing_lead_by_phone(self):
        lead = Lead.objects.create(first_name="Nat", last_name="Lee", phone="(602) 555-0101")
        r = self.post({"name": "Natalie Lee", "phone": "+16025550101", "when": "2030-12-10T10:00", "tz": "America/Phoenix"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["new_lead"])
        appt = Appointment.objects.get(lead=lead)
        self.assertEqual(appt.set_by.username, "audrey")
        lead.refresh_from_db()
        self.assertEqual(lead.stage, Lead.STAGE_APPOINTMENT)
        self.assertTrue(Note.objects.filter(appointment=appt, title__startswith="Audrey booked").exists())

    def test_new_person_becomes_lead_and_clash_refused(self):
        r = self.post({"name": "Sam New", "phone": "4805550199", "when": "2030-12-10T13:00", "tz": "America/New_York"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["new_lead"])
        self.assertEqual(Lead.objects.get(pk=r.json()["lead"]).lead_list.name, "Booked by Audrey")
        self.assertIn("T11:00", r.json()["when"])  # 1 PM Eastern = 11 AM Arizona
        r2 = self.post({"name": "Other", "phone": "4805550100", "when": "2030-12-10T11:15", "tz": "America/Phoenix"})
        self.assertEqual(r2.status_code, 409)
        busy = self.client.get("/api/busy/?days=60", HTTP_X_COMMAND_KEY=self.KEY).json()
        self.assertEqual(busy["busy"], [])  # 2030 is beyond 60 days

    def test_existing_client_without_lead(self):
        c = Client.objects.create(first_name="Sol", last_name="Owner", phone="602-555-0909")
        r = self.post({"name": "Sol", "phone": "6025550909", "when": "2030-12-11T09:00"})
        self.assertEqual(r.status_code, 200)
        c.refresh_from_db()
        self.assertEqual(c.lead_id, r.json()["lead"])


class AudreyTeamChatTests(TestCase):
    KEY = "test-key-0123456789abcdefghij"

    def setUp(self):
        from unittest import mock
        from .models import Conversation
        self.mock = mock
        self.env = mock.patch.dict("os.environ", {"COMMAND_CENTER_KEY": self.KEY, "AUDREY_SYNC": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.luke = User.objects.create_user("luke", password="x-pass-12345", role=User.ROLE_CONSULTANT, first_name="Luke")
        self.client.force_login(self.luke)
        self.Conversation = Conversation

    def _fake_reply(self, text):
        import io, json
        resp = self.mock.MagicMock()
        resp.__enter__.return_value = io.BytesIO(json.dumps({"reply": text}).encode())
        return self.mock.patch("crm.audrey.urllib.request.urlopen", return_value=resp)

    def test_dm_audrey_gets_reply_with_my_appointments(self):
        from datetime import timedelta
        from django.utils import timezone
        from .audrey import audrey
        lead = Lead.objects.create(first_name="Pat", last_name="Kim", phone="555")
        Appointment.objects.create(lead=lead, consultant=self.luke, starts_at=timezone.now() + timedelta(hours=3))
        r = self.client.get(reverse("chat_dm", args=[audrey().pk]))
        convo = self.Conversation.objects.get(kind="direct", members=self.luke)
        with self._fake_reply("You have one: Pat Kim.") as up:
            self.client.post(reverse("chat_send", args=[convo.pk]), {"body": "Do I have any appointments today?"}, HTTP_X_CHAT="1")
        import json
        sent = json.loads(up.call_args.args[0].data)
        self.assertEqual(sent["user"]["username"], "luke")
        self.assertEqual(sent["appointments"][0]["client"], "Pat Kim")
        self.assertEqual(convo.messages.last().body, "You have one: Pat Kim.")
        self.assertEqual(convo.messages.last().sender.username, "audrey")

    def test_channel_needs_mention(self):
        general = self.Conversation.objects.get(kind="channel", name="general")
        with self._fake_reply("Hi!") as up:
            self.client.post(reverse("chat_send", args=[general.pk]), {"body": "hello team"}, HTTP_X_CHAT="1")
            self.assertFalse(up.called)
            self.client.post(reverse("chat_send", args=[general.pk]), {"body": "@Audrey any openings?"}, HTTP_X_CHAT="1")
            self.assertTrue(up.called)

    def test_post_and_appointments_endpoints(self):
        import json
        general = self.Conversation.objects.get(kind="channel", name="general")
        r = self.client.post("/api/audrey/post/", json.dumps({"conversation_id": general.pk, "body": "Approved!"}),
                             content_type="application/json", HTTP_X_COMMAND_KEY=self.KEY)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(general.messages.last().body, "Approved!")
        r = self.client.get("/api/appointments/?user=luke", HTTP_X_COMMAND_KEY=self.KEY)
        self.assertEqual(r.json(), {"appointments": []})
        self.assertEqual(self.client.get("/api/appointments/?user=luke").status_code, 401)


class AudreyRescheduleTests(TestCase):
    KEY = "test-key-0123456789abcdefghij"

    def setUp(self):
        from datetime import timedelta
        from unittest import mock
        from django.utils import timezone
        self.env = mock.patch.dict("os.environ", {"COMMAND_CENTER_KEY": self.KEY})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.luke = User.objects.create_user("luke2", password="x-pass-12345", role=User.ROLE_CONSULTANT, first_name="Luke")
        self.dana = Lead.objects.create(first_name="Dana", last_name="Baker", phone="(602) 555-0199")
        self.bob = Lead.objects.create(first_name="Bob", last_name="Other", phone="480-555-0100")
        start = timezone.localtime(timezone.now() + timedelta(days=3)).replace(hour=10, minute=0, second=0, microsecond=0)
        self.a = Appointment.objects.create(lead=self.dana, starts_at=start, consultant=self.luke)
        self.b = Appointment.objects.create(lead=self.bob, starts_at=start + timedelta(hours=2), consultant=self.luke)
        self.start = start

    def get(self, q=""):
        return self.client.get("/api/calendar/" + q, HTTP_X_COMMAND_KEY=self.KEY).json()["appointments"]

    def move(self, data):
        import json
        return self.client.post("/api/reschedule/", json.dumps(data), content_type="application/json", HTTP_X_COMMAND_KEY=self.KEY)

    def test_includes_earlier_today_and_past_days(self):
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.localtime()
        morning = now.replace(hour=0, minute=5) if now.hour else now - timedelta(minutes=1)
        held = Appointment.objects.create(lead=self.dana, starts_at=morning, status=Appointment.STATUS_HELD)
        last_week = Appointment.objects.create(lead=self.bob, starts_at=now - timedelta(days=5))
        ids = [a["id"] for a in self.get()]
        self.assertIn(held.pk, ids)
        self.assertNotIn(last_week.pk, ids)
        self.assertIn(last_week.pk, [a["id"] for a in self.get("?past=7")])

    def test_lists_everyone_or_one_phone(self):
        self.assertEqual([a["who"] for a in self.get()], ["Dana Baker", "Bob Other"])
        self.assertEqual([a["id"] for a in self.get("?phone=%2B16025550199")], [self.a.pk])
        self.assertEqual(self.client.get("/api/calendar/").status_code, 401)

    def test_moves_appointment_and_logs_note(self):
        when = (self.start + __import__("datetime").timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        r = self.move({"id": self.a.pk, "when": when, "tz": "America/Phoenix", "phone": "6025550199"})
        self.assertEqual(r.status_code, 200)
        self.a.refresh_from_db()
        self.assertEqual(self.a.starts_at.strftime("%Y-%m-%dT%H:%M"), (self.start + __import__("datetime").timedelta(days=1)).astimezone(self.a.starts_at.tzinfo).strftime("%Y-%m-%dT%H:%M"))
        self.assertTrue(Note.objects.filter(appointment=self.a, title__startswith="Audrey moved").exists())

    def test_refuses_clash_wrong_person_and_past(self):
        clash = (self.start + __import__("datetime").timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        self.assertEqual(self.move({"id": self.a.pk, "when": clash, "tz": "America/Phoenix"}).status_code, 409)
        self.assertEqual(self.move({"id": self.a.pk, "when": clash, "phone": "4805550100"}).status_code, 403)
        self.assertEqual(self.move({"id": self.a.pk, "when": "2020-01-01T10:00"}).status_code, 400)


class CockpitApiTests(TestCase):
    KEY = "test-key-0123456789abcdefghij"

    def setUp(self):
        from unittest import mock
        self.env = mock.patch.dict("os.environ", {"COMMAND_CENTER_KEY": self.KEY})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.boss = User.objects.create_user("jonny", password="x-pass-12345", is_superuser=True, is_staff=True, role=User.ROLE_ADMIN)
        self.luke = User.objects.create_user("luke3", password="x-pass-12345", role=User.ROLE_CONSULTANT, first_name="Luke")
        self.dana = Lead.objects.create(first_name="Dana", last_name="Baker", company="Dana's Bakery", phone="(602) 555-0199",
                                        stage=Lead.STAGE_WORKING)
        Lead.objects.create(first_name="Bob", last_name="Other", phone="480-555-0100")

    def get(self, q=""):
        return self.client.get("/api/people/" + q, HTTP_X_COMMAND_KEY=self.KEY).json()

    def post(self, data):
        import json
        return self.client.post("/api/outcome/", json.dumps(data), content_type="application/json", HTTP_X_COMMAND_KEY=self.KEY)

    def test_search_by_name_company_and_phone(self):
        self.assertEqual([p["name"] for p in self.get("?q=dana")["people"]], ["Dana Baker"])
        self.assertEqual([p["name"] for p in self.get("?q=bakery")["people"]], ["Dana Baker"])
        self.assertEqual([p["name"] for p in self.get("?q=602-555-0199")["people"]], ["Dana Baker"])
        self.assertEqual(self.get("?q=zzz")["people"], [])
        self.assertEqual(self.client.get("/api/people/").status_code, 401)

    def test_no_query_lists_people_being_worked(self):
        d = self.get()
        self.assertEqual([p["name"] for p in d["people"]], ["Dana Baker"])
        self.assertEqual(d["new_untouched"], 1)

    def test_outcomes_set_stage_and_log_note(self):
        from datetime import timedelta
        from django.utils import timezone
        r = self.post({"id": self.dana.pk, "outcome": "not_interested", "notes": "Already has a provider", "by": "jonny"})
        self.assertEqual(r.status_code, 200)
        self.dana.refresh_from_db()
        self.assertEqual(self.dana.stage, Lead.STAGE_NOT_INTERESTED)
        n = Note.objects.filter(lead=self.dana).latest("id")
        self.assertEqual((n.kind, n.author), (Note.KIND_OUTCOME, self.boss))
        when = timezone.localtime(timezone.now() + timedelta(days=2)).replace(hour=10, minute=0).strftime("%Y-%m-%dT%H:%M")
        r = self.post({"id": self.dana.pk, "outcome": "booked", "when": when, "tz": "America/Phoenix", "consultant": "Luke"})
        self.assertEqual(r.status_code, 200)
        self.dana.refresh_from_db()
        self.assertEqual((self.dana.stage, self.dana.consultant), (Lead.STAGE_APPOINTMENT, self.luke))
        self.assertEqual(Appointment.objects.get(pk=r.json()["appointment"]).consultant, self.luke)
        self.assertEqual(self.post({"id": self.dana.pk, "outcome": "booked", "when": when, "consultant": "Luke"}).status_code, 409)
        self.assertEqual(self.post({"id": self.dana.pk, "outcome": "maybe"}).status_code, 400)
