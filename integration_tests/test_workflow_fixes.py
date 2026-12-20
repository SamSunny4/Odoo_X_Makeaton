"""Regression tests covering workflow-audit and loophole fixes."""
import json
import uuid
from datetime import date, datetime, time, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academy.models import EnrolmentFile, FamilyAccess, Fine, Fuel
from academy.operations import report_data
from core.models import Instructor, Learner, Vehicle
from office.models import Callback, Charge, LicenceRecord, Payment
from office.services import add_extra_charge, close_course_records, collections_overview, ledger_totals, reverse_payment, void_charge
from timetable import fleet, recovery, services
from timetable.models import (
    InstructorBlock,
    InstructorLeave,
    InstructorProfile,
    LeaveRequest,
    Lesson,
    ServiceLog,
    TestChecklist,
    VehicleOutage,
    VehicleProfile,
    WaitEntry,
)


def _aware(day, clock):
    return timezone.make_aware(datetime.combine(day, clock), timezone.get_current_timezone())


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class WorkflowLoopholeFixTests(TestCase):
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
        cls.day = timezone.localdate() + timedelta(days=3)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_demo_checkout_excluded_and_payment_reversal_charge_void(self):
        before = ledger_totals(self.learner)
        learner_client = Client()
        learner_client.force_login(self.learner.user)
        resp = learner_client.post(
            reverse("office:learner_pay", args=[self.learner.pk]),
            {"amount": "500", "mode": "upi", "request_key": f"lpy-{uuid.uuid4().hex}"},
            follow=True,
        )
        self.assertContains(resp, "Simulated demo checkout")
        self.assertEqual(ledger_totals(self.learner), before)
        self.assertTrue(Payment.objects.filter(learner=self.learner, status=Payment.Status.DEMO).exists())
        self.assertEqual(report_data(30)["courses"][1][1], sum(
            p.amount_paise for p in Payment.objects.filter(
                status=Payment.Status.CONFIRMED, learner__course_code="car"
            )
        ))

        confirmed = Payment.objects.create(
            learner=self.learner, amount_paise=10000, mode="cash",
            status=Payment.Status.CONFIRMED, paid_on=timezone.localdate(),
            request_key=f"pay-{uuid.uuid4().hex}", recorded_by=self.admin,
        )
        self.assertEqual(ledger_totals(self.learner)["collected_paise"], before["collected_paise"] + 10000)
        reverse_payment(confirmed.pk, "Duplicate entry", self.admin)
        self.assertEqual(ledger_totals(self.learner)["collected_paise"], before["collected_paise"])

        extra, _ = add_extra_charge_result = __import__(
            "office.services", fromlist=["add_extra_charge"]
        ).add_extra_charge(
            self.learner.pk, Charge.Kind.EXTRA, timezone.localdate(), f"ext-{uuid.uuid4().hex}", self.admin
        )
        void_charge(extra.pk, "Charged wrong learner", self.admin)
        self.assertEqual(ledger_totals(self.learner)["charged_paise"], before["charged_paise"])

    def test_withdrawal_cleans_lessons_waitlist_share_callbacks_and_blocks_guide(self):
        future = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
            date=self.day, start_time=time(7, 0),
        )
        WaitEntry.objects.create(learner=self.learner, day=self.day + timedelta(days=1))
        FamilyAccess.objects.create(
            learner=self.learner, token=uuid.uuid4(), expires=timezone.now() + timedelta(days=7)
        )
        cb = Callback.objects.create(
            learner=self.learner, reason="enquiry", due_date=timezone.localdate(),
            request_key=f"cb-{uuid.uuid4().hex}",
        )
        in_prog = Lesson.objects.create(
            learner=self.learner, instructor=self.i01, vehicle=self.car02,
            start=timezone.now() - timedelta(minutes=10),
            end=timezone.now() + timedelta(minutes=35),
            status="booked", purpose="practice",
        )
        summary = close_course_records(self.learner.pk, Learner.Exit.WITHDRAWN, actor=self.admin)
        self.assertEqual(summary["cancelled_future"], 2)
        self.assertEqual(summary["review_in_progress"], 1)
        future.refresh_from_db()
        in_prog.refresh_from_db()
        cb.refresh_from_db()
        self.assertEqual(future.status, Lesson.Status.CANCELLED)
        self.assertTrue(in_prog.outcome_review_needed)
        self.assertEqual(cb.outcome, Callback.Outcome.DECLINED)
        self.assertFalse(WaitEntry.objects.filter(learner=self.learner).exists())
        self.assertFalse(FamilyAccess.objects.filter(learner=self.learner).exists())

        with self.assertRaises(services.ScheduleError):
            services.complete_lesson(
                lesson_id=in_prog.pk, user=self.i01.user, skill="Turns", rating=4,
                note="Attempt", now=in_prog.end + timedelta(minutes=1),
            )
        learner_client = Client()
        learner_client.force_login(self.learner.user)
        self.assertRedirects(learner_client.get(reverse("licence_guide")), reverse("mock_test"))

    def test_proposal_preserves_original_and_test_date_until_accept(self):
        self.learner.course_code = "plus"
        self.learner.save(update_fields=["course_code"])
        rec, _ = LicenceRecord.objects.update_or_create(
            learner=self.learner,
            defaults={"ll_issue_date": timezone.localdate() - timedelta(days=40), "test_result": "pending"},
        )
        test_lesson = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
            date=self.day, start_time=time(7, 0), purpose="test",
        )
        rec.refresh_from_db()
        self.assertEqual(rec.test_date, self.day)

        new_day = self.day + timedelta(days=1)
        self.client.post(
            reverse("timetable:move", args=[test_lesson.pk]),
            {
                "instructor": self.i02.pk, "vehicle": self.car02.pk,
                "date": new_day.isoformat(), "start_time": "08:00",
                "version": test_lesson.updated_at.isoformat(),
                "return_date": self.day.isoformat(),
            },
        )
        test_lesson.refresh_from_db()
        rec.refresh_from_db()
        self.assertTrue(test_lesson.has_proposal)
        self.assertEqual(rec.test_date, self.day)

        # Decline keeps original booking and original test date.
        recovery.respond(test_lesson.pk, self.learner, test_lesson.updated_at, "decline", self.learner.user)
        test_lesson.refresh_from_db()
        rec.refresh_from_db()
        self.assertFalse(test_lesson.change_pending)
        self.assertEqual(test_lesson.status, Lesson.Status.BOOKED)
        self.assertEqual(timezone.localdate(test_lesson.start), self.day)
        self.assertEqual(rec.test_date, self.day)

        # Cancelling via school clears stale pending test date.
        services.cancel_lesson(lesson_id=test_lesson.pk, school=True, reason="School cancel")
        rec.refresh_from_db()
        self.assertIsNone(rec.test_date)

    def test_deactivation_flags_in_progress_and_office_outcome_works(self):
        lesson = Lesson.objects.create(
            learner=self.learner, instructor=self.i01, vehicle=self.car01,
            start=timezone.now() - timedelta(minutes=15),
            end=timezone.now() + timedelta(minutes=30),
            status="booked", purpose="practice",
        )
        LeaveRequest.objects.create(instructor=self.i01, date=self.day, status="pending")
        from core.access import disable
        from django.db import transaction
        with transaction.atomic():
            disable(self.i01)
        lesson.refresh_from_db()
        self.assertTrue(lesson.outcome_review_needed)
        self.assertFalse(LeaveRequest.objects.filter(instructor=self.i01, status="pending").exists())

        services.resolve_lesson_outcome(
            lesson_id=lesson.pk, outcome="absent", actor=self.admin, note="Learner no-show"
        )
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NO_SHOW)
        self.assertFalse(lesson.outcome_review_needed)

    def test_timed_outage_extended_by_breakdown_and_emergency_blocks_coach(self):
        now = timezone.now()
        later = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
            date=self.day, start_time=time(10, 0),
        )
        outage, _, _ = services.mark_vehicle_unavailable(
            vehicle_id=self.car01.pk, ends_at=now + timedelta(hours=2), reason="Tyre", now=now
        )
        self.assertIsNotNone(outage.ends_at)
        # Full breakdown overrides short timed outage and flags future lesson.
        updated, created, impacted = services.mark_vehicle_unavailable(
            vehicle_id=self.car01.pk, ends_at=None, reason="Engine seized", now=now
        )
        self.assertFalse(created)
        self.assertIsNone(updated.ends_at)
        self.assertIn(later.pk, [r.pk for r in impacted])

        services.close_outage(outage_id=updated.pk, now=now + timedelta(minutes=1))
        other = services.create_lesson(
            learner_id=self.peer.pk, instructor_id=self.i01.pk, vehicle_id=self.car02.pk,
            date=self.day, start_time=time(8, 0),
        )
        self.client.post(
            reverse("timetable:emergency", args=[other.pk]),
            {"version": other.updated_at.isoformat(), "not_started": "on", "return_date": self.day.isoformat()},
        )
        self.assertTrue(InstructorBlock.objects.filter(instructor=self.i01).exists())
        with self.assertRaisesMessage(services.ScheduleError, "unavailable"):
            services.create_lesson(
                learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car02.pk,
                date=self.day, start_time=time(8, 0),
            )

    def test_manual_learner_pickup_conflict_and_version_guard(self):
        self.learner.pickup_minutes = 20
        self.learner.save(update_fields=["pickup_minutes"])
        first = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
            date=self.day, start_time=time(7, 0),
        )
        with self.assertRaisesMessage(services.ScheduleError, "pickup"):
            services.create_lesson(
                learner_id=self.learner.pk, instructor_id=self.i02.pk, vehicle_id=self.car02.pk,
                date=self.day, start_time=time(7, 45),
            )
        stale_version = first.updated_at.isoformat()
        first.disruption_reason = "Edited elsewhere"
        first.save()
        resp = self.client.post(
            reverse("timetable:cancel", args=[first.pk]),
            {"version": stale_version, "return_date": self.day.isoformat()},
            follow=True,
        )
        self.assertContains(resp, "another tab")
        first.refresh_from_db()
        self.assertEqual(first.status, Lesson.Status.BOOKED)

    def test_service_fuel_fine_payroll_snapshot_and_reopen_completed(self):
        profile = self.car01.profile
        profile.next_service_due = timezone.localdate() - timedelta(days=4)
        profile.odometer_km = 10000
        profile.save()
        fleet.record_service_log(
            vehicle_id=self.car01.pk, service_date=timezone.localdate() - timedelta(days=3), odometer_km=10500,
            kind=ServiceLog.Kind.PERIODIC, cost_paise=250000, summary="Oil change", actor=self.admin,
        )
        profile.refresh_from_db()
        self.assertIsNone(profile.next_service_due)

        with self.assertRaisesMessage(services.ScheduleError, "lower than recorded history"):
            fleet.update_vehicle_profile(
                vehicle_id=self.car01.pk,
                data={
                    "transmission": profile.transmission, "fuel_type": profile.fuel_type,
                    "active": True, "odometer_km": 9000, "last_service_km": 8000,
                    "service_interval_km": 5000, "daily_cost_paise": 0,
                },
                actor=self.admin,
            )

        # Fuel dedup + avg_kmpl recalculation
        key = f"fuel-{uuid.uuid4().hex}"
        d1 = timezone.localdate() - timedelta(days=2)
        d2 = timezone.localdate() - timedelta(days=1)
        self.client.post(reverse("operations"), {
            "action": "fuel", "vehicle": self.car01.pk, "day": d1.isoformat(),
            "litres": "10", "odometer": "10600", "amount": "1000", "request_key": f"fuel-{uuid.uuid4().hex}",
        })
        for _ in range(2):
            self.client.post(reverse("operations"), {
                "action": "fuel", "vehicle": self.car01.pk, "day": d2.isoformat(),
                "litres": "10", "odometer": "10750", "amount": "1000", "request_key": key,
            })
        self.assertEqual(Fuel.objects.filter(request_key=key).count(), 1)
        profile.refresh_from_db()
        self.assertEqual(float(profile.avg_kmpl), 15.0)

        # Fine logged before completion auto-matches when lesson completes + rate snapshot stays fixed
        past_start = timezone.now() - timedelta(hours=3)
        past_end = past_start + timedelta(minutes=45)
        lesson = Lesson.objects.create(
            learner=self.learner, instructor=self.i01, vehicle=self.car01,
            start=past_start, end=past_end, status="booked", purpose="practice",
        )
        self.client.post(reverse("operations"), {
            "action": "fine", "vehicle": self.car01.pk, "amount": "500",
            "occurred": timezone.localtime(past_start + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M"),
            "request_key": f"fine-{uuid.uuid4().hex}",
        })
        fine = Fine.objects.get(vehicle=self.car01)
        self.assertIsNone(fine.lesson_id)
        InstructorProfile.objects.filter(instructor=self.i01).update(hourly_paise=30000)
        services.complete_lesson(
            lesson_id=lesson.pk, user=self.i01.user, skill="Signals", rating=5,
            note="Good", now=timezone.now(),
        )
        fine.refresh_from_db()
        self.assertEqual(fine.lesson_id, lesson.pk)
        pay_before = report_data(7)["total_pay"]
        InstructorProfile.objects.filter(instructor=self.i01).update(hourly_paise=90000)
        lesson.refresh_from_db()
        self.assertEqual(lesson.instructor_rate_paise, 30000)
        self.assertEqual(
            report_data(7)["service_total"], 250000
        )

        # Completed course with extra credit reopens automatically
        self.learner.course_exit = Learner.Exit.COMPLETED
        self.learner.save(update_fields=["course_exit"])
        with self.assertRaisesMessage(services.ScheduleError, "closed"):
            services.create_lesson(
                learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
                date=self.day, start_time=time(9, 0),
            )
        add_extra_charge(
            self.learner.pk, Charge.Kind.EXTRA, timezone.localdate(), f"ext-{uuid.uuid4().hex}", self.admin
        )
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.course_exit, "")

    def test_chatbox_dedup_evening_and_document_guards(self):
        anon = Client()
        state = {}
        for msg in ("Request a callback", "Kavya Rao", "0000009911", "Car Learner", "Evening", "No"):
            resp = anon.post(
                reverse("office:chat"),
                data=json.dumps({"message": msg, "state": state}),
                content_type="application/json",
            )
            self.assertEqual(resp.status_code, 200)
            state = resp.json()["state"]
        # Repeat final turn should not duplicate
        self.assertEqual(Learner.objects.filter(phone="0000009911").count(), 1)
        self.assertEqual(anon.session.get("web_enquiry"), Learner.objects.get(phone="0000009911").pk)

        # Signature cannot be removed; replacing ID resets id_seen
        learner_client = Client()
        learner_client.force_login(self.learner.user)
        learner_client.post(reverse("documents", args=[self.learner.pk]), {
            "kind": "signature", "name": self.learner.name, "consent": "yes",
        })
        learner_client.post(reverse("documents", args=[self.learner.pk]), {"kind": "signature", "remove": "yes"})
        self.assertTrue(EnrolmentFile.objects.filter(learner=self.learner, kind="signature").exists())
        LicenceRecord.objects.update_or_create(learner=self.learner, defaults={"id_seen": True})
        learner_client.post(reverse("documents", args=[self.learner.pk]), {
            "kind": "id", "proof": SimpleUploadedFile("id.pdf", b"%PDF-1.4 fictional"),
        })
        self.assertFalse(LicenceRecord.objects.get(learner=self.learner).id_seen)

    def test_followup_seven_items(self):
        from timetable.models import ContactAttempt
        from core.models import AccountAccess

        # 1. Legacy simulated payment classification helper
        legacy = Payment.objects.create(
            learner=self.learner, amount_paise=25000, mode="upi",
            status=Payment.Status.CONFIRMED, paid_on=timezone.localdate(),
            request_key=f"lpy-{uuid.uuid4().hex}", recorded_by=self.learner.user,
        )
        import importlib
        mod = importlib.import_module("office.migrations.0008_classify_legacy_demo_payments")
        from django.apps import apps
        mod.classify_legacy_demo_payments(apps, None)
        legacy.refresh_from_db()
        self.assertEqual(legacy.status, Payment.Status.DEMO)

        # 2. Admin slots move proposes (does not bypass confirmation), and expired proposal cannot be accepted
        lesson = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
            date=self.day, start_time=time(9, 0), require_login=True,
        )
        slot_url = reverse("slots", args=[self.learner.pk]) + f"?move={lesson.pk}&day={self.day.isoformat()}&after=10:00"
        opt = self.client.get(slot_url).context["options"][0]
        self.client.post(slot_url, {
            "version": lesson.updated_at.isoformat(),
            "choice": f"{opt['start']:%H%M}-{opt['coach'].pk}-{opt['car'].pk}",
        })
        lesson.refresh_from_db()
        self.assertTrue(lesson.has_proposal)
        self.assertEqual(timezone.localtime(lesson.start).time(), time(9, 0))
        msg = recovery.respond(
            lesson.pk, self.learner, lesson.updated_at, "accept", self.learner.user,
            now=lesson.end + timedelta(minutes=1),
        )
        self.assertIn("already started", msg)
        lesson.refresh_from_db()
        self.assertFalse(lesson.change_pending)

        # 3. Manual admin booking & waitlist reject coaches without active logins
        no_login = Instructor.objects.create(code="I99", name="No Login", shift_start=time(6), shift_end=time(13))
        InstructorProfile.objects.create(
            instructor=no_login, teaches_car=True, active=True,
            instructor_licence_seen=True, instructor_licence_valid_until=self.day + timedelta(days=30),
        )
        resp = self.client.post(
            reverse("timetable:book"),
            {
                "learner": self.peer.pk, "instructor": no_login.pk, "vehicle": self.car02.pk,
                "date": self.day.isoformat(), "start_time": "10:00", "return_date": self.day.isoformat(),
            },
            follow=True,
        )
        self.assertContains(resp, "active portal login")
        self.assertNotIn(no_login, services.instructor_choices(self.peer))

        # 4. Missing version is rejected on timetable cancel/move/release
        resp = self.client.post(
            reverse("timetable:cancel", args=[lesson.pk]),
            {"return_date": self.day.isoformat()},
            follow=True,
        )
        self.assertContains(resp, "another tab")
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)

        # 5. Unanswered call shows "No answer", not "Contacted", and stays in urgent alert count
        Lesson.objects.filter(pk=lesson.pk).update(
            change_pending=True, recovery_due=timezone.now() + timedelta(minutes=30)
        )
        ContactAttempt.objects.create(lesson=lesson, actor=self.admin, reached=False, note="Ring no answer")
        day_page = self.client.get(reverse("timetable:day"), {"date": self.day.isoformat()})
        self.assertContains(day_page, "No answer (1)")
        self.assertNotContains(day_page, "Reached (")
        alerts_json = self.client.get(reverse("schedule_updates")).json()
        self.assertIn("Unreached learners", alerts_json["notice"])

        # 6. Historical payroll backfill migration fills NULL rates
        past = Lesson.objects.create(
            learner=self.peer, instructor=self.i01, vehicle=self.car02,
            start=timezone.now() - timedelta(days=5), end=timezone.now() - timedelta(days=5) + timedelta(minutes=45),
            status="completed", purpose="practice", instructor_rate_paise=None,
        )
        bf = importlib.import_module("timetable.migrations.0013_backfill_lesson_rates")
        bf.backfill_lesson_rates(apps, None)
        past.refresh_from_db()
        self.assertIsNotNone(past.instructor_rate_paise)

        # 7. Onboarding tracks verification failures and invite delivery confirmation
        self.client.post(reverse("timetable:instructor_login", args=[no_login.pk]))
        no_login.profile.refresh_from_db()
        self.assertIn("Save a 10-digit", no_login.profile.onboarding_error)
        self.assertContains(
            self.client.get(reverse("timetable:instructors") + "?onboarding=needs_setup"),
            "I99",
        )
        no_login.profile.phone = "0000009988"
        no_login.profile.save(update_fields=["phone"])
        self.client.post(reverse("timetable:instructor_login", args=[no_login.pk]))
        no_login.refresh_from_db()
        self.client.post(reverse("timetable:instructor_confirm_delivery", args=[no_login.pk]))
        self.assertIsNotNone(AccountAccess.objects.get(user=no_login.user).delivered_at)

    def test_admin_scheduling_controls(self):
        from timetable.models import InstructorLeave

        # 1. Admin sees and can filter by instructor on slots finder for practice lessons.
        slot_page = self.client.get(
            reverse("slots", args=[self.learner.pk]) + f"?day={self.day.isoformat()}&coach={self.i02.pk}"
        )
        self.assertEqual(slot_page.status_code, 200)
        self.assertContains(slot_page, 'name="coach"')
        self.assertEqual(slot_page.context["preferred"], self.i02)
        self.learner.refresh_from_db()
        self.assertIsNone(self.learner.preferred_instructor_id)

        # 2. Admin can book a trial lesson from timetable:book using purpose=trial.
        trial_learner = Learner.objects.create(
            name="Trial Direct", phone="0000006611", stage="trial", course_code="car"
        )
        book_resp = self.client.post(
            reverse("timetable:book"),
            {
                "learner": trial_learner.pk,
                "purpose": "trial",
                "instructor": self.i01.pk,
                "vehicle": self.car01.pk,
                "date": self.day.isoformat(),
                "start_time": "08:00",
                "return_date": self.day.isoformat(),
            },
            follow=True,
        )
        self.assertContains(book_resp, "Lesson booked")
        trial_lesson = Lesson.objects.get(learner=trial_learner, purpose="trial")
        self.assertEqual(trial_lesson.instructor, self.i01)

        # 3. Admin can apply a move immediately with apply_now=yes (no stuck pending confirmation).
        lesson = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car01.pk,
            date=self.day, start_time=time(9, 0), require_login=True,
        )
        move_resp = self.client.post(
            reverse("timetable:move", args=[lesson.pk]),
            {
                "instructor": self.i02.pk,
                "vehicle": self.car02.pk,
                "date": self.day.isoformat(),
                "start_time": "10:00",
                "apply_now": "yes",
                "version": lesson.updated_at.isoformat(),
                "return_date": self.day.isoformat(),
            },
            follow=True,
        )
        self.assertContains(move_resp, "moved and confirmed")
        lesson.refresh_from_db()
        self.assertFalse(lesson.change_pending)
        self.assertEqual(lesson.instructor, self.i02)
        self.assertEqual(lesson.vehicle, self.car02)
        self.assertEqual(timezone.localtime(lesson.start).time(), time(10, 0))

        # 4. Admin can apply a move immediately from slots?move=... with apply_now=yes.
        slot_move_url = (
            reverse("slots", args=[self.learner.pk])
            + f"?move={lesson.pk}&day={self.day.isoformat()}&after=11:00"
        )
        slot_move_get = self.client.get(slot_move_url)
        self.assertContains(slot_move_get, 'name="apply_now"')
        opt = slot_move_get.context["options"][0]
        self.client.post(slot_move_url, {
            "version": lesson.updated_at.isoformat(),
            "choice": f"{opt['start']:%H%M}-{opt['coach'].pk}-{opt['car'].pk}",
            "apply_now": "yes",
        })
        lesson.refresh_from_db()
        self.assertFalse(lesson.change_pending)
        self.assertEqual(lesson.start, opt["start"])

        # 5. Admin can set preferred_instructor on learner record; partial POST preserves it.
        intake_url = reverse("office:intake_update", args=[self.learner.pk])
        self.client.post(intake_url, {
            "preferred_instructor": self.i02.pk,
            "course_code": self.learner.course_code,
            "preferred_time": "Morning",
            "pickup": "",
            "instructor_preference": "",
        })
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.preferred_instructor, self.i02)
        self.client.post(intake_url, {
            "course_code": self.learner.course_code,
            "preferred_time": "Afternoon",
            "pickup": "",
            "instructor_preference": "",
        })
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.preferred_instructor, self.i02)

        # Learner detail page shows upcoming lessons and Reschedule link.
        detail_page = self.client.get(reverse("office:detail", args=[self.learner.pk]))
        self.assertContains(detail_page, "Upcoming lessons (")
        self.assertContains(detail_page, f"?move={lesson.pk}")

        # 6. Admin can mark instructor leave directly from instructor_detail.
        inst_url = reverse("timetable:instructor_detail", args=[self.i01.pk])
        inst_page = self.client.get(inst_url)
        self.assertContains(inst_page, f"?instructor={self.i01.pk}")
        leave_resp = self.client.post(reverse("timetable:leave"), {
            "instructor": self.i01.pk,
            "date": self.day.isoformat(),
            "reason": "Personal",
            "next": "instructor",
        })
        self.assertRedirects(leave_resp, inst_url)
        self.assertTrue(InstructorLeave.objects.filter(instructor=self.i01, date=self.day).exists())
        trial_lesson.refresh_from_db()
        self.assertTrue(
            trial_lesson.status == Lesson.Status.NEEDS_RESCHEDULE
            or (trial_lesson.change_pending and trial_lesson.instructor_id != self.i01.pk)
        )

        # 7. Admin sees Withdraw proposal button in recovery panel on day.html.
        lesson.refresh_from_db()
        propose_resp = self.client.post(reverse("timetable:move", args=[lesson.pk]), {
            "instructor": self.i02.pk,
            "vehicle": self.car02.pk,
            "date": (self.day + timedelta(days=1)).isoformat(),
            "start_time": "10:00",
            "version": lesson.updated_at.isoformat(),
            "return_date": self.day.isoformat(),
        })
        self.assertEqual(propose_resp.status_code, 302)
        lesson.refresh_from_db()
        self.assertTrue(lesson.has_proposal)
        day_page = self.client.get(reverse("timetable:day"), {"date": (self.day + timedelta(days=1)).isoformat()})
        self.assertContains(day_page, "Withdraw proposal")

