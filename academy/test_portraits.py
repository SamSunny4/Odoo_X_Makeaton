from datetime import timedelta
from io import BytesIO, StringIO

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import Learner
from timetable.models import Lesson
from timetable.services import complete_lesson
from .models import EnrolmentFile


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PortraitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.student = Learner.objects.get(user__username="learner_demo")
        cls.admin = User.objects.get(username="office_demo")
        cls.coach = User.objects.get(username="coach_demo")
        cls.url = reverse("portrait", args=[cls.student.pk])

    def setUp(self):
        self.client.force_login(self.admin)
        self.photos = EnrolmentFile.objects.filter(learner=self.student, kind="photo")

    def test_only_current_instructor_can_view_and_never_download_proofs(self):
        self.assertEqual(Client().get(self.url).status_code, 302)
        for user in (self.student.user, self.coach, self.admin):
            self.client.force_login(user)
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/jpeg")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertIn("private", response["Cache-Control"])
        self.client.force_login(User.objects.get(username="coach_demo_02"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.student.user)
        peer = Learner.objects.get(name="Demo Peer")
        self.assertEqual(self.client.get(reverse("portrait", args=[peer.pk])).status_code, 404)
        self.client.force_login(self.coach)
        self.assertEqual(self.client.get(reverse("download", args=[self.student.pk, "photo"])).status_code, 403)
        self.student.lessons.filter(status="booked").update(status="cancelled")
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_replacement_is_normalized_and_invalid_image_keeps_current_photo(self):
        url = reverse("documents", args=[self.student.pk])
        path = settings.BASE_DIR / "core" / "demo_portraits" / "07.jpg"
        self.client.post(url, {"kind": "photo", "proof": SimpleUploadedFile("new.jpg", path.read_bytes())})
        saved = bytes(self.photos.get().content)
        with Image.open(BytesIO(saved)) as image:
            self.assertEqual(image.size, (280, 360))
            self.assertFalse(image.getexif())
        self.client.post(url, {"kind": "photo", "proof": SimpleUploadedFile("bad.jpg", b"%PDF-1.5")})
        self.assertEqual(bytes(self.photos.get().content), saved)

    def test_withdrawal_requires_office_confirmation_deletes_only_photo_and_prevents_reseed(self):
        close = reverse("office:close_course", args=[self.student.pk])
        payload = {"reason": "withdrawn", "confirm": "yes"}
        self.client.force_login(self.coach)
        self.assertEqual(self.client.post(close, payload).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(close, {"reason": "withdrawn"}).status_code, 400)
        self.assertTrue(self.photos.exists())
        proof = EnrolmentFile.objects.create(learner=self.student, kind="id", mime="application/pdf", content=b"%PDF-")
        self.assertEqual(self.client.post(close, payload).status_code, 302)
        self.assertFalse(self.photos.exists())
        self.assertTrue(EnrolmentFile.objects.filter(pk=proof.pk).exists())
        self.assertEqual(self.client.get(self.url).url, "/static/brand/learner-placeholder.svg")
        path = settings.BASE_DIR / "core" / "demo_portraits" / "01.jpg"
        self.client.post(reverse("documents", args=[self.student.pk]), {
            "kind": "photo", "proof": SimpleUploadedFile("again.jpg", path.read_bytes()),
        })
        call_command("seed_portraits", stdout=StringIO())
        self.assertFalse(self.photos.exists())

    def finish_practice(self, course):
        self.student.course_code = course
        self.student.save(update_fields=["course_code"])
        self.student.lessons.exclude(seed_key="demo-pending-12").delete()
        lesson = self.student.lessons.get()
        complete_lesson(lesson_id=lesson.pk, user=self.coach, skill="Parking", rating=4, note="Clear")

    def test_last_practice_credit_deletes_photo(self):
        self.finish_practice("refresh")
        self.assertFalse(self.photos.exists())
        self.student.refresh_from_db()
        self.assertEqual(self.student.course_exit, "completed")

    def test_extra_credit_keeps_photo(self):
        self.student.added_credits = 1
        self.student.save(update_fields=["added_credits"])
        self.finish_practice("refresh")
        self.assertTrue(self.photos.exists())

    def test_manual_completion_and_no_resurrection(self):
        close = reverse("office:close_course", args=[self.student.pk])
        self.assertEqual(self.client.post(close, {"reason": "completed", "confirm": "yes"}).status_code, 302)
        self.assertFalse(self.photos.exists())
        self.assertEqual(self.client.get(reverse("download", args=[self.student.pk, "photo"])).status_code, 404)
        call_command("seed_demo", stdout=StringIO())
        self.assertFalse(self.photos.exists())

    def test_licence_course_keeps_photo_until_pass(self):
        self.student.lessons.filter(status="booked").update(status="completed")
        sample = self.student.lessons.first()
        for offset in range(7):
            sample.pk = None
            sample.seed_key = None
            sample.start -= timedelta(days=1)
            sample.end -= timedelta(days=1)
            sample.save()
        self.student.course_code = "plus"
        self.student.save(update_fields=["course_code"])
        pending = self.student.lessons.get(seed_key="demo-pending-12")
        pending.status = Lesson.Status.BOOKED
        pending.save()
        complete_lesson(lesson_id=pending.pk, user=self.coach, skill="Parking", rating=4, note="Clear")
        self.assertTrue(self.photos.exists())
        today = timezone.localdate()
        url = reverse("office:licence", args=[self.student.pk])
        for result in ("fail", "pass"):
            response = self.client.post(url, {
                "test_date": today, "ll_issue_date": today - timedelta(days=60), "test_result": result,
            })
            self.assertEqual(response.status_code, 302)
            self.assertEqual(self.photos.exists(), result == "fail")
