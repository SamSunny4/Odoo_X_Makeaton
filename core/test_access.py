from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import AccountAccess, Instructor, Learner
from office.models import PhoneChallenge


@override_settings(OTP_MODE="offline", PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AccessTests(TestCase):
    phone = "0000007612"
    password = "Driving-safe-732!"
    fields = dict(code="I21", name="Instructor 21", shift_start="06:00", shift_end="13:00",
                  experience_years=6, teaches_car="on", phone=phone)

    def setUp(self):
        self.admin = User.objects.create_user("manager")
        self.admin.groups.add(Group.objects.create(name="admin"))
        self.client.force_login(self.admin)
        self.browser = Client()
        page = self.client.post(reverse("timetable:instructor_create"), self.fields, follow=True)
        self.coach = Instructor.objects.get(code="I21")
        self.invite = page.context["invitation"]
        self.detail = reverse("timetable:instructor_detail", args=[self.coach.pk])
        self.replace = reverse("timetable:instructor_login", args=[self.coach.pk])

    def begin(self, invitation, phone=None):
        data = dict(username=invitation["username"], phone=phone or self.phone, invite=invitation["code"])
        self.browser.post(reverse("access"), data)
        url = reverse("access_verify")
        page = self.browser.post(url, {"action": "send"}, follow=True)
        return self.browser.post(url, {"code": page.context["demo_code"]})

    def finish(self):
        url = reverse("access_password")
        version = self.browser.get(url).context["version"]
        response = self.browser.post(url, {"version": version, "new_password1": self.password,
                                           "new_password2": self.password})
        self.assertRedirects(response, reverse("login"))

    def test_one_time_activation_and_session_revocation(self):
        self.assertNotContains(self.client.get(self.detail), self.invite["code"])
        self.assertRedirects(self.begin(self.invite), reverse("access_password"))
        self.finish()
        self.assertTrue(self.browser.login(username="coach_i21", password=self.password))
        self.assertEqual(self.browser.get(reverse("timetable:day")).status_code, 200)
        self.assertEqual(self.browser.post(self.replace).status_code, 403)
        self.assertFalse(self.coach.user.access.digest)
        self.client.post(self.detail, self.fields)
        self.coach.user.refresh_from_db()
        self.assertFalse(self.coach.user.is_active)
        self.assertRedirects(self.browser.get(reverse("timetable:day")),
                             reverse("login") + "?next=" + reverse("timetable:day"))
        self.client.post(self.detail, {**self.fields, "active": "on"})
        self.assertFalse(self.browser.login(username="coach_i21", password=self.password))

    def test_reissue_invalidates_an_already_verified_browser(self):
        self.assertRedirects(self.begin(self.invite), reverse("access_password"))
        page = self.client.post(self.replace, follow=True)
        self.assertNotEqual(self.invite["code"], page.context["invitation"]["code"])
        self.assertRedirects(self.browser.get(reverse("access_password")), reverse("access"))

    def test_phone_change_requires_fresh_invite(self):
        self.assertRedirects(self.begin(self.invite), reverse("access_password"))
        self.client.post(self.detail, {**self.fields, "phone": "0000007613", "active": "on"})
        self.assertRedirects(self.browser.get(reverse("access_password")), reverse("access"))
        self.assertFalse(self.coach.user.access.digest)

    def test_expired_invitation_and_wrong_phone(self):
        self.assertContains(self.begin(self.invite, "0000007700"), "Check your invitation")
        AccountAccess.objects.update(expires=timezone.now() - timedelta(minutes=1))
        self.assertContains(self.begin(self.invite), "Check your invitation")
        self.assertRedirects(self.browser.get(reverse("access_password")), reverse("access"))

    def test_walkin_activation_and_replay(self):
        person = Learner.objects.create(name="Walk in", phone="0000007978", course_code="car")
        page = self.client.post(reverse("walkin", args=[person.pk]), follow=True)
        invite = page.context["invitation"]
        self.assertRedirects(self.begin(invite, person.phone), reverse("access_password"))
        self.finish()
        self.assertTrue(User.objects.get(username=invite["username"]).check_password(self.password))
        PhoneChallenge.objects.update(created=timezone.now() - timedelta(minutes=2))
        self.assertContains(self.begin(invite, person.phone), "Check your invitation")

    @override_settings(OTP_MODE="firebase", FIREBASE_WEB={"apiKey": "test"}, FIREBASE_SERVER_KEY="test")
    @patch("office.otp._firebase")
    def test_sms_recovery_only_for_verified_account(self, firebase):
        phone = "9000007612"
        user = self.coach.user
        self.coach.profile.phone = phone
        self.coach.profile.save()
        user.is_active = True
        user.set_password("old-password")
        user.save()
        AccountAccess.objects.update(verified_phone=phone, digest="")
        firebase.side_effect = [{"sessionInfo": "handle"},
                                {"idToken": "ok", "localId": "test", "phoneNumber": "+91" + phone}]
        self.browser.post(reverse("access"), {"username": user.username, "phone": phone}, secure=True)
        url = reverse("access_verify")
        self.browser.post(url, {"action": "send", "recaptcha": "test"}, secure=True)
        result = self.browser.post(url, {"code": "111111"}, secure=True)
        self.assertEqual(result.url, reverse("access_password"))
        self.assertTrue(self.browser.session["access_flow"]["verified"])
        self.assertEqual(firebase.call_count, 2)
