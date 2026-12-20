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

    def test_one_mobile_number_cannot_create_two_users(self):
        from django.conf import settings
        from django.core.files.uploadedfile import SimpleUploadedFile
        from office.models import SchoolRegistration
        from timetable.models import InstructorProfile
        from core.access import phone_owner_conflict

        # 1. Instructor phone blocks online student registration with same number (any format).
        photo_bytes = (settings.BASE_DIR / "core" / "demo_portraits" / "01.jpg").read_bytes()
        reg_url = reverse("office:register")
        key = str(self.browser.get(reg_url).context["form"]["request_key"].value())
        resp = self.browser.post(reg_url, {
            "name": "Student Collision",
            "phone": "+91 00000 07612",
            "course_code": "car",
            "state": "MH",
            "gender": "male",
            "has_ll": "yes",
            "request_key": key,
            "photo": SimpleUploadedFile("p.jpg", photo_bytes, content_type="image/jpeg"),
        })
        self.assertEqual(resp.status_code, 400)
        self.assertContains(resp, "Cannot register this number again", status_code=400)
        self.assertIsNotNone(phone_owner_conflict("+91 00000-07612"))

        # 2. Instructor phone blocks inviting a walk-in learner sharing the same number.
        dup_walkin = Learner.objects.create(name="Dup Walkin", phone="+91 00000 07612", course_code="car")
        page = self.client.post(reverse("walkin", args=[dup_walkin.pk]), follow=True)
        dup_walkin.refresh_from_db()
        self.assertIsNone(dup_walkin.user_id)
        self.assertContains(page, "already assigned to another instructor")

        # 3. Registered student phone-username blocks instructor creation, walk-in invite, and phone edit.
        student_phone = "0000008811"
        student_user = User.objects.create_user(username=student_phone, password="pw")
        student_user.groups.add(Group.objects.get_or_create(name="learner")[0])
        registered = Learner.objects.create(user=student_user, name="Reg One", phone=student_phone, course_code="car")
        SchoolRegistration.objects.create(learner=registered, state="MH", request_key="11111111-1111-1111-1111-111111111111")

        bad_coach = self.client.post(reverse("timetable:instructor_create"), {
            "code": "I22", "name": "Instructor 22", "shift_start": "06:00", "shift_end": "13:00",
            "experience_years": 6, "teaches_car": "on", "phone": student_phone,
        })
        self.assertEqual(bad_coach.status_code, 400)
        self.assertContains(bad_coach, "already assigned to another user account", status_code=400)
        self.assertFalse(Instructor.objects.filter(code="I22").exists())

        other_walkin = Learner.objects.create(name="Walkin Two", phone=student_phone, course_code="car")
        invite_resp = self.client.post(reverse("walkin", args=[other_walkin.pk]), follow=True)
        other_walkin.refresh_from_db()
        self.assertIsNone(other_walkin.user_id)
        self.assertContains(invite_resp, "already assigned to another user account")

        # Changing registered learner's phone away from its username is rejected on the phone field.
        edit_reg = self.client.post(reverse("office:intake_update", args=[registered.pk]), {
            "phone": "0000008822", "course_code": "car", "preferred_time": "",
            "pickup": "", "instructor_preference": "",
        })
        self.assertEqual(edit_reg.status_code, 400)
        self.assertIn("phone", edit_reg.context["intake_form"].errors)
        registered.refresh_from_db()
        self.assertEqual(registered.phone, student_phone)

        # 4. Walk-in learner with an account blocks a second walk-in, instructor update, and non-normalized registration.
        first_walkin = Learner.objects.create(name="First Walkin", phone="+91 00000 09944", course_code="car")
        self.client.post(reverse("walkin", args=[first_walkin.pk]))
        first_walkin.refresh_from_db()
        self.assertIsNotNone(first_walkin.user_id)

        second_walkin = Learner.objects.create(name="Second Walkin", phone="0000009944", course_code="car")
        self.client.post(reverse("walkin", args=[second_walkin.pk]))
        second_walkin.refresh_from_db()
        self.assertIsNone(second_walkin.user_id)

        bad_coach_update = self.client.post(self.detail, {**self.fields, "phone": "0000009944", "active": "on"})
        self.assertEqual(bad_coach_update.status_code, 400)
        self.assertEqual(InstructorProfile.objects.get(instructor=self.coach).phone, self.phone)

        # Updating a walk-in with a user to another user's phone is rejected.
        bad_walkin_edit = self.client.post(reverse("office:intake_update", args=[first_walkin.pk]), {
            "phone": student_phone, "course_code": "car", "preferred_time": "",
            "pickup": "", "instructor_preference": "",
        })
        self.assertEqual(bad_walkin_edit.status_code, 400)
        self.assertIn("phone", bad_walkin_edit.context["intake_form"].errors)

        # Online registration using normalized version of first_walkin's phone is rejected.
        key2 = str(self.browser.get(reg_url).context["form"]["request_key"].value())
        dup_reg = self.browser.post(reg_url, {
            "name": "Dup Reg",
            "phone": "0000009944",
            "course_code": "car",
            "state": "MH",
            "gender": "male",
            "has_ll": "yes",
            "request_key": key2,
            "photo": SimpleUploadedFile("p.jpg", photo_bytes, content_type="image/jpeg"),
        })
        self.assertEqual(dup_reg.status_code, 400)
        self.assertFalse(User.objects.filter(username="0000009944").exists())

        # DB-level partial unique constraint also rejects duplicate non-empty instructor phone.
        from django.db import IntegrityError, transaction
        extra = Instructor.objects.create(code="I23", name="Instructor 23", shift_start="06:00", shift_end="13:00")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InstructorProfile.objects.create(instructor=extra, phone=self.phone)

        # 5. Concurrent registration IntegrityError returns None cleanly instead of raising.
        from unittest.mock import patch as mock_patch
        from office.views import _create_registration
        with mock_patch("office.views.User.objects.create_user", side_effect=IntegrityError("duplicate")):
            result = _create_registration(
                {"phone": "0000007777", "request_key": "22222222-2222-2222-2222-222222222222",
                 "name": "Race", "course_code": "car", "state": "MH", "has_ll": "yes",
                 "preferred_time": "", "pickup": "", "instructor_preference": ""},
                None,
            )
            self.assertIsNone(result)

        # 6. Admin learner detail warns when an instructor already uses the learner's phone.
        detail_page = self.client.get(reverse("office:detail", args=[dup_walkin.pk]))
        self.assertContains(detail_page, f"Instructor {self.coach.code}")
