from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.courses import COURSES
from core.models import Learner

from .models import Charge, LicenceRecord, Payment
from .seed import seed as office_seed
from .services import (
    add_extra_charge,
    add_six_calendar_months,
    collections_overview,
    enrol_learner,
    ledger_totals,
    licence_status,
    summary,
)
from .validators import parse_rupees_to_paise


class OfficeBaseTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        with TemporaryDirectory() as directory, override_settings(
            LOCAL_DIR=Path(directory), DEMO_DATABASE=connection.settings_dict["NAME"]
        ):
            call_command("seed_demo", stdout=StringIO())
        cls.admin = User.objects.get(username="office_demo")
        cls.coach = User.objects.get(username="coach_demo")
        cls.learner_user = User.objects.get(username="learner_demo")
        cls.demo_learner = Learner.objects.get(user=cls.learner_user)
        cls.peer = Learner.objects.get(name="Demo Peer")
        cls.trial = Learner.objects.get(name="Demo Trial")


class PublicAndIntakeTests(OfficeBaseTestCase):
    def test_landing_shows_all_four_courses(self):
        response = self.client.get(reverse("office:landing"))
        self.assertEqual(response.status_code, 200)
        for course in COURSES.values():
            self.assertContains(response, course["label"])
            self.assertContains(response, f"{course['minutes']} min")
            self.assertContains(response, course["inclusions"])
        self.assertContains(response, "₹3,500")
        self.assertContains(response, "₹7,500")
        self.assertContains(response, "₹10,500")
        self.assertContains(response, "₹700")

    def test_public_enquiry_forces_web_and_enquiry_without_echoing_existing(self):
        before = Learner.objects.count()
        response = self.client.post(
            reverse("office:enquiry"),
            {
                "name": "Demo Learner",
                "phone": "0000000001",
                "course_code": "plus",
                "preferred_time": "Morning 7 AM",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Learner.objects.count(), before + 1)
        created = Learner.objects.latest("pk")
        self.assertEqual(created.source, Learner.Source.WEB)
        self.assertEqual(created.stage, Learner.Stage.ENQUIRY)
        self.assertIsNone(created.user)
        self.assertEqual(created.added_credits, 0)
        # Must not disclose existing Demo Learner balance or office record details.
        self.assertNotContains(response, "Balance due")
        self.assertNotContains(response, "Demo Gate 1")

    def test_public_enquiry_rejects_forged_sensitive_and_file_inputs(self):
        before = Learner.objects.count()
        bad_payloads = [
            {
                "name": "Demo Bad",
                "phone": "0000000201",
                "course_code": "car",
                "role": "admin",
            },
            {
                "name": "Demo Bad",
                "phone": "0000000202",
                "course_code": "car",
                "added_credits": "99",
            },
            {
                "name": "Demo Bad",
                "phone": "0000000203",
                "course_code": "car",
                "stage": "enrolled",
            },
            {
                "name": "Demo Bad",
                "phone": "0000000204",
                "course_code": "car",
                "id_number": "123456789012",
            },
            {
                "name": "Demo Bad",
                "phone": "0000000205",
                "course_code": "car",
                "file": SimpleUploadedFile("id.txt", b"fake"),
            },
            {
                "name": "Demo Bad 1234 5678 9012",
                "phone": "0000000206",
                "course_code": "car",
            },
            {
                "name": "Demo Bad ABCDE1234F",
                "phone": "0000000207",
                "course_code": "car",
            },
            {
                "name": "Demo Bad",
                "phone": "0000000208",
                "course_code": "car",
                "preferred_time": "4111 1111 1111 1111",
            },
            {
                "name": "Demo Bad",
                "phone": "0000000209",
                "course_code": "car",
                "preferred_time": "MH1220261234567",
            },
        ]
        for payload in bad_payloads:
            with self.subTest(payload=list(payload.keys())):
                response = self.client.post(reverse("office:enquiry"), payload)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Learner.objects.count(), before)

    def test_staff_offline_lead_search_trial_and_idempotent_enrolment(self):
        self.client.force_login(self.admin)

        # Create offline lead with source=call
        resp = self.client.post(
            reverse("office:lead_create"),
            {
                "name": "Demo Meera",
                "phone": "0000000501",
                "source": "call",
                "course_code": "car",
                "has_ll": "on",
                "preferred_time": "Morning 8 AM",
                "pickup": "Demo Park Gate",
                "instructor_preference": "Woman instructor",
            },
        )
        lead = Learner.objects.get(phone="0000000501")
        self.assertRedirects(resp, reverse("office:detail", args=[lead.pk]))
        self.assertEqual(lead.source, Learner.Source.CALL)
        self.assertEqual(lead.stage, Learner.Stage.ENQUIRY)

        # Search via POST finds the lead; GET query string is ignored with warning
        get_search = self.client.get(reverse("office:index") + "?q=Meera")
        self.assertContains(get_search, "URL search queries are ignored")
        post_search = self.client.post(reverse("office:index"), {"q": "0000000501"})
        self.assertEqual(post_search.status_code, 200)
        self.assertContains(post_search, "Demo Meera")
        self.assertNotContains(post_search, "Demo Peer")

        # Mark trial: no charge, no credits
        trial_resp = self.client.post(
            reverse("office:stage", args=[lead.pk]), {"action": "mark_trial"}
        )
        self.assertRedirects(trial_resp, reverse("office:detail", args=[lead.pk]))
        lead.refresh_from_db()
        self.assertEqual(lead.stage, Learner.Stage.TRIAL)
        self.assertEqual(Charge.objects.filter(learner=lead).count(), 0)
        self.assertEqual(lead.added_credits, 0)

        # Enrol twice with same key and once with a different key: still one initial charge
        for key in ("enrol-key-0001", "enrol-key-0001", "enrol-key-0002"):
            enrol_resp = self.client.post(
                reverse("office:stage", args=[lead.pk]),
                {"action": "enrol", "request_key": key},
            )
            self.assertRedirects(enrol_resp, reverse("office:detail", args=[lead.pk]))

        lead.refresh_from_db()
        self.assertEqual(lead.stage, Learner.Stage.ENROLLED)
        self.assertEqual(lead.pickup, "Demo Park Gate")
        self.assertIsNone(lead.user)
        charges = Charge.objects.filter(learner=lead, kind=Charge.Kind.INITIAL)
        self.assertEqual(charges.count(), 1)
        self.assertEqual(charges.first().amount_paise, 750000)

        # Course cannot change after enrolment
        locked = self.client.post(
            reverse("office:intake_update", args=[lead.pk]),
            {
                "course_code": "plus",
                "preferred_time": "Morning 8 AM",
                "pickup": "Demo Park Gate",
            },
        )
        self.assertEqual(locked.status_code, 400)
        lead.refresh_from_db()
        self.assertEqual(lead.course_code, "car")


