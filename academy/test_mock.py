from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from core.models import Learner
from .models import Quiz


class MockTestTests(TestCase):
    answers = {f"q{i}": str(answer) for i, answer in enumerate([1, 2, 0, 1, 2, 0])}

    def test_public_questions_score_and_enrolment(self):
        url = reverse("mock_test")
        self.assertContains(self.client.get("/"), url)
        self.assertContains(self.client.get(reverse("office:register")), url)
        page = self.client.get(url)
        self.assertContains(page, 'type="radio"', count=18)
        self.assertNotContains(page, "Check your answer")
        result = self.client.post(url, self.answers)
        self.assertContains(result, "6/6")
        self.assertContains(result, "Register for a class")
        self.assertNotContains(result, "Aquaplaning")
        missed = self.client.post(url, {**self.answers, "q4": "1"})
        self.assertContains(missed, "5/6")
        self.assertContains(missed, "Your answer")
        self.assertFalse(Quiz.objects.exists())
        self.assertFalse(Learner.objects.exists())

    def test_incomplete_duplicate_and_invalid_answers(self):
        for bad in ("", "3", ["0", "1"]):
            result = self.client.post(reverse("mock_test"), {**self.answers, "q0": bad})
            self.assertContains(result, "Choose one answer", status_code=400)

    def test_guide_requires_active_enrolment(self):
        url = reverse("licence_guide")
        self.assertRedirects(self.client.get(url), reverse("mock_test"))
        user = User.objects.create_user("mock_learner")
        user.groups.add(Group.objects.create(name="learner"))
        student = Learner.objects.create(user=user, name="Demo", phone="0000000514", course_code="two")
        self.client.force_login(user)
        for stage in ("enquiry", "trial", "enrolled"):
            student.stage = stage
            student.save()
            result = self.client.post(reverse("mock_test"), self.answers)
            if stage == "enrolled":
                self.assertContains(result, "Open full study guide")
                self.assertContains(self.client.get(reverse("learn", args=[student.pk])), url)
                self.assertContains(self.client.get(reverse("home")), url)
                self.assertContains(self.client.get(url), "Check your answer", count=6)
            else:
                self.assertContains(result, "Check enrolment status")
                self.assertRedirects(self.client.get(url), reverse("mock_test"))
