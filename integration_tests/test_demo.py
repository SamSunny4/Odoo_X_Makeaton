from datetime import timedelta
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Learner, Vehicle
from timetable.models import Lesson


class DemoFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.learner = User.objects.get(username="learner_demo")
        cls.instructor = User.objects.get(username="coach_demo")
        cls.admin = User.objects.get(username="office_demo")
        cls.home = reverse("home")

    def setUp(self):
        self.office = Client()
        self.office.force_login(self.admin)
        self.coach = Client()
        self.coach.force_login(self.instructor)
        self.student = Client()
        self.student.force_login(self.learner)

    @skipUnless(apps.get_app_config("office").models, "Office is still a placeholder")
    def test_trial_payment_booking_and_extra_across_both_apps(self):
        lead = {"name": "Demo Cedar", "phone": "0000000317", "course_code": "car",
                "preferred_time": "Morning"}
        self.assertRedirects(self.client.post(reverse("office:enquiry"), lead),
                             reverse("office:landing"))
        learner = Learner.objects.get(phone=lead["phone"])
        detail = reverse("office:detail", args=[learner.pk])
        search = self.office.post(reverse("office:index"), {"q": lead["phone"]})
        self.assertContains(search, detail)
        stage = reverse("office:stage", args=[learner.pk])
        self.assertRedirects(self.office.post(stage, {"action": "mark_trial"}), detail)
        learner.refresh_from_db()
        self.assertEqual(learner.stage, Learner.Stage.TRIAL)
        slot = {"learner": learner.pk, "instructor": self.instructor.instructor.pk,
                "vehicle": Vehicle.objects.get(code="CAR02").pk,
                "date": (timezone.localdate() + timedelta(days=1)).isoformat(),
                "start_time": "07:45"}
        self.office.post(reverse("timetable:book"), slot)
        self.assertFalse(Lesson.objects.filter(learner=learner).exists())

        enrol = {"action": "enrol", "request_key": self.office.get(detail).context["enrol_request_key"]}
        for _ in range(2):
            self.assertRedirects(self.office.post(stage, enrol), detail)
        learner.refresh_from_db()
        self.assertEqual(learner.stage, Learner.Stage.ENROLLED)
        self.assertIsNone(learner.user_id)
        page = self.office.get(detail)
        self.assertEqual(page.context["totals"]["charged_paise"], 750000)
        payment = {"amount": "3750.00", "mode": "upi", "paid_on": timezone.localdate(),
                   "request_key": page.context["payment_form"]["request_key"].value()}
        pay = reverse("office:payment", args=[learner.pk])
        for _ in range(2):
            self.assertRedirects(self.office.post(pay, payment), detail)
        self.office.post(reverse("timetable:book"), slot)
        booking = Lesson.objects.get(learner=learner)
        self.assertEqual(booking.end - booking.start, timedelta(minutes=45))

        # Account linking is a test fixture. Intake never provisions a login.
        account = User.objects.create_user("cedar")
        account.groups.add(Group.objects.get(name="learner"))
        learner.user = account
        learner.save(update_fields=["user"])
        self.client.force_login(account)
        home = self.client.get(self.home)
        self.assertContains(home, "₹3,750")
        self.assertContains(home, "19 available · 1 reserved · 0 used")
        self.assertContains(home, "CAR02")
        self.assertIn(self.student.get(detail).status_code, (403, 404))
        self.assertEqual(self.client.post(pay, payment).status_code, 403)
        extra = {"kind": "extra", "charged_on": timezone.localdate(),
                 "request_key": self.office.get(detail).context["extra_form"]["request_key"].value()}
        for _ in range(2):
            response = self.office.post(reverse("office:extra", args=[learner.pk]), extra)
            self.assertRedirects(response, detail)
        home = self.client.get(self.home)
        self.assertContains(home, "₹4,200")
        self.assertContains(home, "20 available · 1 reserved · 0 used")

    @skipUnless("callback" in apps.get_app_config("office").models, "Office callbacks unavailable")
    def test_callbacks_are_staff_only_and_do_not_change_credits_or_balances(self):
        queue = reverse("office:callbacks")
        create = reverse("office:callback_create")
        detail = reverse("office:detail", args=[self.learner.learner.pk])
        self.assertContains(self.office.get(self.home), "Open callbacks")
        before = self.student.get(self.home).context
        form = self.office.get(queue).context["create_form"]
        key = form["request_key"].value()
        note = "Confirm renewal appointment"
        data = {"learner": self.learner.learner.pk, "reason": "renewal",
                "due_date": timezone.localdate(), "note": note, "request_key": key}
        for _ in range(2):
            self.assertRedirects(self.office.post(create, data), queue)
        due = self.office.get(queue).context["due_today"]
        callback, = [item for item in due if item.request_key == key]
        update = reverse("office:callback_update", args=[callback.pk])
        self.assertEqual(self.client.get(queue).status_code, 302)
        for client in (self.student, self.coach):
            self.assertNotContains(client.get(self.home), queue)
            self.assertEqual(client.get(queue).status_code, 403)
            self.assertEqual(client.post(create, data).status_code, 403)
            self.assertEqual(client.post(update, {"outcome": "declined"}).status_code, 403)
        self.assertNotContains(self.student.get(detail), note)
        self.assertNotContains(self.coach.get(reverse("timetable:day")), note)
        callback.refresh_from_db()
        self.assertEqual(callback.outcome, "pending")
        self.assertRedirects(self.office.post(update, {"outcome": "declined"}), queue)
        remaining = self.office.get(queue).context
        self.assertIn(callback, remaining["history"])
        for group in ("overdue", "due_today", "upcoming"):
            self.assertNotIn(callback, remaining[group])
        after = self.student.get(self.home).context
        for field in ("schedule", "unused", "balance"):
            self.assertEqual(after[field], before[field])

    def test_replacement_updates_all_three_sessions_without_losing_a_credit(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        day = reverse("timetable:day") + "?date=" + tomorrow
        booking = Lesson.objects.get(seed_key="demo-car07-tomorrow")
        for client in (self.student, self.coach, self.office):
            self.assertContains(client.get(self.home), "CAR07")
        original = self.student.get(self.home).context["unused"]
        report = reverse("timetable:breakdown", args=[booking.pk])
        self.assertEqual(self.coach.post(report, {"return_date": tomorrow}).url, day)
        for client in (self.student, self.coach, self.office):
            page = client.get(self.home)
            self.assertContains(page, "1 lesson awaiting rescheduling")
            self.assertEqual(page.context["schedule"]["next_lesson"], "")
            self.assertContains(page, "No upcoming lesson booked")
        self.assertEqual(self.student.get(self.home).context["unused"], original)

        board = self.office.get(day)
        self.assertContains(board, "Confirm replacement")
        incident, = board.context["unresolved_lessons"]
        self.assertEqual(incident.pk, booking.pk)
        spare = incident.suggestions[0]["vehicle"]
        self.assertNotEqual(spare.pk, booking.vehicle_id)
        resolve = reverse("timetable:resolve", args=[incident.pk])
        self.assertEqual(self.office.post(resolve, {
            "instructor": booking.instructor_id,
            "vehicle": spare.pk,
            "return_date": tomorrow,
        }).url, day)
        booking.refresh_from_db()
        self.assertEqual(booking.vehicle_id, spare.pk)
        for client in (self.coach, self.student):
            page = client.get(self.home)
            self.assertContains(page, spare.code)
            self.assertNotContains(page, "awaiting rescheduling")
            lessons = client.get(day).context["lessons"]
            self.assertEqual([(item.pk, item.vehicle_id) for item in lessons],
                             [(booking.pk, spare.pk)])
        self.assertEqual(self.student.get(self.home).context["unused"], original)

        booking.refresh_from_db()
        self.assertTrue(booking.change_pending)
        ack = reverse("timetable:acknowledge", args=[booking.pk])
        self.assertContains(self.student.get(day), ack)
        self.assertEqual(self.coach.post(ack).status_code, 403)
        self.student.post(ack, {"version": booking.updated_at.isoformat()})
        self.assertNotContains(self.student.get(day), ack)
        self.assertNotContains(self.office.get(day), "Awaiting learner confirmation")

    def test_lesson_twelve_counts_and_history(self):
        pending = Lesson.objects.get(seed_key="demo-pending-12")
        url = reverse("timetable:complete", args=[pending.pk])
        data = {"skill": "Parking", "rating": 4, "note": "Check both mirrors."}
        self.assertEqual(self.student.post(url, data).status_code, 403)
        self.coach.post(url, data)
        self.coach.post(url, data)
        home = self.student.get(self.home)
        self.assertEqual(home.context["unused"], 8)
        self.assertContains(home, "7 available · 1 reserved · 12 used")
        history = reverse("timetable:history", args=[pending.learner_id])
        self.assertContains(self.student.get(history), data["note"], count=1)

    @patch("office.services.summary")
    def test_office_summary_is_role_scoped_and_zero_is_distinct_from_missing(self, summary):
        summary.return_value = {"balance_paise": 375000, "expiry_alerts": 2}
        coach = self.coach.get(self.home)
        summary.assert_not_called()
        self.assertNotContains(coach, reverse("office:index"))
        admin = self.office.get(self.home)
        self.assertContains(admin, "2 licence alerts")
        self.assertNotContains(admin, "₹3,750")
        for value, display in ((375000, "₹3,750"), (0, "₹0"), (None, "Balance unavailable")):
            summary.return_value["balance_paise"] = value
            page = self.student.get(self.home)
            self.assertContains(page, display)
            self.assertNotContains(page, "licence alerts")
            self.assertNotContains(page, reverse("office:collections"))
            self.assertIn("no-store", page["Cache-Control"])
            summary.assert_called_with(self.learner)

    def test_missing_profiles_and_unconverted_learners(self):
        Learner.objects.filter(user=self.learner).update(stage=Learner.Stage.TRIAL)
        self.assertNotContains(self.student.get(self.home), "unused lesson")
        for user, role in ((self.instructor, "instructor"), (self.learner, "learner")):
            unlinked = User.objects.create_user(f"unlinked-{role}")
            unlinked.groups.set(user.groups.all())
            self.client.force_login(unlinked)
            page = self.client.get(self.home)
            self.assertContains(page, f"No {role} record is linked")
            self.assertNotContains(page, "CAR07")
            self.assertNotContains(page, "Balance due")

    def test_revenue_dashboard_is_admin_only_and_separates_billed_collected_and_costs(self):
        url = reverse("revenue")
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        self.assertEqual(self.student.get(url).status_code, 403)
        self.assertEqual(self.coach.get(url).status_code, 403)

        page = self.office.get(url)
        self.assertEqual(page.status_code, 200)
        # 4 seeded car learners x ₹7,500 = ₹30,000 billed; ₹3,750 collected; ₹26,250 due
        self.assertContains(page, "₹30,000")
        self.assertContains(page, "₹3,750")
        self.assertContains(page, "₹26,250")
        self.assertContains(page, "Operational estimate:")
        self.assertContains(page, "UPI")
        self.assertContains(page, "Cost &amp; maintenance per vehicle")

        # Window switching & invalid parameter fallback
        for query in ("?days=7", "?days=90", "?days=all", "?days=invalid"):
            resp = self.office.get(url + query)
            self.assertEqual(resp.status_code, 200)
        all_time = self.office.get(url + "?days=all")
        self.assertEqual(all_time.context["window_key"], "all")
        # Seeded CAR07 ServiceLog is ₹3,250 (60 days ago -> included in 90d & all, excluded in 30d)
        self.assertEqual(page.context["econ"]["maintenance_window_paise"], 0)
        self.assertEqual(all_time.context["econ"]["maintenance_window_paise"], 325000)
        self.assertEqual(all_time.context["net_cash_paise"], 375000 - 325000)
