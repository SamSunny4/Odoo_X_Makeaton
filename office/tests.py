import secrets
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academy.models import EnrolmentFile
from core.courses import COURSES
from core.models import Learner

from .models import Callback, Charge, LicenceRecord, Payment, PhoneChallenge
from .seed import seed as office_seed
from .services import (
    active_callback_count,
    add_extra_charge,
    add_six_calendar_months,
    callback_dashboard,
    collections_overview,
    enrol_learner,
    ledger_totals,
    licence_status,
    record_payment,
    schedule_callback,
    summary,
)
from .validators import MAX_AMOUNT_PAISE, parse_rupees_to_paise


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


@override_settings(OTP_MODE="offline")
class PublicAndIntakeTests(OfficeBaseTestCase):
    verify = reverse("office:verify_phone")

    def photo(self):
        path = settings.BASE_DIR / "core" / "demo_portraits" / "01.jpg"
        return SimpleUploadedFile("portrait.jpg", path.read_bytes(), content_type="image/jpeg")

    def demo_code(self):
        page = self.client.post(self.verify, {"action": "send"}, follow=True)
        self.assertContains(page, "Offline demo")
        self.assertNotContains(page, "firebase-config")
        return page.context["demo_code"]

    def start_registration(self):
        url = reverse("office:register")
        key = str(self.client.get(url).context["form"]["request_key"].value())
        data = dict(name="Demo Student", phone="+91 00000 00178", course_code="car",
                    state="KL", gender="prefer_not_to_say", has_ll="no", request_key=key)
        self.assertRedirects(self.client.post(url, {**data, "photo": self.photo()}), self.verify)
        code = self.demo_code()
        self.assertFalse(User.objects.filter(username="0000000178").exists())
        self.assertRedirects(self.client.post(self.verify, {"code": code}), reverse("office:set_password"))
        return data

    def test_web_callback_retry_and_verified_registration(self):
        landing = self.client.get(reverse("office:landing"))
        payload = dict(name="Demo Student", phone="0000000178", course_code="car",
                       enquiry_key=str(landing.context["enquiry_key"]))
        for _ in range(2):
            self.assertEqual(self.client.post(reverse("office:enquiry"), payload).status_code, 302)
        lead = Learner.objects.get(phone=payload["phone"])
        self.assertEqual(lead.callbacks.get().due_date, timezone.localdate())
        self.start_registration()
        registered = Learner.objects.get(phone=payload["phone"])
        self.assertEqual(registered.pk, lead.pk)
        self.assertIsNotNone(registered.user_id)
        self.assertTrue(EnrolmentFile.objects.filter(learner=registered, kind="photo").exists())

    def test_future_payments_and_reports(self):
        from .services import revenue_summary
        today = timezone.localdate()
        future = today + timedelta(days=1)
        with self.assertRaises(ValidationError):
            record_payment(self.peer.pk, 10000, Payment.Mode.UPI, future, "future-payment")
        before = revenue_summary(days=7, today=today)
        Payment.objects.create(learner=self.peer, amount_paise=10000, mode=Payment.Mode.UPI,
                               paid_on=future, request_key="future-legacy")
        after = revenue_summary(days=7, today=today)
        for key in ("collected_paise", "window_collected_paise", "outstanding_paise"):
            self.assertEqual(before[key], after[key])

    def test_licence_results_require_dates_and_preserve_attempts(self):
        self.client.force_login(self.admin)
        url = reverse("office:licence", args=[self.peer.pk])
        self.assertEqual(self.client.post(url, {"test_result": "pass"}).status_code, 400)
        issue = timezone.localdate() - timedelta(days=62)
        for days, result, status in [(29, "pass", 400), (30, "fail", 302),
                                      (62, "pass", 302), (63, "pass", 400)]:
            response = self.client.post(url, dict(ll_issue_date=issue.isoformat(),
                test_date=(issue + timedelta(days=days)).isoformat(), test_result=result))
            self.assertEqual(response.status_code, status)
        self.assertEqual(list(self.peer.test_attempts.values_list("result", flat=True)), ["fail", "pass"])

    def test_student_setup_phone_login_and_office_progress(self):
        registration = self.start_registration()
        student = Learner.objects.get(phone="0000000178")
        self.assertFalse(student.user.has_usable_password())
        setup = reverse("office:set_password")
        password = secrets.token_urlsafe(20)
        payload = dict(registration_key=registration["request_key"],
                       new_password1=password, new_password2=password)
        self.assertRedirects(Client().post(setup, payload), reverse("login"))
        self.assertEqual(Client().post(reverse("office:register"), {**registration, "photo": self.photo()}).status_code, 400)
        invalid = self.client.post(setup, {**payload, "new_password2": "mismatch"})
        self.assertIn("new_password2", invalid.context["form"].errors)
        self.assertRedirects(self.client.post(setup, payload), reverse("login"))
        self.assertRedirects(self.client.post(setup, payload), reverse("login"))
        self.assertRedirects(self.client.post(reverse("login"), {
            "username": registration["phone"], "password": password,
        }), reverse("home"))
        self.assertContains(self.client.get(reverse("home")), "Awaiting office review")
        self.assertNotContains(self.client.get(reverse("timetable:day")), "Available:")
        self.assertEqual(self.client.get(reverse("office:index")).status_code, 403)
        self.assertEqual(self.client.get(reverse("office:detail", args=[self.peer.pk])).status_code, 404)
        admin = Client()
        admin.force_login(self.admin)
        stage = reverse("office:stage", args=[student.pk])
        admin.post(stage, {"action": "mark_trial"})
        self.assertContains(self.client.get(reverse("home")), "Trial requested")
        admin.post(stage, {"action": "enrol", "request_key": "demo-enrol-178"})
        home = self.client.get(reverse("home"))
        self.assertContains(home, "Enrolled")
        self.assertContains(home, "20 available")
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("login"), {
            "username": student.phone, "password": password,
        }), reverse("home"))

    def test_duplicate_phone_and_expired_setup_cannot_claim_account(self):
        registration = self.start_registration()
        other = Client()
        url = reverse("office:register")
        key = other.get(url).context["form"]["request_key"].value()
        duplicate = other.post(url, {**registration, "photo": self.photo(), "phone": "0000000178", "request_key": str(key)})
        self.assertEqual(duplicate.status_code, 400)
        self.assertRedirects(other.get(reverse("office:set_password")), reverse("login"))
        session = self.client.session
        session["setup_expires"] = 0
        session.save()
        self.assertRedirects(self.client.get(reverse("office:set_password")), reverse("login"))
        self.assertFalse(Learner.objects.get(phone="0000000178").user.has_usable_password())

    def test_school_registration_with_and_without_licence(self):
        url = reverse("office:register")
        for answer, state in (("yes", "KA"), ("no", "KL")):
            page = self.client.get(url, {"course": "car"})
            self.assertContains(page, "form-2.pdf")
            form = page.context["form"]
            self.assertEqual(form["course_code"].value(), "car")
            data = dict(name="Demo Registration", phone="0000000142", course_code="car",
                        state=state, gender="female", has_ll=answer, request_key=str(form["request_key"].value()))
            if answer == "no":
                data["phone"] = "0000000143"
            self.assertRedirects(self.client.post(url, {**data, "photo": self.photo()}), self.verify)
            self.assertRedirects(self.client.post(self.verify, {"code": self.demo_code()}), reverse("office:set_password"))
            self.assertRedirects(self.client.post(url, {**data, "photo": self.photo()}), reverse("office:set_password"))
            learner = Learner.objects.get(registration__request_key=data["request_key"])
            self.assertEqual(learner.registration.state, state)
            self.assertEqual(learner.has_ll, answer == "yes")
            self.assertEqual(learner.stage, Learner.Stage.ENQUIRY)
            self.assertFalse(Charge.objects.filter(learner=learner).exists())

    def test_phone_reset_and_replay(self):
        data = self.start_registration()
        setup = reverse("office:set_password")
        old, new = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
        def save(password):
            return self.client.post(setup, dict(registration_key=data["request_key"],
                new_password1=password, new_password2=password))
        self.assertRedirects(save(old), reverse("login"))
        PhoneChallenge.objects.update(created=timezone.now() - timedelta(minutes=2))
        self.assertRedirects(self.client.post(reverse("office:forgot_password"), {
            "phone": data["phone"]}), self.verify)
        code = self.demo_code()
        self.assertRedirects(save(new), reverse("login"))
        self.assertRedirects(Client().post(self.verify, {"code": code}), reverse("login"))
        self.assertRedirects(self.client.post(self.verify, {"code": code}), setup)
        self.assertContains(self.client.get(setup), "Reset your password")
        self.assertRedirects(save(new), reverse("login"))
        self.assertRedirects(self.client.post(self.verify, {"code": code}), reverse("login"))
        self.assertFalse(self.client.login(username="0000000178", password=old))
        self.assertTrue(self.client.login(username="0000000178", password=new))

    def test_staff_cannot_use_student_recovery(self):
        data = self.start_registration()
        User.objects.filter(username="0000000178").update(is_staff=True)
        self.client.logout()
        PhoneChallenge.objects.update(created=timezone.now() - timedelta(minutes=2))
        self.client.post(reverse("office:forgot_password"), {"phone": data["phone"]})
        self.assertContains(self.client.post(self.verify, {"code": self.demo_code()}), "Invalid")
        self.assertNotIn("setup_registration", self.client.session)

    def test_offline_restrictions_and_unknown_number(self):
        url = reverse("office:forgot_password")
        self.assertContains(self.client.post(url, {"phone": "9876543210"}), "fictional")
        self.assertContains(self.client.post(url, {"phone": "0000000178"},
            REMOTE_ADDR="192.0.2.1"), "this computer only")
        self.client.post(url, {"phone": "0000000178"})
        self.assertContains(self.client.post(self.verify, {"code": self.demo_code()}), "Invalid")
        self.assertNotIn("setup_registration", self.client.session)

    def test_code_limits_and_expiry(self):
        url = reverse("office:register")
        key = str(self.client.get(url).context["form"]["request_key"].value())
        self.client.post(url, dict(name="Demo Student", phone="0000000178", course_code="car",
            state="KL", gender="prefer_not_to_say", has_ll="no", request_key=key, photo=self.photo()))
        code = self.demo_code()
        self.assertContains(self.client.post(self.verify, {"action": "send"}), "Wait at least")
        wrong = "000001" if code == "000000" else "000000"
        for attempt in range(5):
            self.assertContains(self.client.post(self.verify, {"code": wrong}), "Invalid")
        self.assertContains(self.client.post(self.verify, {"code": code}), "Invalid")
        PhoneChallenge.objects.update(created=timezone.now() - timedelta(minutes=6), attempts=0)
        self.assertContains(self.client.post(self.verify, {"code": code}), "expired")
        self.assertFalse(User.objects.filter(username="0000000178").exists())

    @override_settings(OTP_MODE="firebase", FIREBASE_WEB={"apiKey": "public"},
                       FIREBASE_SERVER_KEY="secret-server-key")
    @patch("office.otp.urlopen")
    def test_firebase_requires_matching_verified_number(self, http):
        url = reverse("office:register")
        key = str(self.client.get(url, secure=True).context["form"]["request_key"].value())
        data = dict(name="Demo Student", phone="9876543210", course_code="car",
                    state="KL", gender="prefer_not_to_say", has_ll="no", request_key=key)
        self.assertEqual(self.client.post(url, {**data, "photo": self.photo()}).status_code, 400)
        self.assertEqual(self.client.post(url, {**data, "photo": self.photo()}, secure=True).url, self.verify)
        send = {"action": "send", "recaptcha": "test-token"}
        http.side_effect = OSError()
        page = self.client.post(self.verify, send, secure=True)
        self.assertContains(page, "SMS delivery failed")
        self.assertNotContains(page, "secret-server-key")
        self.assertNotContains(page, "Offline demo")
        PhoneChallenge.objects.update(created=timezone.now() - timedelta(minutes=2))
        http.side_effect = None
        http.return_value.__enter__.return_value.read.side_effect = [
            b'{"sessionInfo":"provider-session"}',
            b'{"phoneNumber":"+919876543211","localId":"uid","idToken":"token"}',
            b'{"phoneNumber":"+919876543210","localId":"uid","idToken":"token"}',
        ]
        self.assertEqual(self.client.post(self.verify, send, secure=True).url, self.verify)
        self.assertIn(b"+919876543210", http.call_args.args[0].data)
        self.assertContains(self.client.post(self.verify, {"code":"123456"}, secure=True), "Invalid")
        self.assertFalse(User.objects.filter(username=data["phone"]).exists())
        self.assertEqual(self.client.post(self.verify, {"code":"654321"}, secure=True).url,
                         reverse("office:set_password"))
        self.assertIn(b"provider-session", http.call_args.args[0].data)

    def test_registration_requires_one_valid_photo_before_verification(self):
        url = reverse("office:register")
        form = self.client.get(url).context["form"]
        self.assertFalse(form.is_bound)
        data = dict(name="Demo", phone="0000000178", course_code="car", state="KL",
                    gender="male", has_ll="yes", request_key=str(form["request_key"].value()))
        for files in ({}, {"photo": SimpleUploadedFile("bad.jpg", b"not an image")},
                      {"photo": [self.photo(), self.photo()]}, {"proof": self.photo()},
                      {"photo": SimpleUploadedFile("large.png", b"X" * 2_000_001)}):
            self.assertEqual(self.client.post(url, {**data, **files}).status_code, 400)
            self.assertNotIn("phone_flow", self.client.session)
        self.assertEqual(self.client.post(url, {**data, "photo": self.photo()}).status_code, 302)
        flow = self.client.session["phone_flow"]
        self.assertNotIn("photo", flow["data"])
        self.assertFalse(Learner.objects.filter(phone=data["phone"]).exists())
        from django.core.cache import cache
        cache.delete(flow["photo_key"])
        self.assertRedirects(self.client.post(self.verify, {"code": self.demo_code()}), url)
        self.assertFalse(Learner.objects.filter(phone=data["phone"]).exists())

    def test_registration_rejects_missing_choice_and_private_pdf_fields(self):
        url = reverse("office:register")
        form = self.client.get(url).context["form"]
        data = dict(name="Demo Registration", phone="0000000142", course_code="car",
                    state="TN", gender="male", request_key=str(form["request_key"].value()))
        before = Learner.objects.count()
        self.assertEqual(self.client.post(url, data).status_code, 400)
        for extra in ({"birth": "1999-01-01"}, {"stage": "enrolled"}, {"state": "XX"}):
            self.assertEqual(self.client.post(url, {**data, "has_ll": "no", "photo": self.photo(), **extra}).status_code, 400)
        self.assertEqual(Learner.objects.count(), before)

    def test_course_links_preselect_the_enquiry_without_javascript(self):
        landing = reverse("office:landing")
        page = self.client.get(landing)
        for code in COURSES:
            with self.subTest(code=code):
                self.assertContains(page, f'href="{landing}?course={code}#enquiry"')
                selected = self.client.get(landing, {"course": code})
                self.assertEqual(selected.context["enquiry_form"]["course_code"].value(), code)
        unknown = self.client.get(landing, {"course": "unknown"})
        self.assertIsNone(unknown.context["enquiry_form"]["course_code"].value())

    def test_invalid_enquiry_keeps_the_course_and_anchors_feedback(self):
        before = Learner.objects.count()
        response = self.client.post(reverse("office:enquiry"), {
            "name": "Demo Cedar", "course_code": "plus", "phone": "",
        })
        self.assertContains(response, 'autofocus role="alert"', status_code=400)
        self.assertContains(response, 'value="plus" selected', status_code=400)
        self.assertEqual(Learner.objects.count(), before)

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
                "preferred_time": "Morning",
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


