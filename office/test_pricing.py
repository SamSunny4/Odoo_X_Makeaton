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
