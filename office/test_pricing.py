from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.courses import COURSES
from core.models import Learner
from office.models import Charge, CourseSetting, SchoolFeeSetting
from office.pricing import get_courses, get_fee_settings
from office.services import add_extra_charge, enrol_learner
from timetable.services import _credit_totals

User = get_user_model()


class AdminPricingSettingsTests(TestCase):
    def setUp(self):
        self.admin_group, _ = Group.objects.get_or_create(name="admin")
        self.learner_group, _ = Group.objects.get_or_create(name="learner")
        self.admin = User.objects.create_user(username="office_admin", password="pw")
        self.admin.groups.add(self.admin_group)
        self.student_user = User.objects.create_user(username="student_1", password="pw")
        self.student_user.groups.add(self.learner_group)
        self.learner = Learner.objects.create(
            user=self.student_user,
            name="Aarav Demo",
            phone="0000000111",
            course_code="car",
            stage=Learner.Stage.ENQUIRY,
        )

    def _post_payload(self, **overrides):
        data = {}
        for code, info in COURSES.items():
            data[f"label_{code}"] = info["label"]
            data[f"included_{code}"] = str(info["included"])
            data[f"minutes_{code}"] = str(info["minutes"])
            data[f"price_{code}"] = str(info["price_paise"] // 100)
            data[f"inclusions_{code}"] = info["inclusions"]
        data["extra_lesson_rupees"] = "450"
        data["free_cancel_hours"] = "3"
        data.update(overrides)
        return data

    def test_settings_requires_admin(self):
        self.client.force_login(self.student_user)
        resp = self.client.get(reverse("office:settings"))
        self.assertEqual(resp.status_code, 403)

    @override_settings(AI_CALLING_ENABLED=True, GEMINI_API_KEY="")
    def test_live_rates_are_consistent_across_enquiry_chat_voice_and_addons(self):
        from office.ai_brain import build_system_prompt
        from office.forms import ExtraChargeForm

        self.client.force_login(self.admin)
        self.client.post(reverse("office:settings"), self._post_payload(
            price_car="8000.50", included_car="25", minutes_car="55",
            free_cancel_hours="4", extra_lesson_rupees="500.25",
        ))
        self.client.logout()
        self.assertContains(self.client.get(reverse("office:landing")), "₹8,000.50")
        self.assertIn("₹500.25", str(ExtraChargeForm(course_code="car")["kind"]))

        def ask(endpoint, text):
            response = self.client.post(reverse("office:" + endpoint), {"message": text},
                                        content_type="application/json")
            return response.json()["reply"]

        self.assertIn("8,000.50 rupees for 25 lessons of 55 minutes", ask("ai_call", "Car Learner fee?"))
        self.assertIn("4 hours", ask("ai_call", "Cancellation policy?"))
        self.assertIn("₹9,001", ask("chat", "Car learner with 2 extra lessons"))
        self.assertIn("4 hours", ask("chat", "Cancellation policy?"))
        prompt = build_system_prompt()
        self.assertIn("₹8,000.50", prompt)
        self.assertNotIn("₹7,500", prompt)

    def test_settings_totals_include_accounts_beyond_first_150(self):
        Learner.objects.bulk_create([
            Learner(name=f"Student {i}", phone=f"000001{i:04d}",
                    course_code="car", stage=Learner.Stage.ENROLLED)
            for i in range(151)
        ])
        self.client.force_login(self.admin)
        response = self.client.get(reverse("office:settings"))
        self.assertEqual(response.context["enrolled_count"], 151)
        self.assertEqual(response.context["total_available_credits"], 151 * COURSES["car"]["included"])

    def test_admin_can_update_fees_and_default_credits(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse("office:settings"),
            self._post_payload(
                included_car="25",
                price_car="8200",
                extra_lesson_rupees="525",
                free_cancel_hours="6",
            ),
        )
        self.assertRedirects(resp, reverse("office:settings"))
        courses = get_courses()
        self.assertEqual(courses["car"]["included"], 25)
        self.assertEqual(courses["car"]["price_paise"], 820000)
        fees = get_fee_settings()
        self.assertEqual(fees["extra_lesson_paise"], 52500)
        self.assertEqual(fees["free_cancel_hours"], 6)

        # New enrolment and extra lesson charge pick up live settings.
        learner, charge, created = enrol_learner(self.learner.pk, actor=self.admin)
        self.assertTrue(created)
        self.assertEqual(charge.amount_paise, 820000)
        self.assertEqual(_credit_totals(learner)["available"], 25)

        extra, _ = add_extra_charge(
            learner.pk, Charge.Kind.EXTRA, timezone.localdate(), "extra-test-0001", actor=self.admin
        )
        self.assertEqual(extra.amount_paise, 52500)

        # Reset restores defaults.
        resp = self.client.post(reverse("office:settings"), {"action": "reset"})
        self.assertRedirects(resp, reverse("office:settings"))
        self.assertEqual(CourseSetting.objects.count(), 0)
        self.assertEqual(SchoolFeeSetting.objects.count(), 0)
        self.assertEqual(get_courses()["car"]["included"], COURSES["car"]["included"])

    def test_admin_credit_control_adjusts_and_guards_bounds(self):
        enrol_learner(self.learner.pk, actor=self.admin)
        self.client.force_login(self.admin)

        resp = self.client.post(
            reverse("office:credit_adjust"),
            {"learner_id": self.learner.pk, "delta": "3"},
        )
        self.assertRedirects(resp, reverse("office:settings"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 3)

        # Cannot deduct more than added credits.
        resp = self.client.post(
            reverse("office:credit_adjust"),
            {"learner_id": self.learner.pk, "delta": "-5"},
        )
        self.assertRedirects(resp, reverse("office:settings"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 3)

        # Valid deduction succeeds.
        resp = self.client.post(
            reverse("office:credit_adjust"),
            {"learner_id": self.learner.pk, "delta": "-2"},
        )
        self.assertRedirects(resp, reverse("office:settings"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 1)

    def test_admin_can_set_exact_available_credits(self):
        enrol_learner(self.learner.pk, actor=self.admin)
        self.client.force_login(self.admin)
        base_included = COURSES["car"]["included"]

        resp = self.client.post(
            reverse("office:credit_adjust"),
            {
                "learner_id": self.learner.pk,
                "mode": "set",
                "target_available": str(base_included + 4),
                "reason": "Holiday makeup",
            },
        )
        self.assertRedirects(resp, reverse("office:settings"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 4)
        self.assertEqual(_credit_totals(self.learner)["available"], base_included + 4)

        # Setting back to default clears added credits to 0.
        resp = self.client.post(
            reverse("office:credit_adjust"),
            {
                "learner_id": self.learner.pk,
                "mode": "set",
                "target_available": str(base_included),
            },
        )
        self.assertRedirects(resp, reverse("office:settings"))
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 0)

    def test_multi_course_enrolment_combo_discount_and_per_course_extras(self):
        from datetime import time, timedelta
        from core.models import CourseEnrolment, Instructor, Vehicle
        from timetable import services as tt
        from timetable.models import InstructorProfile, Lesson, VehicleProfile

        # Configure per-course extra lesson fees and a ₹500 combo discount.
        self.client.force_login(self.admin)
        settings_resp = self.client.post(
            reverse("office:settings"),
            self._post_payload(
                extra_price_two="300",
                extra_price_car="550",
                extra_price_plus="600",
                combo_discount_rupees="500",
            ),
        )
        self.assertRedirects(settings_resp, reverse("office:settings"))
        # Invalid combo discount >= lowest full course fee (₹3,500) is rejected.
        bad_combo = self.client.post(
            reverse("office:settings"),
            self._post_payload(combo_discount_rupees="3500"),
        )
        self.assertEqual(bad_combo.status_code, 400)
        # Simultaneously raising price_two and setting combo_discount below new price succeeds.
        both_resp = self.client.post(
            reverse("office:settings"),
            self._post_payload(price_two="4000", combo_discount_rupees="3600"),
        )
        self.assertRedirects(both_resp, reverse("office:settings"))
        self.client.post(
            reverse("office:settings"),
            self._post_payload(
                extra_price_two="300",
                extra_price_car="550",
                extra_price_plus="600",
                combo_discount_rupees="500",
            ),
        )

        # Enrol learner in Two-Wheeler first (₹3,500, 10 credits).
        self.learner.course_code = "two"
        self.learner.save(update_fields=["course_code"])
        _, primary_charge, _ = enrol_learner(self.learner.pk, actor=self.admin)
        self.assertEqual(primary_charge.amount_paise, 350000)

        # Now add Car Learner on the SAME user/learner account (₹7,500 - ₹500 combo = ₹7,000).
        enrol_url = reverse("office:enrol_course", args=[self.learner.pk])
        add_resp = self.client.post(enrol_url, {
            "course_code": "car",
            "request_key": "enr2-car-test-0001",
        }, follow=True)
        self.assertContains(add_resp, "Combo discount applied")
        self.assertEqual(User.objects.filter(pk=self.student_user.pk).count(), 1)
        car_enr = CourseEnrolment.objects.get(learner=self.learner, course_code="car")
        self.assertFalse(car_enr.is_primary)
        self.assertEqual(car_enr.discount_paise, 50000)
        self.assertEqual(car_enr.price_charged_paise, 700000)
        car_charge = Charge.objects.get(learner=self.learner, kind=Charge.Kind.INITIAL, course_code="car")
        self.assertEqual(car_charge.amount_paise, 700000)

        # Duplicate request / duplicate course enrolment is blocked cleanly.
        self.client.post(enrol_url, {"course_code": "car", "request_key": "enr2-car-test-0001"})
        self.assertEqual(CourseEnrolment.objects.filter(learner=self.learner, course_code="car").count(), 1)
        self.client.post(enrol_url, {"course_code": "car", "request_key": "enr2-car-test-0002"})
        self.assertEqual(Charge.objects.filter(learner=self.learner, course_code="car", kind=Charge.Kind.INITIAL).count(), 1)

        # Per-course extra lesson fees: ₹300 for Two-Wheeler, ₹550 for Car Learner.
        two_extra, _ = add_extra_charge(
            self.learner.pk, Charge.Kind.EXTRA, timezone.localdate(), "ext-two-0001",
            actor=self.admin, course_code="two",
        )
        car_extra, _ = add_extra_charge(
            self.learner.pk, Charge.Kind.EXTRA, timezone.localdate(), "ext-car-0001",
            actor=self.admin, course_code="car",
        )
        self.assertEqual(two_extra.amount_paise, 30000)
        self.assertEqual(car_extra.amount_paise, 55000)
        self.learner.refresh_from_db()
        car_enr.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 1)
        self.assertEqual(car_enr.added_credits, 1)

        # Adding Refresher does NOT receive the combo discount.
        add_ref = self.client.post(enrol_url, {
            "course_code": "refresh",
            "request_key": "enr2-ref-test-0001",
        })
        self.assertRedirects(add_ref, reverse("office:detail", args=[self.learner.pk]))
        ref_enr = CourseEnrolment.objects.get(learner=self.learner, course_code="refresh")
        self.assertEqual(ref_enr.discount_paise, 0)
        self.assertEqual(ref_enr.price_charged_paise, COURSES["refresh"]["price_paise"])

        # Adjusting credits for secondary course via settings isolates primary vs secondary.
        self.client.post(reverse("office:credit_adjust"), {
            "learner_id": f"{self.learner.pk}:{car_enr.pk}",
            "mode": "delta",
            "delta": "2",
        })
        self.learner.refresh_from_db()
        car_enr.refresh_from_db()
        self.assertEqual(self.learner.added_credits, 1)
        self.assertEqual(car_enr.added_credits, 3)

        # Voiding the secondary car extra decrements ONLY car_enr.added_credits.
        self.client.post(reverse("office:void_charge", args=[car_extra.pk]), {"reason": "mistake"})
        car_enr.refresh_from_db()
        self.assertEqual(car_enr.added_credits, 2)

        # Credits and bookings stay isolated per course while preventing time overlaps.
        day = timezone.localdate() + timedelta(days=2)
        coach = Instructor.objects.create(code="I50", name="Combo Coach", shift_start=time(6), shift_end=time(20))
        InstructorProfile.objects.create(
            instructor=coach, teaches_car=True, teaches_scooter=True, active=True,
            instructor_licence_seen=True, instructor_licence_valid_until=day + timedelta(days=60),
        )
        scooter = Vehicle.objects.create(code="SC50", kind="scooter")
        VehicleProfile.objects.create(vehicle=scooter, active=True, insurance_valid_until=day + timedelta(days=60))
        car = Vehicle.objects.create(code="CR50", kind="car")
        VehicleProfile.objects.create(
            vehicle=car, active=True, dual_control_fitted=True, insurance_valid_until=day + timedelta(days=60)
        )
        scooter_lesson = tt.create_lesson(
            learner_id=self.learner.pk, instructor_id=coach.pk, vehicle_id=scooter.pk,
            date=day, start_time=time(7, 0), course_code="two",
        )
        self.assertEqual(scooter_lesson.effective_course_code, "two")
        with self.assertRaisesMessage(tt.ScheduleError, "already has a lesson"):
            tt.create_lesson(
                learner_id=self.learner.pk, instructor_id=coach.pk, vehicle_id=car.pk,
                date=day, start_time=time(7, 15), course_code="car",
            )
        # Non-overlapping car lesson auto-matches the car enrolment even when course_code is omitted.
        car_lesson = tt.create_lesson(
            learner_id=self.learner.pk, instructor_id=coach.pk, vehicle_id=car.pk,
            date=day, start_time=time(8, 0),
        )
        self.assertEqual(car_lesson.enrolment_id, car_enr.pk)
        self.assertEqual(tt._credit_totals(self.learner)["reserved"], 1)
        self.assertEqual(tt._credit_totals(self.learner, enrolment=car_enr)["reserved"], 1)

        # Learner home and lesson card show both courses.
        self.client.force_login(self.student_user)
        home_page = self.client.get(reverse("home"))
        self.assertContains(home_page, "Two-Wheeler")
        self.assertContains(home_page, "Car Learner")
        card_page = self.client.get(reverse("lesson_card", args=[self.learner.pk]) + "?course=car")
        self.assertContains(card_page, "Clutch control")

        # Admin upgrades secondary Car Learner -> Car + Licence paying ONLY the difference.
        # Combo discount (₹500) is preserved: ₹7,500 basis vs ₹10,500 target -> diff ₹3,000 (₹10,000 total).
        self.client.force_login(self.admin)
        upg_resp = self.client.post(
            reverse("office:upgrade_course", args=[self.learner.pk]),
            {"enrolment_id": car_enr.pk, "request_key": "upg-car-to-plus-001"},
            follow=True,
        )
        self.assertContains(upg_resp, "Upgraded Car Learner to Car + Licence")
        car_enr.refresh_from_db()
        self.assertEqual(car_enr.course_code, "plus")
        self.assertEqual(car_enr.upgraded_from_code, "car")
        upg_charge = Charge.objects.get(learner=self.learner, kind=Charge.Kind.UPGRADE)
        self.assertEqual(upg_charge.amount_paise, 300000)
        self.assertTrue(Lesson.objects.filter(pk=car_lesson.pk, enrolment=car_enr).exists())
        # Primary Two-Wheeler stays unchanged.
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.course_code, "two")

        # Voiding an old 'car' extra charge after secondary car->plus upgrade decrements car_enr, NOT primary!
        car_extra_2 = Charge.objects.create(
            learner=self.learner,
            kind=Charge.Kind.EXTRA,
            course_code="car",
            label="Pre-upgrade car extra",
            amount_paise=55000,
            charged_on=timezone.localdate(),
            request_key="ext-car-pre-upg-001",
            created_by=self.admin,
        )
        CourseEnrolment.objects.filter(pk=car_enr.pk).update(added_credits=car_enr.added_credits + 1)
        car_enr.refresh_from_db()
        primary_before = self.learner.added_credits
        secondary_before = car_enr.added_credits
        self.client.post(reverse("office:void_charge", args=[car_extra_2.pk]), {"reason": "post-upgrade void"})
        self.learner.refresh_from_db()
        car_enr.refresh_from_db()
        self.assertEqual(self.learner.added_credits, primary_before)
        self.assertEqual(car_enr.added_credits, secondary_before - 1)

        # Tampered enrolment_id in credit_adjust returns clean redirect (no 500).
        bad_enr_resp = self.client.post(reverse("office:credit_adjust"), {
            "learner_id": f"{self.learner.pk}:999999", "mode": "delta", "delta": "1",
        })
        self.assertRedirects(bad_enr_resp, reverse("office:settings"))

        # Per-course revenue & collections allocate payments FIFO across courses (not all to primary 'two').
        from office.services import collections_overview, record_payment, installment_status
        from office.models import Payment, Installment
        from academy.operations import report_data
        record_payment(
            self.learner.pk, 350000 + 200000, Payment.Mode.UPI, timezone.localdate(),
            "pay-fifo-multi-001", actor=self.admin,
        )
        ov = collections_overview()
        by_code = {r["code"]: r for r in ov["course_rows"]}
        self.assertEqual(by_code["two"]["collected_paise"], 350000)
        self.assertEqual(by_code["car"]["collected_paise"], 200000)
        rep = report_data(7)
        rep_by_label = dict(rep["courses"])
        self.assertEqual(rep_by_label["Two-Wheeler"], 350000)
        self.assertEqual(rep_by_label["Car Learner"], 200000)

        # Installment lesson-count trigger is scoped per course (completed 'two' lessons do NOT trigger 'car').
        Installment.objects.all().delete()
        plus_inst = Installment.objects.create(
            learner=self.learner, course_code="plus", label="Plus before Lesson 2",
            amount_paise=100000, due_date=timezone.localdate() + timedelta(days=30), before_lesson=2,
        )
        Lesson.objects.create(
            learner=self.learner, instructor=coach, vehicle=scooter,
            start=timezone.now() - timedelta(days=2),
            end=timezone.now() - timedelta(days=2) + timedelta(minutes=30),
            status=Lesson.Status.COMPLETED, purpose="practice",
        )
        inst_row = installment_status(self.learner, collected_paise=0)["rows"][0]
        self.assertEqual(inst_row["installment"].pk, plus_inst.pk)
        self.assertFalse(inst_row["due_by_lesson"])
        self.assertEqual(inst_row["state"], "upcoming")

        # Completing primary course keeps photo & secondary course usable, and dropping secondary leaves primary open.
        from academy.models import EnrolmentFile
        from academy.portraits import save_photo
        from django.conf import settings
        photo_bytes = (settings.BASE_DIR / "core" / "demo_portraits" / "01.jpg").read_bytes()
        save_photo(self.learner, photo_bytes)
        from office.services import close_course_records, close_single_course_enrolment
        close_summary = close_course_records(self.learner.pk, "completed", actor=self.admin)
        self.assertTrue(close_summary["photo_kept"])
        self.assertTrue(EnrolmentFile.objects.filter(learner=self.learner, kind="photo").exists())
        # Student home still shows active secondary course CTA and Reserve familiar test car appears on detail.
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse("home")), "Book a lesson")
        self.assertContains(self.client.get(reverse("office:detail", args=[self.learner.pk])), "Reserve familiar test car")
        self.client.force_login(self.admin)
        # Dropping the secondary 'plus' course cancels car_lesson without touching primary or photo.
        drop_sum = close_single_course_enrolment(self.learner.pk, car_enr.pk, "withdrawn", actor=self.admin)
        self.assertEqual(drop_sum["cancelled_future"], 1)
        car_lesson.refresh_from_db()
        self.assertEqual(car_lesson.status, Lesson.Status.CANCELLED)

        # AI voice/prompt include combo discount and per-course extra lesson fees.
        from office.ai_brain import _live_pricing_text, voice_faq
        self.assertIn("Two-Wheeler: 300 rupees", voice_faq()["extra"])
        self.assertIn("500 rupees off", voice_faq()["courses"])
        self.assertIn("Combo discount", _live_pricing_text())

        # Landing page displays combo discount banner.
        self.assertContains(self.client.get(reverse("office:landing")), "Multi-course offer")

        # ExtraChargeForm rejects mismatched kind/course_code pair.
        from office.forms import ExtraChargeForm
        bad_extra_form = ExtraChargeForm(
            data={"kind": "extra", "course_code": "refresh", "charged_on": timezone.localdate().isoformat(), "request_key": "bad-extra-0001"},
            course_codes=["two", "refresh"],
        )
        self.assertFalse(bad_extra_form.is_valid())
        self.assertIn("kind", bad_extra_form.errors)

        # Leave on proposed_instructor clears pending move proposals while preserving original booking.
        from timetable import recovery
        from timetable.models import InstructorLeave
        orig_lesson = tt.create_lesson(
            learner_id=self.learner.pk, instructor_id=coach.pk, vehicle_id=car.pk,
            date=day + timedelta(days=1), start_time=time(9, 0), course_code="refresh",
        )
        coach2 = Instructor.objects.create(code="I51", name="Leave Coach", shift_start=time(6), shift_end=time(20))
        InstructorProfile.objects.create(
            instructor=coach2, teaches_car=True, teaches_scooter=True, active=True,
            instructor_licence_seen=True, instructor_licence_valid_until=day + timedelta(days=60),
        )
        tt.move_lesson(
            lesson_id=orig_lesson.pk, instructor_id=coach2.pk, vehicle_id=car.pk,
            date=day + timedelta(days=2), start_time=time(10, 0), propose=True, actor=self.admin,
        )
        orig_lesson.refresh_from_db()
        self.assertTrue(orig_lesson.has_proposal)
        tt.mark_instructor_leave(instructor_id=coach2.pk, date=day + timedelta(days=2), reason="Sick", actor=self.admin)
        orig_lesson.refresh_from_db()
        self.assertFalse(orig_lesson.has_proposal)
        self.assertEqual(orig_lesson.status, Lesson.Status.BOOKED)
        # Sweep also catches direct InstructorLeave rows on confirmed future lessons.
        InstructorLeave.objects.create(instructor=coach, date=day + timedelta(days=1), reason="Direct")
        recovery.sweep(scope={"pk": orig_lesson.pk})
        orig_lesson.refresh_from_db()
        self.assertEqual(orig_lesson.status, Lesson.Status.NEEDS_RESCHEDULE)

    def test_primary_car_learner_upgrade_to_plus_charges_difference(self):
        enrol_learner(self.learner.pk, actor=self.admin)
        self.learner.added_credits = 2
        self.learner.save(update_fields=["added_credits"])
        self.client.force_login(self.admin)

        resp = self.client.post(
            reverse("office:upgrade_course", args=[self.learner.pk]),
            {"request_key": "upg-primary-0001"},
            follow=True,
        )
        self.assertContains(resp, "₹3,000")
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.course_code, "plus")
        self.assertEqual(self.learner.added_credits, 2)
        upg_charge = Charge.objects.get(learner=self.learner, kind=Charge.Kind.UPGRADE)
        self.assertEqual(upg_charge.amount_paise, 300000)
        # Re-posting upgrade does not duplicate the charge.
        self.client.post(
            reverse("office:upgrade_course", args=[self.learner.pk]),
            {"request_key": "upg-primary-0002"},
        )
        self.assertEqual(Charge.objects.filter(learner=self.learner, kind=Charge.Kind.UPGRADE).count(), 1)

    def test_milestones_belong_to_the_selected_enrolment(self):
        from academy.lesson_card import build_lesson_card
        from academy.models import SkillMilestone
        from office.services import enrol_additional_course

        learner, _, _ = enrol_learner(self.learner.pk, actor=self.admin)
        refresher, _, _ = enrol_additional_course(learner.pk, "refresh", actor=self.admin)
        self.client.force_login(self.admin)
        response = self.client.post(reverse("lesson_card", args=[learner.pk]), {
            "course_code": "refresh", "code": "parking_reversing", "status": "test_ready",
        })
        self.assertEqual(response.status_code, 302)
        milestone = SkillMilestone.objects.get(learner=learner, code="parking_reversing")
        self.assertEqual(milestone.secondary_enrolment, refresher)
        self.assertEqual(build_lesson_card(learner, course_code="car")["readiness"]["skills_ready"], 0)
        self.assertEqual(build_lesson_card(learner, course_code="refresh")["readiness"]["skills_ready"], 1)

    def test_pass_and_certificate_belong_to_secondary_licence_course(self):
        from datetime import timedelta
        from office.services import enrol_additional_course

        self.learner.course_code = "two"
        self.learner.save()
        learner, _, _ = enrol_learner(self.learner.pk, actor=self.admin)
        plus, _, _ = enrol_additional_course(learner.pk, "plus", actor=self.admin)
        self.client.force_login(self.admin)
        day = timezone.localdate()
        result = self.client.post(reverse("office:licence", args=[learner.pk]), {
            "ll_issue_date": day - timedelta(days=43), "test_date": day, "test_result": "pass",
        })
        self.assertEqual(result.status_code, 302)
        learner.refresh_from_db()
        plus.refresh_from_db()
        self.assertEqual(learner.course_exit, "")
        self.assertEqual(plus.course_exit, "completed")
        url = reverse("certificate", args=[learner.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertContains(self.client.get(url + "?course=plus"), "Car + Licence")

    def test_waitlist_open_until_last_enrolment_closes(self):
        from office.services import close_course_records, close_single_course_enrolment, enrol_additional_course
        from timetable.models import WaitEntry
        from timetable.forms import BookingForm

        learner, _, _ = enrol_learner(self.learner.pk, actor=self.admin)
        two, _, _ = enrol_additional_course(learner.pk, "two", actor=self.admin)
        close_course_records(learner.pk, "completed", actor=self.admin)
        self.assertTrue(BookingForm().fields["learner"].queryset.filter(pk=learner.pk).exists())
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse("timetable:day")), "Practice waitlist")
        self.client.post(reverse("timetable:waitlist"), {"day": timezone.localdate()})
        self.assertTrue(WaitEntry.objects.filter(learner=learner).exists())
        close_single_course_enrolment(learner.pk, two.pk, "withdrawn", actor=self.admin)
        self.assertFalse(WaitEntry.objects.filter(learner=learner).exists())

    def test_chat_quotes_course_specific_rates_and_combo(self):
        from chatbox.assistant import reply_to_message
        courses = get_courses()
        courses["two"]["extra_lesson_paise"] = 30000
        courses["car"]["extra_lesson_paise"] = 55000
        reply = reply_to_message("What is the combo discount?", courses=courses, combo_paise=50000)
        self.assertIn("₹10,500", reply["reply"])
        reply = reply_to_message("Compare all courses", courses=courses)
        self.assertIn("Two-Wheeler ₹300", reply["reply"])
        self.assertIn("Car Learner ₹550", reply["reply"])