class PaymentAndLicenceEdgeCaseTests(OfficeBaseTestCase):
    def test_payment_parser_rejects_unicode_digits_symbols_and_excessive_amounts(self):
        for bad in ("३७५०", "₹500", "1,000", "1000000.01", "99999999"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    parse_rupees_to_paise(bad)
        self.assertEqual(parse_rupees_to_paise("1000000.00"), MAX_AMOUNT_PAISE)

    def test_record_payment_guards_bool_unconverted_and_cross_learner_key(self):
        with self.assertRaises(ValidationError):
            record_payment(
                self.peer.pk,
                True,
                Payment.Mode.CASH,
                timezone.localdate(),
                "pay-bool-guard-01",
                actor=self.admin,
            )
        with self.assertRaises(ValidationError):
            record_payment(
                self.trial.pk,
                10000,
                Payment.Mode.UPI,
                timezone.localdate(),
                "pay-trial-guard-01",
                actor=self.admin,
            )
        # Reusing Demo Learner's seeded payment request_key on Demo Peer must fail.
        with self.assertRaises(ValidationError):
            record_payment(
                self.peer.pk,
                10000,
                Payment.Mode.UPI,
                timezone.localdate(),
                "seed:payment:demo-learner-half",
                actor=self.admin,
            )
        self.client.force_login(self.admin)
        bad_mode = self.client.post(
            reverse("office:payment", args=[self.peer.pk]),
            {
                "amount": "100",
                "mode": "crypto",
                "paid_on": timezone.localdate().isoformat(),
                "request_key": "pay-bad-mode-01",
            },
        )
        self.assertEqual(bad_mode.status_code, 400)

    def test_licence_test_before_issue_and_exact_expiry_boundaries(self):
        # Month-end clamping across 29, 30, 31 Aug
        for day in (29, 30, 31):
            self.assertEqual(
                add_six_calendar_months(date(2026, 8, day)), date(2027, 2, 28)
            )
        self.assertEqual(add_six_calendar_months(date(2027, 8, 31)), date(2028, 2, 29))

        # Test date on exact expiry day is OK; +1 day warns test_after_expiry.
        issue = date(2026, 8, 31)
        expiry = date(2027, 2, 28)
        on_expiry = licence_status(
            LicenceRecord(learner=self.peer, ll_issue_date=issue, test_date=expiry),
            today=date(2026, 12, 1),
        )
        self.assertNotIn("test_after_expiry", [w["code"] for w in on_expiry["warnings"]])

        after_expiry = licence_status(
            LicenceRecord(
                learner=self.peer,
                ll_issue_date=issue,
                test_date=expiry + timedelta(days=1),
            ),
            today=date(2026, 12, 1),
        )
        self.assertIn("test_after_expiry", [w["code"] for w in after_expiry["warnings"]])

        # Day 0 expiry triggers warning
        due_day = licence_status(
            LicenceRecord(learner=self.peer, ll_issue_date=issue), today=expiry
        )
        self.assertIn("expiring_soon", [w["code"] for w in due_day["warnings"]])
        self.assertIn("0 days", due_day["warnings"][0]["message"])

        # test_before_issue flagged in service and rejected in form/view
        before_issue = licence_status(
            LicenceRecord(
                learner=self.peer,
                ll_issue_date=issue,
                test_date=issue - timedelta(days=1),
            ),
            today=date(2026, 12, 1),
        )
        self.assertIn("test_before_issue", [w["code"] for w in before_issue["warnings"]])

        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse("office:licence", args=[self.peer.pk]),
            {
                "id_seen": "on",
                "ll_issue_date": "2026-08-31",
                "test_date": "2026-08-30",
                "test_result": "pending",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertContains(resp, "Test date cannot be earlier", status_code=400)

        forged = self.client.post(
            reverse("office:licence", args=[self.peer.pk]),
            {"ll_issue_date": "2026-08-31", "test_result": "approved_rto"},
        )
        self.assertEqual(forged.status_code, 400)

    def test_landing_honest_whatsapp_note_and_navigation_links(self):
        landing = self.client.get(reverse("office:landing"))
        self.assertEqual(landing.status_code, 200)
        self.assertContains(landing, "WhatsApp messaging is not connected yet")
        self.assertContains(landing, "How enrolment works")

        self.client.force_login(self.admin)
        index = self.client.get(reverse("office:index"))
        self.assertContains(index, reverse("office:callbacks"))
        collections = self.client.get(reverse("office:collections"))
        self.assertContains(collections, reverse("office:callbacks"))


class CallbackTests(OfficeBaseTestCase):
    def test_callback_seed_is_idempotent_and_shows_due_today_and_overdue(self):
        before = Callback.objects.count()
        office_seed(timezone.localdate())
        self.assertEqual(Callback.objects.count(), before)
        self.assertEqual(before, 2)

        board = callback_dashboard(today=timezone.localdate())
        self.assertEqual([cb.learner.name for cb in board["due_today"]], ["Demo Trial"])
        self.assertEqual([cb.learner.name for cb in board["overdue"]], ["Demo Peer"])
        self.assertEqual(active_callback_count(), 2)

    def test_create_retry_reached_and_decline_lifecycle(self):
        self.client.force_login(self.admin)
        today = timezone.localdate()

        # Create callback due today twice with same request_key (idempotent)
        for _ in range(2):
            resp = self.client.post(
                reverse("office:callback_create"),
                {
                    "learner": self.demo_learner.pk,
                    "reason": Callback.Reason.RENEWAL,
                    "due_date": today.isoformat(),
                    "note": "Check renewal interest",
                    "request_key": "cbk-test-lifecycle-1",
                },
            )
            self.assertRedirects(resp, reverse("office:callbacks"))

        self.assertEqual(
            Callback.objects.filter(request_key="cbk-test-lifecycle-1").count(), 1
        )
        cb = Callback.objects.get(request_key="cbk-test-lifecycle-1")
        self.assertEqual(cb.outcome, Callback.Outcome.PENDING)

        # Retry without note preserves existing note and moves due date to tomorrow (upcoming)
        tomorrow = today + timedelta(days=1)
        retry_resp = self.client.post(
            reverse("office:callback_update", args=[cb.pk]),
            {"outcome": Callback.Outcome.RETRY, "due_date": tomorrow.isoformat()},
        )
        self.assertRedirects(retry_resp, reverse("office:callbacks"))
        cb.refresh_from_db()
        self.assertEqual(cb.outcome, Callback.Outcome.RETRY)
        self.assertEqual(cb.due_date, tomorrow)
        self.assertEqual(cb.note, "Check renewal interest")

        # Decline removes from active reminders immediately and puts in history
        decline_resp = self.client.post(
            reverse("office:callback_update", args=[cb.pk]),
            {"outcome": Callback.Outcome.DECLINED},
        )
        self.assertRedirects(decline_resp, reverse("office:callbacks"))
        board = callback_dashboard(today=today)
        active_ids = {
            item.pk for item in (board["overdue"] + board["due_today"] + board["upcoming"])
        }
        self.assertNotIn(cb.pk, active_ids)
        self.assertIn(cb.pk, {item.pk for item in board["history"]})

        # Stale retry/pending/reached POST cannot reactivate a declined callback
        for attempted in (
            Callback.Outcome.RETRY,
            Callback.Outcome.PENDING,
            Callback.Outcome.REACHED,
        ):
            stale_resp = self.client.post(
                reverse("office:callback_update", args=[cb.pk]),
                {"outcome": attempted, "due_date": today.isoformat()},
            )
            self.assertEqual(stale_resp.status_code, 400)
            self.assertContains(
                stale_resp,
                "A declined callback cannot be reactivated",
                status_code=400,
            )
        cb.refresh_from_db()
        self.assertEqual(cb.outcome, Callback.Outcome.DECLINED)
        self.assertEqual(cb.due_date, tomorrow)

        # Detail view shows 'Reminders stopped' and hides reactivation controls
        detail_page = self.client.get(reverse("office:detail", args=[self.demo_learner.pk]))
        self.assertContains(detail_page, "Reminders stopped")

        # Duplicate decline POST is idempotent (stays declined, 302)
        dup_decline = self.client.post(
            reverse("office:callback_update", args=[cb.pk]),
            {"outcome": Callback.Outcome.DECLINED},
        )
        self.assertRedirects(dup_decline, reverse("office:callbacks"))

        # Create from detail view and mark reached
        detail_create = self.client.post(
            reverse("office:callback_create"),
            {
                "next": "detail",
                "learner": self.demo_learner.pk,
                "reason": Callback.Reason.ENQUIRY,
                "due_date": today.isoformat(),
                "note": "Call from detail",
                "request_key": "cbk-test-detail-2",
            },
        )
        self.assertRedirects(detail_create, reverse("office:detail", args=[self.demo_learner.pk]))
        cb2 = Callback.objects.get(request_key="cbk-test-detail-2")
        reach = self.client.post(
            reverse("office:callback_update", args=[cb2.pk]),
            {"next": "detail", "outcome": Callback.Outcome.REACHED},
        )
        self.assertRedirects(reach, reverse("office:detail", args=[self.demo_learner.pk]))
        cb2.refresh_from_db()
        self.assertEqual(cb2.outcome, Callback.Outcome.REACHED)
        self.assertEqual(cb2.updated_by, self.admin)

    def test_callback_rejects_id_like_notes_and_uploads(self):
        self.client.force_login(self.admin)
        before = Callback.objects.count()
        bad_note = self.client.post(
            reverse("office:callback_create"),
            {
                "learner": self.peer.pk,
                "reason": Callback.Reason.RENEWAL,
                "due_date": timezone.localdate().isoformat(),
                "note": "Aadhaar 1234 5678 9012",
                "request_key": "cbk-bad-note-01",
            },
        )
        self.assertEqual(bad_note.status_code, 400)
        bad_file = self.client.post(
            reverse("office:callback_create"),
            {
                "learner": self.peer.pk,
                "reason": Callback.Reason.RENEWAL,
                "due_date": timezone.localdate().isoformat(),
                "request_key": "cbk-bad-file-01",
                "file": SimpleUploadedFile("x.txt", b"x"),
            },
        )
        self.assertEqual(bad_file.status_code, 400)
        self.assertEqual(Callback.objects.count(), before)

    def test_callback_permissions_and_learner_isolation(self):
        cb = Callback.objects.get(request_key="seed:callback:trial-enquiry")
        for user in (self.learner_user, self.coach):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("office:callbacks")).status_code, 403)
            self.assertEqual(
                self.client.post(
                    reverse("office:callback_create"),
                    {
                        "learner": self.demo_learner.pk,
                        "reason": Callback.Reason.ENQUIRY,
                        "due_date": timezone.localdate().isoformat(),
                        "request_key": "cbk-forged-01",
                    },
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    reverse("office:callback_update", args=[cb.pk]),
                    {"outcome": Callback.Outcome.DECLINED},
                ).status_code,
                403,
            )
        cb.refresh_from_db()
        self.assertEqual(cb.outcome, Callback.Outcome.PENDING)

        # Learner's own record must not reveal admin callback controls.
        schedule_callback(
            self.demo_learner.pk,
            reason=Callback.Reason.RENEWAL,
            due_date=timezone.localdate(),
            request_key="cbk-hidden-learner-01",
            note="Internal office follow-up",
            actor=self.admin,
        )
        self.client.force_login(self.learner_user)
        own = self.client.get(reverse("office:detail", args=[self.demo_learner.pk]))
        self.assertEqual(own.status_code, 200)
        self.assertNotContains(own, "Manual follow-up callbacks")
        self.assertNotContains(own, "Internal office follow-up")


