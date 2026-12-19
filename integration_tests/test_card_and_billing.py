"""Tests for Digital Lesson Card (#1), Installment Milestones (#3), and optional GST breakup (#3)."""
import uuid
from datetime import datetime, time, timedelta
from io import StringIO

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academy.lesson_card import build_lesson_card
from academy.models import Attendance, Quiz, SkillMilestone
from core.courses import COURSES, CURRICULUM
from core.models import Instructor, Learner, Vehicle
from office.models import Charge, Installment, LicenceRecord, Payment
from office.services import (
    enrol_learner,
    gst_breakdown,
    installment_status,
    ledger_totals,
    overdue_installment_summary,
    record_payment,
)
from timetable import services
from timetable.models import Lesson
from django.contrib.auth.models import User


def _aware(day, clock):
    return timezone.make_aware(datetime.combine(day, clock), timezone.get_current_timezone())


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class LessonCardAndBillingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.admin = User.objects.get(username="office_demo")
        cls.learner = Learner.objects.get(user__username="learner_demo")
        cls.peer = Learner.objects.get(name="Demo Peer")
        cls.i01 = Instructor.objects.get(code="I01")
        cls.i02 = Instructor.objects.get(code="I02")
        cls.car01 = Vehicle.objects.get(code="CAR01")
        cls.car02 = Vehicle.objects.get(code="CAR02")

    def setUp(self):
        self.client.force_login(self.admin)

    def _new_lead(self, course_code="plus", name="Card Student", phone="9000012345"):
        return Learner.objects.create(
            name=name,
            phone=phone,
            source=Learner.Source.WALK_IN,
            stage=Learner.Stage.ENQUIRY,
            course_code=course_code,
        )

    def test_milestone_sync_monotonic_and_office_outcome(self):
        student = self._new_lead("car", name="Sync Learner", phone="9000011111")
        enrol_learner(student.pk, actor=self.admin)
        day = timezone.localdate() - timedelta(days=2)
        past_lesson = Lesson.objects.create(
            learner=student,
            instructor=self.i01,
            vehicle=self.car01,
            purpose=Lesson.Purpose.PRACTICE,
            status=Lesson.Status.BOOKED,
            start=_aware(day, time(8, 0)),
            end=_aware(day, time(8, 45)),
        )
        services.complete_lesson(
            lesson_id=past_lesson.pk,
            user=self.i01.user,
            skill="Clutch control",
            rating=5,
            note="Smooth launch on slope",
            now=timezone.now(),
        )
        ms = SkillMilestone.objects.get(learner=student, code="clutch_control")
        self.assertEqual(ms.status, SkillMilestone.Status.TEST_READY)

        # A subsequent lower-rated lesson on the same skill must NOT downgrade test_ready.
        later = Lesson.objects.create(
            learner=student,
            instructor=self.i01,
            vehicle=self.car01,
            purpose=Lesson.Purpose.PRACTICE,
            status=Lesson.Status.BOOKED,
            start=_aware(day + timedelta(days=1), time(8, 0)),
            end=_aware(day + timedelta(days=1), time(8, 45)),
        )
        services.complete_lesson(
            lesson_id=later.pk,
            user=self.i01.user,
            skill="Clutch control",
            rating=2,
            note="Rushed once in heavy traffic",
            now=timezone.now(),
        )
        ms.refresh_from_db()
        self.assertEqual(ms.status, SkillMilestone.Status.TEST_READY)

        # Office outcome resolution ("taught") also promotes the milestone.
        review = Lesson.objects.create(
            learner=student,
            instructor=self.i01,
            vehicle=self.car01,
            purpose=Lesson.Purpose.PRACTICE,
            status=Lesson.Status.BOOKED,
            start=_aware(day + timedelta(days=1), time(10, 0)),
            end=_aware(day + timedelta(days=1), time(10, 45)),
        )
        services.resolve_lesson_outcome(
            lesson_id=review.pk,
            outcome="taught",
            actor=self.admin,
            skill="Reverse parking",
            rating=3,
            note="Good mirrors",
            now=timezone.now(),
        )
        self.assertEqual(
            SkillMilestone.objects.get(learner=student, code="reverse_parking").status,
            SkillMilestone.Status.CONFIDENT,
        )

    def test_lesson_card_permissions_and_manual_update(self):
        url = reverse("lesson_card", args=[self.learner.pk])
        # Learner can read own card, cannot edit, cannot read peer's card.
        lc = Client()
        lc.force_login(self.learner.user)
        self.assertEqual(lc.get(url).status_code, 200)
        self.assertEqual(
            lc.post(url, {"code": "cockpit_drill", "status": "test_ready"}).status_code,
            403,
        )
        self.assertEqual(lc.get(reverse("lesson_card", args=[self.peer.pk])).status_code, 404)

        # Create a fresh enrolled learner assigned exclusively to I01.
        student = self._new_lead("two", name="Coach Scoped", phone="9000011222")
        enrol_learner(student.pk, actor=self.admin)
        tomorrow = timezone.localdate() + timedelta(days=2)
        Lesson.objects.create(
            learner=student,
            instructor=self.i01,
            vehicle=self.car01,
            purpose=Lesson.Purpose.PRACTICE,
            status=Lesson.Status.BOOKED,
            start=_aware(tomorrow, time(9, 0)),
            end=_aware(tomorrow, time(9, 30)),
        )
        scoped_url = reverse("lesson_card", args=[student.pk])

        # Unassigned coach (I02) is blocked on both GET and POST.
        c2 = Client()
        c2.force_login(self.i02.user)
        self.assertEqual(c2.get(scoped_url).status_code, 403)
        self.assertEqual(
            c2.post(scoped_url, {"code": "turns", "status": "test_ready"}).status_code,
            403,
        )

        # Assigned coach (I01) can view and update milestones.
        c1 = Client()
        c1.force_login(self.i01.user)
        self.assertEqual(c1.get(scoped_url).status_code, 200)
        resp = c1.post(scoped_url, {"code": "turns", "status": "test_ready"}, follow=True)
        self.assertContains(resp, "Lesson card milestone updated.")
        self.assertEqual(
            SkillMilestone.objects.get(learner=student, code="turns").status,
            SkillMilestone.Status.TEST_READY,
        )

    def test_readiness_summary_and_test_booking_advisory_banner(self):
        student = self._new_lead("plus", name="Ready Learner", phone="9000011333")
        enrol_learner(student.pk, actor=self.admin)
        LicenceRecord.objects.create(
            learner=student,
            ll_issue_date=timezone.localdate() - timedelta(days=40),
            test_date=timezone.localdate() + timedelta(days=5),
            test_result="pending",
        )
        initial = build_lesson_card(student)["readiness"]
        self.assertFalse(initial["ready"])
        self.assertTrue(any("practice lessons" in b for b in initial["blockers"]))
        self.assertTrue(any("Theory" in b for b in initial["blockers"]))
        self.assertTrue(any("Simulator" in b for b in initial["blockers"]))

        # Advisory banner appears on slots?purpose=test.
        resp = self.client.get(reverse("slots", args=[student.pk]) + "?purpose=test")
        self.assertContains(resp, "Test readiness check · Advisory")
        self.assertContains(resp, reverse("lesson_card", args=[student.pk]))

        # Satisfy every requirement and confirm readiness flips to True.
        base = timezone.localdate() - timedelta(days=30)
        for i in range(COURSES["plus"]["included"]):
            d = base + timedelta(days=i)
            Lesson.objects.create(
                learner=student,
                instructor=self.i01,
                vehicle=self.car01,
                purpose=Lesson.Purpose.PRACTICE,
                status=Lesson.Status.COMPLETED,
                skill="Cockpit drill",
                rating=5,
                note="Good",
                start=_aware(d, time(9, 0)),
                end=_aware(d, time(9, 45)),
                completed_at=_aware(d, time(9, 45)),
            )
        Attendance.objects.create(learner=student, subject="theory", day=base)
        Quiz.objects.create(learner=student, percent=90)
        for i in range(4):
            Attendance.objects.create(learner=student, subject="simulator", day=base + timedelta(days=i))
        for code, _ in CURRICULUM["plus"]:
            SkillMilestone.objects.update_or_create(
                learner=student,
                code=code,
                defaults={"status": SkillMilestone.Status.TEST_READY, "updated_by": self.admin},
            )
        done = build_lesson_card(student)["readiness"]
        self.assertTrue(done["ready"])
        self.assertEqual(done["blockers"], [])

        resp = self.client.get(reverse("slots", args=[student.pk]) + "?purpose=test")
        self.assertContains(resp, "Ready for RTO test")

    def test_default_installments_fifo_and_demo_payment_exclusion(self):
        car_student = self._new_lead("car", name="Plan Car", phone="9000022111")
        enrol_learner(car_student.pk, actor=self.admin)
        # Re-enrol retry must not duplicate installments.
        enrol_learner(car_student.pk, actor=self.admin)
        rows = list(car_student.installments.all())
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(r.amount_paise for r in rows), COURSES["car"]["price_paise"])
        self.assertEqual(rows[1].before_lesson, 10)

        two_student = self._new_lead("two", name="Plan Two", phone="9000022222")
        enrol_learner(two_student.pk, actor=self.admin)
        self.assertEqual(two_student.installments.order_by("due_date").last().before_lesson, 5)

        ref_student = self._new_lead("refresh", name="Plan Ref", phone="9000022333")
        enrol_learner(ref_student.pk, actor=self.admin)
        self.assertEqual(ref_student.installments.count(), 1)

        # Simulated demo payment must NOT satisfy the deposit milestone.
        record_payment(
            car_student.pk,
            rows[0].amount_paise,
            Payment.Mode.UPI,
            timezone.localdate(),
            f"lpy-{uuid.uuid4().hex}",
            actor=self.admin,
            status=Payment.Status.DEMO,
        )
        info = installment_status(car_student)
        self.assertEqual(info["rows"][0]["state"], "due_today")
        self.assertEqual(info["rows"][0]["paid_paise"], 0)

        # Confirmed partial payment allocates FIFO to milestone 1.
        record_payment(
            car_student.pk,
            rows[0].amount_paise + 50000,
            Payment.Mode.CASH,
            timezone.localdate(),
            f"pay-{uuid.uuid4().hex}",
            actor=self.admin,
        )
        info = installment_status(car_student)
        self.assertEqual(info["rows"][0]["state"], "paid")
        self.assertEqual(info["rows"][1]["paid_paise"], 50000)
        self.assertEqual(info["rows"][1]["state"], "partial")

        # Reaching lesson milestone 9 (before_lesson=10) flags milestone 2 as overdue.
        base = timezone.localdate() - timedelta(days=12)
        for i in range(9):
            d = base + timedelta(days=i)
            Lesson.objects.create(
                learner=car_student,
                instructor=self.i01,
                vehicle=self.car01,
                purpose=Lesson.Purpose.PRACTICE,
                status=Lesson.Status.COMPLETED,
                skill="Steering control",
                rating=4,
                note="OK",
                start=_aware(d, time(11, 0)),
                end=_aware(d, time(11, 45)),
            )
        info = installment_status(car_student)
        self.assertEqual(info["rows"][1]["state"], "overdue")
        self.assertTrue(info["rows"][1]["due_by_lesson"])
        self.assertEqual(info["overdue_paise"], rows[1].amount_paise - 50000)

        # Overdue alerts surface on summary, collections, admin home, and live banner.
        summary = overdue_installment_summary()
        self.assertIn(car_student.pk, summary["by_learner"])
        self.assertContains(self.client.get(reverse("office:collections")), "Overdue")
        self.assertContains(self.client.get(reverse("home")), "overdue installment")
        updates = self.client.get(reverse("schedule_updates")).json()
        self.assertIn("Installments overdue", updates["notice"])

    def test_installment_admin_crud_and_scoping(self):
        student = self._new_lead("car", name="CRUD Plan", phone="9000022444")
        enrol_learner(student.pk, actor=self.admin)
        url = reverse("office:installment_action", args=[student.pk])
        due = (timezone.localdate() - timedelta(days=2)).isoformat()
        resp = self.client.post(
            url,
            {"action": "add", "label": "Late fee test", "amount": "500.50", "due_date": due, "before_lesson": "3"},
            follow=True,
        )
        self.assertContains(resp, "Installment milestone added.")
        added = Installment.objects.get(learner=student, label="Late fee test")
        self.assertEqual(added.amount_paise, 50050)

        # Deleting via another learner's endpoint must NOT delete this installment.
        other_url = reverse("office:installment_action", args=[self.learner.pk])
        self.client.post(other_url, {"action": "delete", "installment_id": str(added.pk)})
        self.assertTrue(Installment.objects.filter(pk=added.pk).exists())

        # Deleting via the owning learner succeeds.
        self.client.post(url, {"action": "delete", "installment_id": str(added.pk)})
        self.assertFalse(Installment.objects.filter(pk=added.pk).exists())

        # Regenerating default plan replaces milestones with exact total.
        self.client.post(url, {"action": "generate_default"})
        self.assertEqual(student.installments.count(), 2)

    def test_optional_gst_breakup_exact_paise_and_exempt_gov_fee(self):
        student = self._new_lead("plus", name="GST Learner", phone="9000033111")
        enrol_learner(student.pk, actor=self.admin)
        Charge.objects.create(
            learner=student,
            kind=Charge.Kind.SCHOOL,
            course_code="plus",
            label="Licence service",
            amount_paise=33333,
            charged_on=timezone.localdate(),
            request_key=f"fee-{uuid.uuid4().hex}",
            created_by=self.admin,
        )
        Charge.objects.create(
            learner=student,
            kind=Charge.Kind.GOV,
            course_code="plus",
            label="Government fee",
            amount_paise=150000,
            charged_on=timezone.localdate(),
            request_key=f"fee-{uuid.uuid4().hex}",
            created_by=self.admin,
        )
        before = ledger_totals(student)
        charges = list(student.charges.filter(voided_at__isnull=True))
        for rate in (5, 12, 18):
            data = gst_breakdown(charges, rate_pct=rate)
            self.assertEqual(data["exempt_paise"], 150000)
            self.assertEqual(
                data["base_paise"] + data["cgst_paise"] + data["sgst_paise"],
                data["taxable_gross_paise"],
            )
            self.assertEqual(data["taxable_gross_paise"] + data["exempt_paise"], before["charged_paise"])
            self.assertEqual(data["total_paise"], before["charged_paise"])

        resp = self.client.get(reverse("statement", args=[student.pk]) + "?gst=1&rate=18")
        self.assertContains(resp, "Optional inclusive GST breakup (18%)")
        self.assertContains(resp, "Exempt government fees")
        self.assertEqual(ledger_totals(student), before)
