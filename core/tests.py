from datetime import time
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.urls import resolve, reverse

from core.models import Instructor, Learner, Vehicle
from core.roles import role_of
from core.templatetags.core_money import rupees


class BaselineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with TemporaryDirectory() as directory, override_settings(
            LOCAL_DIR=Path(directory), DEMO_DATABASE=connection.settings_dict["NAME"]
        ):
            output = StringIO()
            call_command("seed_demo", stdout=output)
            cls.passwords = {}
            for username in ("office_demo", "learner_demo", "coach_demo"):
                password = (Path(directory) / f"{username}.txt").read_text(encoding="ascii")
                if not password or password in output.getvalue():
                    raise AssertionError("Invalid local password handling")
                cls.passwords[username] = password
        cls.learner = Learner.objects.get(user__username="learner_demo")
        cls.peer = Learner.objects.get(name="Demo Peer")
        cls.coach = User.objects.get(username="coach_demo")
        cls.admin = User.objects.get(username="office_demo")

    def test_seed_is_repeatable_and_preserves_passwords(self):
        hashes = dict(User.objects.values_list("username", "password"))
        learners = Learner.objects.count()
        with TemporaryDirectory() as directory, override_settings(
            LOCAL_DIR=Path(directory), DEMO_DATABASE=connection.settings_dict["NAME"]
        ):
            call_command("seed_demo", stdout=StringIO())
            self.assertEqual(list(Path(directory).iterdir()), [])
        self.assertEqual(dict(User.objects.values_list("username", "password")), hashes)
        self.assertEqual(Learner.objects.count(), learners)
        self.assertEqual(self.learner.name, "Demo Learner")
        self.assertIsNone(self.peer.user)
        for record in (self.learner, self.peer):
            self.assertEqual((record.stage, record.course_code), ("enrolled", "car"))
        self.assertEqual(self.coach.instructor.code, "I01")
        self.assertEqual(Instructor.objects.count(), 10)
        self.assertEqual(Instructor.objects.filter(user__groups__name="instructor").count(), 10)
        for code in ("I01", "I02"):
            shift = Instructor.objects.get(code=code)
            self.assertEqual((shift.shift_start, shift.shift_end), (time(6), time(13)))
        self.assertEqual(Vehicle.objects.filter(kind="car").count(), 12)
        self.assertEqual(Vehicle.objects.filter(kind="scooter").count(), 6)
        self.assertTrue(Vehicle.objects.filter(code="CAR07", kind="car").exists())

    def test_named_routes_and_anonymous_access(self):
        for name, url in {
            "office:landing": "/",
            "office:index": "/office/",
            "timetable:day": "/timetable/",
            "home": "/home/",
        }.items():
            self.assertEqual(reverse(name), url)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
        self.assertEqual(self.client.get("/admin/").status_code, 404)
        for name in ("home", "office:index", "office:collections", "office:detail",
                     "timetable:day", "timetable:history"):
            kwargs = {"learner_id": self.learner.pk} if name.endswith(("detail", "history")) else {}
            url = reverse(name, kwargs=kwargs)
            self.assertEqual(resolve(url).view_name, name)
            self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_sign_in_and_post_only_sign_out_with_csrf(self):
        for username, role in (("office_demo", "admin"), ("coach_demo", "instructor"),
                               ("learner_demo", "learner")):
            with self.subTest(role=role):
                client = Client(enforce_csrf_checks=True)
                client.get(reverse("login"))
                response = client.post(reverse("login"), {
                    "username": username,
                    "password": self.passwords[username],
                    "csrfmiddlewaretoken": client.cookies[settings.CSRF_COOKIE_NAME].value,
                    "next": "https://outside.invalid/",
                })
                self.assertRedirects(response, reverse("home"))
                home = client.get(reverse("home"))
                self.assertEqual(home.context["role"], role)
                self.assertContains(home, reverse("timetable:day"))
                self.assertEqual(client.get(reverse("logout")).status_code, 405)
                self.assertEqual(client.post(reverse("logout")).status_code, 403)
                response = client.post(reverse("logout"), {
                    "csrfmiddlewaretoken": client.cookies[settings.CSRF_COOKIE_NAME].value,
                })
                self.assertRedirects(response, reverse("login"))
                self.assertEqual(client.get(reverse("home")).status_code, 302)

    def test_learner_isolation(self):
        self.client.force_login(self.learner.user)
        for name in ("office:detail", "timetable:history"):
            self.assertEqual(self.client.get(reverse(name, args=[self.learner.pk])).status_code, 200)
            denied = self.client.get(reverse(name, args=[self.peer.pk]))
            self.assertIn(denied.status_code, (403, 404))
            self.assertNotIn(self.peer.name.encode(), denied.content)

    def test_office_permissions(self):
        for user in (self.coach, self.learner.user, self.admin):
            self.client.force_login(user)
            for name in ("office:index", "office:collections"):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200 if user == self.admin else 403)
        self.client.force_login(self.coach)
        for name in ("office:detail", "timetable:history"):
            response = self.client.get(reverse(name, args=[self.peer.pk]))
            self.assertIn(response.status_code, (403, 404))

    def test_missing_conflicting_and_inactive_roles(self):
        self.assertIsNone(role_of(AnonymousUser()))
        user = User.objects.create_user("unassigned", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        self.assertIsNone(role_of(user))
        self.assertEqual(self.client.get(reverse("home")).status_code, 403)
        user.groups.add(*Group.objects.filter(name__in=["admin", "learner"]))
        self.assertIsNone(role_of(user))
        self.assertEqual(self.client.get(reverse("office:index")).status_code, 403)
        self.coach.is_active = False
        self.coach.save()
        self.assertIsNone(role_of(self.coach))
        self.assertFalse(self.client.login(username="coach_demo", password=self.passwords["coach_demo"]))

    def test_file_parts_are_rejected(self):
        response = self.client.post(reverse("login"), {"file": SimpleUploadedFile("demo.txt", b"demo")})
        self.assertEqual(response.status_code, 400)

    def test_offline_styles_and_money(self):
        response = self.client.get("/static/core/base.css")
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertEqual(rupees(750000), "₹7,500")
        self.assertEqual(rupees(375005), "₹3,750.05")
        self.assertEqual(rupees(0), "₹0")
        self.assertEqual(rupees(None), "—")