class ChatboxIntegrationTests(OfficeBaseTestCase):
    def test_landing_renders_chatbox_widget_and_assets_serve(self):
        landing = self.client.get(reverse("office:landing"))
        self.assertEqual(landing.status_code, 200)
        self.assertContains(landing, 'id="fg-chatbox"')
        self.assertContains(landing, f'data-endpoint="{reverse("office:chat")}"')
        self.assertContains(landing, "chatbox.css")
        self.assertContains(landing, "chatbox.js")
        self.assertEqual(self.client.get("/static/chatbox.css").status_code, 200)
        self.assertEqual(self.client.get("/static/chatbox.js").status_code, 200)

    def test_chat_endpoint_rejects_bad_requests_and_enforces_csrf(self):
        import json
        from django.test import Client

        url = reverse("office:chat")
        self.assertEqual(self.client.get(url).status_code, 405)

        bad = self.client.post(url, data="{not-json", content_type="application/json")
        self.assertEqual(bad.status_code, 400)

        oversized = self.client.post(
            url,
            data=json.dumps({"message": "a" * 17_000}),
            content_type="application/json",
        )
        self.assertEqual(oversized.status_code, 413)

        csrf_client = Client(enforce_csrf_checks=True)
        no_csrf = csrf_client.post(
            url,
            data=json.dumps({"message": "Compare all courses"}),
            content_type="application/json",
        )
        self.assertEqual(no_csrf.status_code, 403)

    def test_chat_endpoint_answers_faq_blocks_ids_and_saves_callback_to_db(self):
        import json

        url = reverse("office:chat")

        def send(message, state=None):
            resp = self.client.post(
                url,
                data=json.dumps({"message": message, "state": state or {}}),
                content_type="application/json",
            )
            self.assertEqual(resp.status_code, 200)
            return resp.json()

        faq = send("Compare all courses")
        self.assertFalse(faq["blocked"])
        self.assertIn("₹7,500", faq["reply"])

        blocked = send("1234 5678 9012")
        self.assertTrue(blocked["blocked"])

        before_learners = Learner.objects.count()
        before_callbacks = Callback.objects.count()

        state = {}
        for msg in (
            "Request a callback",
            "Meera Joshi",
            "0000000817",
            "Car + Licence",
            "Morning",
            "No, need Form 2",
        ):
            data = send(msg, state)
            state = data["state"]

        self.assertIsNone(state["flow"])
        self.assertIn("Saved your callback request for our office team", data["reply"])
        self.assertNotIn("test sandbox", data["reply"].lower())
        self.assertEqual(Learner.objects.count(), before_learners + 1)
        self.assertEqual(Callback.objects.count(), before_callbacks + 1)

        learner = Learner.objects.get(phone="0000000817", name="Meera Joshi")
        self.assertEqual(learner.source, Learner.Source.WEB)
        self.assertEqual(learner.stage, Learner.Stage.ENQUIRY)
        self.assertEqual(learner.course_code, "plus")
        self.assertEqual(learner.preferred_time, "Morning")
        self.assertFalse(learner.has_ll)

        cb = Callback.objects.get(learner=learner)
        self.assertEqual(cb.reason, Callback.Reason.ENQUIRY)
        self.assertEqual(cb.outcome, Callback.Outcome.PENDING)
        self.assertEqual(cb.note, "Captured via website chatbox")
