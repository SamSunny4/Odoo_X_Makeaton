import csv
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Learner
from office.models import Charge, Payment


class RevenuePanelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create(username="manager")
        cls.admin.groups.add(Group.objects.create(name="admin"))
        cls.student = Learner.objects.create(name="Demo", stage="enrolled", course_code="car")
        cls.today = timezone.localdate()

    def setUp(self):
        self.client.force_login(self.admin)

    def pay(self, ago, paise):
        Payment.objects.create(learner=self.student, paid_on=self.today - timedelta(days=ago),
                               amount_paise=paise, mode="cash", request_key=f"payment-{ago}")

    def test_period_totals_match_chart_courses_and_csv(self):
        Charge.objects.create(learner=self.student, charged_on=self.today - timedelta(days=6),
                              amount_paise=100000, course_code="car", kind="initial", request_key="initial")
        self.pay(7, 300)
        self.pay(6, 3500)
        self.pay(0, 1525)
        self.pay(-1, 10000)
        url = reverse("revenue") + "?days=7"
        response = self.client.get(url)
        rev = response.context["rev"]
        rows = rev["trend"]["series"]
        self.assertEqual(len(rows), 7)
        self.assertEqual([r["paid"] for r in rows], [3500, 0, 0, 0, 0, 0, 1525])
        self.assertEqual(sum(r["billed"] for r in rows), 100000)
        self.assertEqual(rev["paid_comparison"], {"previous": 300, "delta": 4725})
        self.assertEqual(rev["trend"]["courses"][0]["paid"], 5025)
        self.assertEqual(rev["trend"]["average"], 2513)
        self.assertEqual(rev["outstanding_paise"], 94675)
        self.assertContains(response, "trend-data")
        data = self.client.get(url + "&export=csv")
        reader = csv.reader(data.content.decode().splitlines())
        next(reader)
        self.assertEqual(sum(Decimal(r[3]) for r in reader), Decimal("50.25"))
        self.client.logout()
        self.assertEqual(self.client.get(url + "&export=csv").status_code, 302)

    def test_empty_today_and_long_history(self):
        page = self.client.get(reverse("revenue") + "?days=1")
        self.assertContains(page, "No charges or payments")
        self.assertEqual(len(page.context["rev"]["trend"]["series"]), 1)
        self.pay(365, 2500)
        self.pay(0, 1250)
        page = self.client.get(reverse("revenue") + "?days=all")
        rows = page.context["rev"]["trend"]["series"]
        self.assertLessEqual(len(rows), 90)
        self.assertEqual(sum(row["paid"] for row in rows), 3750)
        self.assertEqual(rows[-1]["end"], self.today.isoformat())
