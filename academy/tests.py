from datetime import time, timedelta
from io import StringIO
import json

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Instructor, Learner, Vehicle
from office.models import Callback, LicenceRecord, TestAttempt
from timetable.models import Lesson
from timetable import services as schedule
from .models import Attendance, EnrolmentFile, Fine, Quiz
from .operations import report_data


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Workflows(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.person = Learner.objects.get(user__username="learner_demo")
        cls.peer = Learner.objects.get(name="Demo Peer")
        cls.day = timezone.localdate() + timedelta(days=2)

    def setUp(self):
        self.student = Client()
        self.student.force_login(self.person.user)
        self.client.force_login(User.objects.get(username="office_demo"))

    def book(self, client, url):
        page = client.get(url)
        self.assertEqual(page.status_code, 200)
        options = page.context["options"]
        self.assertEqual(len(options), 3, page.context["error"])
        row = options[0]
        orig = page.context["original"]
        response = client.post(url, dict(
            version=orig.updated_at.isoformat() if orig else "",
            choice=f"{row['start']:%H%M}-{row['coach'].pk}-{row['car'].pk}"))
        self.assertEqual(response.status_code, 302)
        return Lesson.objects.get(start=row["start"], vehicle=row["car"])

    def test_certificate_access_follows_enrolment(self):
        url = reverse("certificate", args=[self.person.pk])
        self.assertEqual(self.student.get(url).status_code, 404)
        self.person.course_exit = Learner.Exit.COMPLETED
        self.person.save()
        self.assertContains(self.student.get(url), self.person.name)
        self.assertContains(self.client.get(url), "Certificate of Completion")
        self.peer.course_exit = Learner.Exit.COMPLETED
        self.peer.save()
        self.assertEqual(self.student.get(reverse("certificate", args=[self.peer.pk])).status_code, 404)
        self.person.course_exit = Learner.Exit.WITHDRAWN
        self.person.save()
        self.assertEqual(self.student.get(url).status_code, 404)

    def test_acknowledge_incomplete_training(self):
        self.person.course_code = "plus"
        self.person.save()
        url = reverse("slots", args=[self.person.pk]) + f"?purpose=test&day={self.day}"
        page = self.student.get(url)
        self.assertContains(page, 'name="ack_readiness"')
        row = page.context["options"][0]
        choice = f"{row['start']:%H%M}-{row['coach'].pk}-{row['car'].pk}"
        self.assertContains(self.student.post(url, {"choice": choice}), "Review and acknowledge")
        self.assertEqual(self.student.post(url, {"choice": choice, "ack_readiness": "yes"}).status_code, 302)


    def test_self_service(self):
        url = reverse("slots", args=[self.person.pk]) + f"?day={self.day}"
        self.person.instructor_preference = "Woman instructor"
        self.person.pickup_minutes = 15
        self.person.save()
        row = self.book(self.student, url)
        self.assertTrue(row.instructor.profile.woman_instructor)
        self.assertEqual(timezone.localtime(row.start).time(), time(6, 15))
        moved = self.book(self.student, url + f"&move={row.pk}&after=10:00")
        self.assertEqual(row.pk, moved.pk)
        self.assertContains(self.student.get(reverse("timetable:day")), "Cancel")
        self.student.post(reverse("my_cancel", args=[moved.pk]), {"version": moved.updated_at.isoformat()})
        moved.refresh_from_db()
        self.assertEqual(moved.status, "cancelled")
        self.assertEqual(self.student.get(reverse("slots", args=[self.peer.pk])).status_code, 404)

    def test_schedule_views_and_credit_cutoff(self):
        from unittest.mock import patch

        lesson = self.book(self.student, reverse("slots", args=[self.person.pk]) + f"?day={self.day}")
        schedule_url = reverse("timetable:day")
        cancel_url = reverse("my_cancel", args=[lesson.pk])
        deadline = lesson.start - timedelta(hours=3)
        with patch("django.utils.timezone.now", return_value=deadline):
            page = self.student.get(schedule_url)
            self.assertContains(page, "Manage lesson")
            self.assertContains(page, f"?move={lesson.pk}")
            self.assertContains(page, "Confirm cancellation")
            self.assertNotContains(page, "Weekly timetable")
            self.assertNotContains(page, "Show day")
            self.assertNotContains(page, "Cancel and return credit")
            calendar = self.student.get(schedule_url, {"date": self.day})
            self.assertContains(calendar, "Weekly timetable")
            self.assertContains(calendar, f'id="lesson-{lesson.pk}"', count=1)
            self.assertContains(calendar, cancel_url)
            self.assertContains(calendar, "Cancel by " + timezone.localtime(deadline).strftime("%d %b, %H:%M").lstrip("0"))
        version = lesson.updated_at.isoformat()
        with patch("django.utils.timezone.now", return_value=deadline + timedelta(seconds=1)):
            page = self.student.get(schedule_url)
            self.assertNotContains(page, f"?move={lesson.pk}")
            self.assertContains(page, "cancelling now uses one lesson credit")
            self.student.post(cancel_url, {"version": version})
            lesson.refresh_from_db()
            self.assertEqual(lesson.status, "booked")
            before = schedule._credit_totals(self.person)
            self.student.post(cancel_url, {"version": version, "late": "on"})
            after = schedule._credit_totals(self.person)
            self.assertEqual(after["used"], before["used"] + 1)
            self.assertEqual(after["available"], before["available"])

    def test_trial_test_and_breakdown(self):
        trial = Learner.objects.get(name="Demo Trial")
        row = self.book(self.client, reverse("slots", args=[trial.pk]) + "?purpose=trial")
        self.assertEqual(row.purpose, "trial")
        self.assertEqual(schedule._credit_totals(trial)["reserved"], 0)
        self.person.course_code = "plus"
        self.person.save()
        row = self.book(self.client, reverse("slots", args=[self.person.pk]) + f"?purpose=test&day={self.day}")
        self.assertEqual(row.purpose, "test")
        self.assertEqual(row.learner.licence_record.test_date, self.day)
        self.assertEqual(schedule._credit_totals(self.person)["reserved"], 2)
        schedule.mark_vehicle_unavailable(vehicle_id=row.vehicle_id)
        self.client.post(reverse("recover"), {"lesson": row.pk})
        row.refresh_from_db()
        self.assertTrue(row.change_pending)

    def test_sign_library_matches_illustrations_and_access(self):
        from xml.etree import ElementTree
        from django.contrib.staticfiles.finders import find
        from .signs import SIGNS

        url = reverse("road_signs")
        response = self.student.get(url)
        self.assertContains(response, 'class="sign-card"', count=18)
        symbols = ElementTree.parse(find("academy/signs.svg")).getroot()
        self.assertEqual({symbol.get("id") for symbol in symbols}, set(SIGNS))
        for code, sign in SIGNS.items():
            self.assertContains(response, "signs.svg#" + code)
            self.assertContains(response, sign.name)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(Client().get(url).status_code, 302)

    def test_visual_quiz_review_and_trend(self):
        url = reverse("learn", args=[self.person.pk])
        self.student.post(url, {"action": "quiz", "q0": 0})
        self.assertFalse(Quiz.objects.exists())
        for score in (16, 33, 50, 67, 83):
            Quiz.objects.create(learner=self.person, percent=score)
        result = self.student.post(url, {"action": "quiz", **{
            f"q{i}": a for i, a in enumerate([0, 0, 2, 1, 0, 2])
        }}, follow=True)
        self.assertContains(result, "Stop completely at the line")
        self.assertContains(result, "Your choice")
        self.assertEqual(result.context["latest"].percent, 83)
        history = self.student.get(reverse("timetable:history", args=[self.person.pk]))
        self.assertEqual([q.percent for q in history.context["quizzes"]], [33, 50, 67, 83, 83])
        self.assertEqual(history.context["change"], 50)
        self.assertNotContains(self.student.get(url), "Your choice")
        self.assertEqual(Quiz.objects.count(), 6)

    def test_progress_summary_before_and_after_first_quiz(self):
        url = reverse("timetable:history", args=[self.person.pk])
        page = self.student.get(url)
        self.assertContains(page, 'class="credit-track"', count=1)
        self.assertContains(page, "Start first quiz")
        self.assertNotContains(page, "Recent signs quizzes")
        self.assertNotContains(page, "Combined practice score")
        self.assertContains(page, 'class="skill-item"', count=len(page.context["scores"]))
        Quiz.objects.create(learner=self.person, percent=0)
        page = self.student.get(url)
        self.assertContains(page, "Retake quiz")
        self.assertContains(page, "Combined practice score")
        self.assertNotContains(page, "Recent signs quizzes")
        Quiz.objects.create(learner=self.person, percent=83)
        self.assertContains(self.student.get(url), "Recent signs quizzes")

    def test_credit_ring_excludes_late_cancellations(self):
        lesson = Lesson.objects.filter(learner=self.person, purpose="practice", status="completed").first()
        self.assertIsNotNone(lesson)
        previous = self.student.get(reverse("home")).context["credits"]
        Lesson.objects.filter(pk=lesson.pk).update(status="late_cancelled")
        current = self.student.get(reverse("home")).context["credits"]
        self.assertEqual(previous["used"], current["used"])
        self.assertEqual(previous["completed"] - 1, current["completed"])
        self.assertEqual(previous["late"] + 1, current["late"])
        self.assertGreater(previous["percent"], current["percent"])

    def test_learning_and_share(self):
        url = reverse("learn", args=[self.person.pk])
        self.assertContains(self.student.get(url), "Road signs")
        self.student.post(url, {"action": "quiz", **{f"q{i}": a for i,a in enumerate([1,0,2,1,0,2])}})
        self.assertEqual(Quiz.objects.get().percent, 100)
        self.student.post(url, {"action": "share"})
        public = reverse("family", args=[self.person.familyaccess.token])
        page = Client().get(public)
        self.assertContains(page, "100%")
        self.assertNotContains(page, self.person.phone)
        self.student.post(url, {"action": "revoke"})
        self.assertEqual(Client().get(public).status_code, 404)
        self.assertContains(self.client.get(url), "Parent access")
        self.client.post(url, {"action": "share"})
        from .models import FamilyAccess
        admin_public = reverse("family", args=[FamilyAccess.objects.get(learner=self.person).token])
        self.assertContains(Client().get(admin_public), "100%")
        self.client.post(url, {"action": "revoke"})
        self.assertEqual(Client().get(admin_public).status_code, 404)
        self.client.post(url, {"action": "attendance", "subject":"theory", "day":timezone.localdate()})
        self.assertEqual(Attendance.objects.count(), 1)
        LicenceRecord.objects.filter(learner=self.person).update(test_result="pass")
        self.student.post(url, dict(action="review", rating=5, comment="Great coach", interested="on"))
        self.assertTrue(Callback.objects.filter(learner=self.person).exists())

    def test_private_document_and_consent(self):
        url = reverse("documents", args=[self.person.pk])
        proof = SimpleUploadedFile("sample.pdf", b"%PDF-1.5 fictional sample")
        self.assertEqual(self.student.post(url, {"kind":"id", "proof":proof}).status_code, 302)
        self.student.post(url, {"kind":"signature", "name":self.person.name, "consent":"yes"})
        self.assertEqual(EnrolmentFile.objects.filter(learner=self.person).exclude(kind="photo").count(), 2)
        self.assertEqual(self.client.get(reverse("download", args=[self.person.pk,"id"])).status_code, 200)
        self.assertEqual(self.student.get(reverse("download", args=[self.peer.pk,"id"])).status_code, 404)

    def test_performance_and_expenses(self):
        url = reverse("operations")
        self.assertContains(self.client.get(url), "Service forecast")
        lesson = Lesson.objects.filter(status="completed").first()
        self.client.post(url, dict(action="fine", vehicle=lesson.vehicle_id, amount=500,
                                  occurred=timezone.localtime(lesson.start).isoformat()))
        self.assertEqual(Fine.objects.get().lesson, lesson)
        self.client.post(url, dict(action="fuel", vehicle=lesson.vehicle_id,
                                   day=timezone.localdate(), amount=600, litres=6, odometer=40000))
        TestAttempt.objects.create(learner=self.person, test_date=timezone.localdate(), result="pass")
        data = report_data(30)
        self.assertEqual(data["passed"], 1)
        self.assertEqual(data["fuel_total"], 60000)
        self.assertEqual(data["total_pay"], 11 * 45 * 25000 // 60)
        self.assertContains(self.client.get(reverse("reports")), "Instructor pay")
        self.assertContains(self.client.get(reverse("reports")+"?export=csv"), "Collected paise")
        self.assertEqual(self.student.get(reverse("operations")).status_code, 403)
        self.assertContains(self.student.get(reverse("statement", args=[self.person.pk])), "3,750")

    def test_sick_coach_recovery_and_pickup_buffer(self):
        lesson = Lesson.objects.get(seed_key="demo-car07-tomorrow")
        day = timezone.localdate(lesson.start)
        schedule.mark_instructor_leave(instructor_id=lesson.instructor_id, date=day)
        self.client.post(reverse("recover"), {"lesson":lesson.pk})
        lesson.refresh_from_db()
        self.assertNotEqual(lesson.instructor.code, "I01")
        self.assertEqual(lesson.status, "booked")
        self.peer.pickup_minutes = 10
        self.peer.save()
        with self.assertRaisesMessage(schedule.ScheduleError, "pickup"):
            schedule.create_lesson(learner_id=self.peer.pk, date=day, start_time=time(7,45),
                vehicle_id=lesson.vehicle_id, instructor_id=lesson.instructor_id)

    def test_office_fees_and_walkin_account(self):
        url = reverse("statement", args=[self.peer.pk])
        key = self.client.get(url).context["form"]["key"].value()
        for _ in range(2):
            self.client.post(url, {"kind":"gov", "amount":"150", "key":key})
        self.assertEqual(self.peer.charges.filter(kind="gov").count(), 1)
        self.client.post(reverse("walkin", args=[self.peer.pk]), dict(
            new_password1="DemoReady-9348!", new_password2="DemoReady-9348!"))
        self.peer.refresh_from_db()
        self.assertTrue(self.peer.user.groups.filter(name="learner").exists())
        self.assertFalse(self.peer.user.has_usable_password())
        self.assertFalse(self.peer.user.is_active)

    def test_role_specific_alerts(self):
        url = reverse("schedule_updates")
        self.assertIn("Tomorrow", self.student.get(url).json()["notice"])
        lesson = Lesson.objects.get(seed_key="demo-car07-tomorrow")
        schedule.mark_vehicle_unavailable(vehicle_id=lesson.vehicle_id)
        self.assertIn("reassignment", self.student.get(url).json()["notice"])
        self.client.post(reverse("recover"), {"lesson":lesson.pk})
        self.assertIn("confirm", self.student.get(url).json()["notice"])
        self.assertNotIn("confirm", self.client.get(url).json()["notice"])

    def test_voice_lead_import(self):
        payload = json.dumps(dict(name="Demo Voice", phone="0000000189", course_code="two", wants_trial=True))
        for _ in range(2):
            self.client.post(reverse("voice"), {"payload":payload})
        self.assertEqual(Learner.objects.get(name="Demo Voice").stage, "trial")
        self.assertEqual(Callback.objects.filter(learner__name="Demo Voice").count(), 1)
        self.assertEqual(self.student.get(reverse("voice")).status_code, 403)