class LedgerAndCollectionsTests(OfficeBaseTestCase):
    def test_exact_paise_parser(self):
        self.assertEqual(parse_rupees_to_paise("3750"), 375000)
        self.assertEqual(parse_rupees_to_paise("3750.5"), 375050)
        self.assertEqual(parse_rupees_to_paise("3750.50"), 375050)
        self.assertEqual(parse_rupees_to_paise("0.01"), 1)
        for bad in ("", "0", "0.00", "-100", "3750.123", "1e3", "NaN", "Infinity", "abc"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    parse_rupees_to_paise(bad)

    def test_half_payment_extra_450_and_duplicate_submissions(self):
        self.client.force_login(self.admin)
        learner = Learner.objects.create(
            name="Demo Ledger",
            phone="0000000601",
            source=Learner.Source.WALK_IN,
            stage=Learner.Stage.TRIAL,
            course_code="car",
        )
        enrol_learner(learner.pk, request_key="enrol-ledger-601", actor=self.admin)

        # Record ₹3,750 twice with the same request key
        for _ in range(2):
            resp = self.client.post(
                reverse("office:payment", args=[learner.pk]),
                {
                    "amount": "3750.00",
                    "mode": "upi",
                    "paid_on": timezone.localdate().isoformat(),
                    "request_key": "pay-ledger-601-1",
                },
            )
            self.assertRedirects(resp, reverse("office:detail", args=[learner.pk]))

        self.assertEqual(Payment.objects.filter(learner=learner).count(), 1)
        self.assertEqual(ledger_totals(learner)["outstanding_paise"], 375000)

        # Add ₹450 extra twice with the same request key
        for _ in range(2):
            resp = self.client.post(
                reverse("office:extra", args=[learner.pk]),
                {
                    "kind": "extra",
                    "charged_on": timezone.localdate().isoformat(),
                    "request_key": "extra-ledger-601-1",
                },
            )
            self.assertRedirects(resp, reverse("office:detail", args=[learner.pk]))

        learner.refresh_from_db()
        totals = ledger_totals(learner)
        self.assertEqual(totals["charged_paise"], 795000)
        self.assertEqual(totals["collected_paise"], 375000)
        self.assertEqual(totals["outstanding_paise"], 420000)
        self.assertEqual(learner.added_credits, 1)

        # Reject overpayment and excess precision
        over = self.client.post(
            reverse("office:payment", args=[learner.pk]),
            {
                "amount": "4200.01",
                "mode": "cash",
                "paid_on": timezone.localdate().isoformat(),
                "request_key": "pay-ledger-over",
            },
        )
        self.assertEqual(over.status_code, 400)
        excess = self.client.post(
            reverse("office:payment", args=[learner.pk]),
            {
                "amount": "100.125",
                "mode": "card",
                "paid_on": timezone.localdate().isoformat(),
                "request_key": "pay-ledger-excess",
            },
        )
        self.assertEqual(excess.status_code, 400)
        self.assertEqual(Payment.objects.filter(learner=learner).count(), 1)

    def test_two_refresher_lessons_and_independent_aggregation(self):
        learner = Learner.objects.create(
            name="Demo Refresher",
            phone="0000000701",
            source=Learner.Source.CALL,
            stage=Learner.Stage.ENQUIRY,
            course_code="refresh",
        )
        enrol_learner(learner.pk, request_key="enrol-refresh-701", actor=self.admin)
        add_extra_charge(
            learner.pk,
            Charge.Kind.REFRESHER,
            timezone.localdate(),
            "extra-refresh-701-1",
            actor=self.admin,
        )
        # Second enrolment call should not duplicate initial charge
        enrol_learner(learner.pk, request_key="enrol-refresh-701-dup", actor=self.admin)

        learner.refresh_from_db()
        # 1 initial refresher (₹700, 1 included) + 1 added refresher (₹700, 1 added)
        self.assertEqual(learner.added_credits, 1)
        self.assertEqual(COURSES["refresh"]["included"] + learner.added_credits, 2)
        self.assertEqual(ledger_totals(learner)["charged_paise"], 140000)

        # Multiple payments must not multiply charge sums
        self.client.force_login(self.admin)
        for idx in (1, 2):
            self.client.post(
                reverse("office:payment", args=[learner.pk]),
                {
                    "amount": "350",
                    "mode": "cash",
                    "paid_on": timezone.localdate().isoformat(),
                    "request_key": f"pay-refresh-701-{idx}",
                },
            )
        totals = ledger_totals(learner)
        self.assertEqual(totals["charged_paise"], 140000)
        self.assertEqual(totals["collected_paise"], 70000)
        self.assertEqual(totals["outstanding_paise"], 70000)

    def test_extra_charge_rejects_mismatched_course_kind(self):
        self.client.force_login(self.admin)
        refresher = Learner.objects.create(
            name="Demo Refresher Mismatch",
            phone="0000000702",
            source=Learner.Source.WALK_IN,
            stage=Learner.Stage.ENQUIRY,
            course_code="refresh",
        )
        enrol_learner(refresher.pk, request_key="enrol-mismatch-702", actor=self.admin)

        # Reject ₹450 extra on a refresher learner (service + view)
        with self.assertRaises(ValidationError):
            add_extra_charge(
                refresher.pk,
                Charge.Kind.EXTRA,
                timezone.localdate(),
                "ext-wrong-refresh-svc",
                actor=self.admin,
            )
        bad_refresh_resp = self.client.post(
            reverse("office:extra", args=[refresher.pk]),
            {
                "kind": "extra",
                "charged_on": timezone.localdate().isoformat(),
                "request_key": "ext-wrong-refresh-view",
            },
        )
        self.assertEqual(bad_refresh_resp.status_code, 400)
        refresher.refresh_from_db()
        self.assertEqual(refresher.added_credits, 0)
        self.assertEqual(Charge.objects.filter(learner=refresher).count(), 1)

        # Reject ₹700 refresher on a car learner (service + view)
        with self.assertRaises(ValidationError):
            add_extra_charge(
                self.peer.pk,
                Charge.Kind.REFRESHER,
                timezone.localdate(),
                "ext-wrong-car-svc",
                actor=self.admin,
            )
        bad_car_resp = self.client.post(
            reverse("office:extra", args=[self.peer.pk]),
            {
                "kind": "refresher",
                "charged_on": timezone.localdate().isoformat(),
                "request_key": "ext-wrong-car-view",
            },
        )
        self.assertEqual(bad_car_resp.status_code, 400)
        self.peer.refresh_from_db()
        self.assertEqual(self.peer.added_credits, 0)
        self.assertEqual(Charge.objects.filter(learner=self.peer).count(), 1)

    def test_update_intake_rejects_stale_course_change_after_enrolment(self):
        from .services import update_intake

        with self.assertRaises(ValidationError):
            update_intake(
                self.peer.pk,
                has_ll=True,
                preferred_time="Morning",
                pickup="Demo Gate 2",
                instructor_preference="",
                course_code="plus",
            )
        self.peer.refresh_from_db()
        self.assertEqual(self.peer.course_code, "car")

    def test_collections_separates_charged_from_collected(self):
        overview = collections_overview()
        car_row = next(r for r in overview["course_rows"] if r["code"] == "car")
        # 4 enrolled car learners x ₹7,500 = ₹30,000; only Demo Learner paid ₹3,750
        self.assertEqual(car_row["enrolled_count"], 4)
        self.assertEqual(car_row["charged_paise"], 3000000)
        self.assertEqual(car_row["collected_paise"], 375000)
        self.assertEqual(car_row["outstanding_paise"], 2625000)
        unpaid_names = {item["learner"].name for item in overview["unpaid_learners"]}
        self.assertIn("Demo Learner", unpaid_names)
        self.assertIn("Demo Peer", unpaid_names)
        self.assertNotIn("Demo Trial", unpaid_names)


class LicenceRulesAndAlertsTests(OfficeBaseTestCase):
    def test_six_month_clamping_aug_31_2026(self):
        self.assertEqual(add_six_calendar_months(date(2026, 8, 31)), date(2027, 2, 28))
        self.assertEqual(add_six_calendar_months(date(2027, 8, 31)), date(2028, 2, 29))

    def test_day_29_vs_day_30_and_expiry_windows(self):
        issue = date(2026, 10, 1)
        record = LicenceRecord(
            learner=self.peer, ll_issue_date=issue, test_date=issue + timedelta(days=29)
        )
        day_29 = licence_status(record, today=date(2026, 10, 10))
        self.assertIn("early_test", [w["code"] for w in day_29["warnings"]])

        record.test_date = issue + timedelta(days=30)
        day_30 = licence_status(record, today=date(2026, 10, 10))
        self.assertNotIn("early_test", [w["code"] for w in day_30["warnings"]])

        record.test_date = date(2027, 4, 2)
        after = licence_status(record, today=date(2026, 10, 10))
        self.assertIn("test_after_expiry", [w["code"] for w in after["warnings"]])

        record.test_date = None
        exp_14 = licence_status(record, today=date(2027, 4, 1) - timedelta(days=14))
        self.assertIn("expiring_soon", [w["code"] for w in exp_14["warnings"]])
        exp_15 = licence_status(record, today=date(2027, 4, 1) - timedelta(days=15))
        self.assertEqual(exp_15["warnings"], [])
        expired = licence_status(record, today=date(2027, 4, 2))
        self.assertIn("expired", [w["code"] for w in expired["warnings"]])

    def test_missing_issue_date_is_pending(self):
        status = licence_status(None, today=date(2026, 12, 19))
        self.assertTrue(status["pending"])
        self.assertIsNone(status["earliest_test_date"])
        self.assertIsNone(status["expiry_date"])
        self.assertEqual(status["warnings"], [])

    def test_licence_model_has_no_id_or_upload_fields(self):
        field_names = {f.name for f in LicenceRecord._meta.get_fields()}
        self.assertEqual(
            field_names,
            {
                "id",
                "learner",
                "id_seen",
                "address_proof_seen",
                "photo_seen",
                "checked_by",
                "checked_at",
                "ll_issue_date",
                "test_date",
                "test_result",
            },
        )

    def test_admin_can_update_checklist_and_stamp_checker(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse("office:licence", args=[self.peer.pk]),
            {
                "id_seen": "on",
                "address_proof_seen": "on",
                "photo_seen": "",
                "ll_issue_date": "2026-08-31",
                "test_date": "2026-09-29",
                "test_result": "pending",
            },
        )
        self.assertRedirects(resp, reverse("office:detail", args=[self.peer.pk]))
        record = LicenceRecord.objects.get(learner=self.peer)
        self.assertTrue(record.id_seen)
        self.assertFalse(record.photo_seen)
        self.assertEqual(record.checked_by, self.admin)
        self.assertIsNotNone(record.checked_at)
        detail = self.client.get(reverse("office:detail", args=[self.peer.pk]))
        self.assertContains(detail, "28 Feb 2027")
        self.assertContains(detail, "Early test warning")


class PermissionsSummaryAndSeedTests(OfficeBaseTestCase):
    def test_summary_contract(self):
        self.assertEqual(
            summary(self.learner_user),
            {"balance_paise": 375000, "expiry_alerts": None},
        )
        admin_summary = summary(self.admin)
        self.assertIsNone(admin_summary["balance_paise"])
        self.assertGreaterEqual(admin_summary["expiry_alerts"], 1)
        self.assertEqual(
            summary(self.coach), {"balance_paise": None, "expiry_alerts": None}
        )
        self.assertEqual(
            summary(AnonymousUser()), {"balance_paise": None, "expiry_alerts": None}
        )

    def test_seed_is_idempotent_and_matches_demo_scenario(self):
        charges_before = Charge.objects.count()
        payments_before = Payment.objects.count()
        licences_before = LicenceRecord.objects.count()
        learners_before = Learner.objects.count()

        office_seed(timezone.localdate())

        self.assertEqual(Charge.objects.count(), charges_before)
        self.assertEqual(Payment.objects.count(), payments_before)
        self.assertEqual(LicenceRecord.objects.count(), licences_before)
        self.assertEqual(Learner.objects.count(), learners_before)
        self.assertEqual(
            ledger_totals(self.demo_learner),
            {
                "charged_paise": 750000,
                "collected_paise": 375000,
                "outstanding_paise": 375000,
            },
        )
        self.assertEqual(self.trial.stage, Learner.Stage.TRIAL)
        self.assertEqual(Charge.objects.filter(learner=self.trial).count(), 0)
        self.assertEqual(self.trial.added_credits, 0)
        self.assertFalse(LicenceRecord.objects.filter(learner=self.trial).exists())

    def test_learner_and_instructor_cannot_mutate_or_read_others(self):
        mutations = [
            (reverse("office:lead_create"), {"name": "X", "phone": "0000000901"}),
            (reverse("office:intake_update", args=[self.demo_learner.pk]), {"pickup": "X"}),
            (
                reverse("office:stage", args=[self.trial.pk]),
                {"action": "enrol", "request_key": "forged-key-01"},
            ),
            (reverse("office:licence", args=[self.demo_learner.pk]), {"id_seen": "on"}),
            (
                reverse("office:payment", args=[self.demo_learner.pk]),
                {
                    "amount": "100",
                    "mode": "cash",
                    "paid_on": timezone.localdate().isoformat(),
                    "request_key": "forged-pay-01",
                },
            ),
            (
                reverse("office:extra", args=[self.demo_learner.pk]),
                {
                    "kind": "extra",
                    "charged_on": timezone.localdate().isoformat(),
                    "request_key": "forged-ext-01",
                },
            ),
        ]
        for user in (self.learner_user, self.coach):
            self.client.force_login(user)
            for url, data in mutations:
                with self.subTest(user=user.username, url=url):
                    resp = self.client.post(url, data)
                    self.assertEqual(resp.status_code, 403)
            self.assertEqual(
                self.client.get(reverse("office:collections")).status_code, 403
            )
            peer_resp = self.client.get(reverse("office:detail", args=[self.peer.pk]))
            self.assertIn(peer_resp.status_code, (403, 404))
            self.assertNotIn(b"Demo Peer", peer_resp.content)

        # Learner's own detail is strictly read-only with no admin forms
        self.client.force_login(self.learner_user)
        own = self.client.get(reverse("office:detail", args=[self.demo_learner.pk]))
        self.assertEqual(own.status_code, 200)
        self.assertContains(own, "₹3,750")
        self.assertNotContains(own, "Record payment")
        self.assertNotContains(own, "Save checklist")
        self.assertNotContains(own, "Add charge &amp; 1 credit")
        self.assertEqual(Payment.objects.filter(learner=self.demo_learner).count(), 1)

    def test_csrf_enforced_on_office_writes(self):
        client = Client(enforce_csrf_checks=True)
        resp = client.post(
            reverse("office:enquiry"),
            {"name": "Demo CSRF", "phone": "0000000801", "course_code": "car"},
        )
        self.assertEqual(resp.status_code, 403)
