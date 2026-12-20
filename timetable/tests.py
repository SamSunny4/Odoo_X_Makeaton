import threading
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.db import OperationalError, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Instructor, Learner, Vehicle

from . import fleet
from . import seed as timetable_seed
from . import recovery, services, weather
from .models import (
    InstructorLeave,
    InstructorProfile,
    Lesson,
    ServiceLog,
    TestChecklist,
    TrainingDraft,
    VehicleIssue,
    VehicleOutage,
    VehicleProfile,
    WeatherOverride,
)


def aware(day, clock):
    return timezone.make_aware(
        datetime.combine(day, clock), timezone.get_current_timezone()
    )


def role_user(username, role):
    user = User.objects.create_user(username=username, password="demo-pass-123")
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    return user


def ready_profiles():
    for vehicle in Vehicle.objects.all():
        VehicleProfile.objects.create(vehicle=vehicle, dual_control_fitted=True,
                                      insurance_valid_until=date(2099, 1, 1))
    for instructor in Instructor.objects.all():
        InstructorProfile.objects.create(
            instructor=instructor, teaches_scooter=True, instructor_licence_seen=True,
            instructor_licence_valid_until=date(2099, 1, 1),
        )


class TimetableServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.day = date(2030, 1, 7)
        cls.now = aware(cls.day, time(5, 0))
        cls.i01 = Instructor.objects.create(
            code="I01", name="Coach One", shift_start=time(6), shift_end=time(13)
        )
        cls.i02 = Instructor.objects.create(
            code="I02", name="Coach Two", shift_start=time(6), shift_end=time(13)
        )
        cls.i06 = Instructor.objects.create(
            code="I06", name="Coach Six", shift_start=time(13), shift_end=time(20)
        )
        cls.cars = [
            Vehicle.objects.create(code=f"CAR{number:02}", kind="car")
            for number in range(1, 13)
        ]
        cls.car = {vehicle.code: vehicle for vehicle in cls.cars}
        cls.scooter = Vehicle.objects.create(code="SCOOT01", kind="scooter")
        ready_profiles()
        cls.learner = Learner.objects.create(
            name="Demo Learner",
            phone="0000000001",
            stage="enrolled",
            course_code="car",
            pickup="Demo Gate 1",
            preferred_time="Morning",
        )
        cls.peer = Learner.objects.create(
            name="Demo Peer",
            phone="0000000002",
            stage="enrolled",
            course_code="car",
        )
        cls.river = Learner.objects.create(
            name="Demo River",
            phone="0000000003",
            stage="enrolled",
            course_code="car",
        )
        cls.scooter_learner = Learner.objects.create(
            name="Demo Scooter",
            phone="0000000004",
            stage="enrolled",
            course_code="two",
        )
        cls.refresh_learner = Learner.objects.create(
            name="Demo Refresh",
            phone="0000000005",
            stage="enrolled",
            course_code="refresh",
        )
        cls.enquiry = Learner.objects.create(
            name="Demo Enquiry",
            phone="0000000006",
            stage="enquiry",
            course_code="car",
        )

    def book(self, *, learner=None, instructor=None, vehicle=None, clock=time(7, 0), day=None):
        return services.create_lesson(
            learner_id=(learner or self.learner).pk,
            instructor_id=(instructor or self.i01).pk,
            vehicle_id=(vehicle or self.car["CAR07"]).pk,
            date=day or self.day,
            start_time=clock,
            now=self.now,
        )

    def test_resource_eligibility_and_stale_replacement(self):
        coach = InstructorProfile.objects.filter(instructor=self.i01)
        coach.update(active=False)
        with self.assertRaisesMessage(services.ScheduleError, "inactive"):
            self.book()
        coach.update(active=True, teaches_scooter=False)
        with self.assertRaisesMessage(services.ScheduleError, "does not teach"):
            self.book(learner=self.scooter_learner, vehicle=self.scooter)
        car = VehicleProfile.objects.filter(vehicle=self.car["CAR07"])
        car.update(active=False)
        with self.assertRaisesMessage(services.ScheduleError, "inactive"):
            self.book()
        car.update(active=True, dual_control_fitted=False)
        with self.assertRaisesMessage(services.ScheduleError, "dual controls"):
            self.book()
        car.update(dual_control_fitted=True)
        lesson = self.book()
        services.mark_vehicle_unavailable(vehicle_id=lesson.vehicle_id, now=self.now)
        spare = services.suggest_vehicles_for_lesson(lesson)[0]["vehicle"]
        VehicleProfile.objects.filter(vehicle=spare).update(
            insurance_valid_until=self.day - timedelta(days=1))
        self.assertNotIn(spare, [r["vehicle"] for r in services.suggest_vehicles_for_lesson(lesson)])
        with self.assertRaisesMessage(services.ScheduleError, "Insurance expired"):
            services.resolve_disruption(lesson_id=lesson.pk, vehicle_id=spare.pk, now=self.now)

    def test_started_booking_requires_school_recovery(self):
        lesson = self.book()
        args = dict(lesson_id=lesson.pk, instructor_id=self.i01.pk, vehicle_id=self.car["CAR01"].pk,
                    date=self.day, start_time=time(10), now=lesson.start)
        with self.assertRaisesMessage(services.ScheduleError, "started"):
            services.move_lesson(**args)
        services.mark_vehicle_unavailable(vehicle_id=lesson.vehicle_id, now=lesson.start)
        updated = services.resolve_disruption(**args)
        self.assertEqual(updated.start, aware(self.day, time(10)))
        self.assertEqual(services._credit_totals(self.learner)["reserved"], 1)
        self.assertFalse(updated.disruption_reason)
        self.assertTrue(updated.change_pending)

    def test_batch_suggestions_constant_query_count(self):
        for n in range(15):
            self.book(day=self.day + timedelta(days=n))
        services.mark_vehicle_unavailable(vehicle_id=self.car["CAR07"].pk, now=self.now)
        lessons = list(Lesson.objects.select_related("learner"))
        with self.assertNumQueries(3):
            services.populate_suggestions(lessons)
        self.assertTrue(all(len(row.suggestions) == 11 for row in lessons))

    def test_booking_derives_end_and_blocks_three_resources(self):
        lesson = self.book()
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)
        self.assertEqual(timezone.localtime(lesson.start).time(), time(7, 0))
        self.assertEqual(timezone.localtime(lesson.end).time(), time(7, 45))
        totals = services._credit_totals(self.learner)
        self.assertEqual((totals["reserved"], totals["used"], totals["available"]), (1, 0, 19))

        with self.assertRaisesMessage(services.ScheduleError, "learner"):
            self.book(learner=self.learner, instructor=self.i02, vehicle=self.car["CAR01"], clock=time(7, 30))
        with self.assertRaisesMessage(services.ScheduleError, "instructor"):
            self.book(learner=self.peer, instructor=self.i01, vehicle=self.car["CAR01"], clock=time(7, 30))
        with self.assertRaisesMessage(services.ScheduleError, "vehicle"):
            self.book(learner=self.peer, instructor=self.i02, vehicle=self.car["CAR07"], clock=time(7, 30))

        adjacent = self.book(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR01"],
            clock=time(7, 45),
        )
        self.assertEqual(adjacent.status, Lesson.Status.BOOKED)

    def test_course_durations_and_boundaries(self):
        scooter = services.create_lesson(
            learner_id=self.scooter_learner.pk,
            instructor_id=self.i01.pk,
            vehicle_id=self.scooter.pk,
            date=self.day,
            start_time=time(8, 0),
            now=self.now,
        )
        self.assertEqual((scooter.end - scooter.start).total_seconds(), 30 * 60)
        refresh = services.create_lesson(
            learner_id=self.refresh_learner.pk,
            instructor_id=self.i02.pk,
            vehicle_id=self.car["CAR01"].pk,
            date=self.day,
            start_time=time(12, 0),
            now=self.now,
        )
        self.assertEqual((refresh.end - refresh.start).total_seconds(), 60 * 60)

        closing = services.create_lesson(
            learner_id=self.peer.pk,
            instructor_id=self.i06.pk,
            vehicle_id=self.car["CAR02"].pk,
            date=self.day,
            start_time=time(19, 15),
            now=self.now,
        )
        self.assertEqual(timezone.localtime(closing.end).time(), time(20, 0))

        bad_cases = [
            (self.i01, self.scooter, time(6, 0), self.river, "course"),
            (self.i01, self.car["CAR03"], time(5, 45), self.river, "school hours"),
            (self.i01, self.car["CAR03"], time(12, 30), self.river, "shift"),
            (self.i06, self.car["CAR03"], time(19, 30), self.river, "school hours"),
            (self.i01, self.car["CAR03"], time(7, 0), self.enquiry, "enrolled"),
        ]
        for instructor, vehicle, clock, learner, message in bad_cases:
            with self.subTest(clock=clock, message=message):
                with self.assertRaisesMessage(services.ScheduleError, message):
                    self.book(
                        learner=learner,
                        instructor=instructor,
                        vehicle=vehicle,
                        clock=clock,
                    )
        with self.assertRaisesMessage(services.ScheduleError, "future"):
            services.create_lesson(
                learner_id=self.river.pk,
                instructor_id=self.i01.pk,
                vehicle_id=self.car["CAR03"].pk,
                date=self.day,
                start_time=time(6, 0),
                now=aware(self.day, time(6, 0)),
            )
        self.assertEqual(Lesson.objects.count(), 3)

    def test_exhausted_credit_and_added_credits(self):
        first = self.book(learner=self.refresh_learner, vehicle=self.car["CAR01"], clock=time(7, 0))
        self.assertEqual(first.status, Lesson.Status.BOOKED)
        with self.assertRaisesMessage(services.ScheduleError, "credit"):
            self.book(learner=self.refresh_learner, vehicle=self.car["CAR02"], clock=time(8, 0))
        self.refresh_learner.added_credits = 1
        self.refresh_learner.save()
        second = self.book(learner=self.refresh_learner, vehicle=self.car["CAR02"], clock=time(8, 0))
        self.assertEqual(second.status, Lesson.Status.BOOKED)
        totals = services._credit_totals(self.refresh_learner)
        self.assertEqual((totals["reserved"], totals["available"]), (2, 0))

    def test_settings_drive_lesson_duration_cancel_cutoff_and_protect_bookings(self):
        from django.core.exceptions import ValidationError
        from office.pricing import get_courses, save_course_settings, save_school_fee_settings

        car = dict(get_courses()["car"], code="car", minutes=55)
        save_course_settings([car])
        save_school_fee_settings(extra_paise=50000, free_cancel_hours=4)
        lesson = self.book(clock=time(10))
        self.assertEqual(lesson.end, aware(self.day, time(10, 55)))
        self.book(clock=time(11))
        with self.assertRaisesMessage(ValidationError, "used and reserved"):
            save_course_settings([dict(car, included=1)])
        self.assertEqual(services._credit_totals(self.learner)["available"], 18)
        services.cancel_lesson(lesson_id=lesson.pk, now=aware(self.day, time(6, 1)))
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.LATE_CANCELLED)

    def test_dropping_a_course_releases_booking_and_pending_move(self):
        from office.services import enrol_additional_course, close_single_course_enrolment

        course, _, _ = enrol_additional_course(self.learner.pk, "refresh")
        lesson = services.create_lesson(
            learner_id=self.learner.pk, instructor_id=self.i01.pk, vehicle_id=self.car["CAR01"].pk,
            date=self.day, start_time=time(8), now=self.now, enrolment_id=course.pk,
        )
        changed = services.move_lesson(
            lesson_id=lesson.pk, instructor_id=self.i02.pk, vehicle_id=self.car["CAR02"].pk,
            date=self.day, start_time=time(9), now=self.now, propose=True,
        )
        self.assertTrue(changed.has_proposal)
        close_single_course_enrolment(self.learner.pk, course.pk, "withdrawn", now=self.now)
        lesson.refresh_from_db()
        self.assertFalse(lesson.has_proposal)
        self.assertEqual(lesson.status, Lesson.Status.CANCELLED)

    def test_cancellation_180_is_free_and_179_is_late(self):
        ten = time(10, 0)
        free_lesson = self.book(learner=self.learner, vehicle=self.car["CAR01"], clock=ten)
        late_lesson = self.book(learner=self.peer, instructor=self.i02, vehicle=self.car["CAR02"], clock=ten)
        services.cancel_lesson(
            lesson_id=free_lesson.pk, now=aware(self.day, time(7, 0))
        )
        services.cancel_lesson(
            lesson_id=late_lesson.pk, now=aware(self.day, time(7, 1))
        )
        free_lesson.refresh_from_db()
        late_lesson.refresh_from_db()
        self.assertEqual(free_lesson.status, Lesson.Status.CANCELLED)
        self.assertEqual(late_lesson.status, Lesson.Status.LATE_CANCELLED)
        self.assertEqual(services._credit_totals(self.learner)["available"], 20)
        self.assertEqual(services._credit_totals(self.peer)["used"], 1)
        self.assertEqual(services._credit_totals(self.peer)["available"], 19)
        with self.assertRaisesMessage(services.ScheduleError, "Only a booked lesson"):
            services.cancel_lesson(lesson_id=free_lesson.pk, now=aware(self.day, time(7, 2)))
        self.assertEqual(services._credit_totals(self.learner)["available"], 20)
        with self.assertRaisesMessage(services.ScheduleError, "started"):
            services.cancel_lesson(
                lesson_id=self.book(learner=self.river, vehicle=self.car["CAR03"], clock=time(8, 0)).pk,
                now=aware(self.day, time(8, 0)),
            )

    def test_move_transfers_reservation_and_revalidates(self):
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        before = services._credit_totals(self.learner)
        moved = services.move_lesson(
            lesson_id=lesson.pk,
            instructor_id=self.i02.pk,
            vehicle_id=self.car["CAR08"].pk,
            date=self.day,
            start_time=time(7, 15),
            now=self.now,
        )
        after = services._credit_totals(self.learner)
        self.assertEqual(moved.pk, lesson.pk)
        self.assertEqual((moved.instructor_id, moved.vehicle_id), (self.i02.pk, self.car["CAR08"].pk))
        self.assertEqual(before, after)
        self.assertEqual(timezone.localtime(moved.end).time(), time(8, 0))

        with self.assertRaisesMessage(services.ScheduleError, "future"):
            services.move_lesson(
                lesson_id=lesson.pk,
                instructor_id=self.i01.pk,
                vehicle_id=self.car["CAR01"].pk,
                date=self.day,
                start_time=time(6, 0),
                now=aware(self.day, time(6, 0)),
            )
        other = self.book(learner=self.peer, instructor=self.i01, vehicle=self.car["CAR01"], clock=time(9, 0))
        with self.assertRaisesMessage(services.ScheduleError, "instructor"):
            services.move_lesson(
                lesson_id=lesson.pk,
                instructor_id=self.i01.pk,
                vehicle_id=self.car["CAR02"].pk,
                date=self.day,
                start_time=time(9, 15),
                now=self.now,
            )
        self.assertEqual(Lesson.objects.get(pk=other.pk).status, Lesson.Status.BOOKED)

    def test_instructor_leave_flags_and_requires_replacement(self):
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        leave, created, impacted = services.mark_instructor_leave(
            instructor_id=self.i01.pk, date=self.day, reason="Sick leave", now=self.now
        )
        self.assertTrue(created)
        self.assertEqual([item.pk for item in impacted], [lesson.pk])
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        self.assertEqual(services._credit_totals(self.learner)["reserved"], 1)
        self.assertTrue(InstructorLeave.objects.filter(instructor=self.i01, date=self.day).exists())
        with self.assertRaisesMessage(services.ScheduleError, "leave"):
            self.book(learner=self.peer, instructor=self.i01, vehicle=self.car["CAR01"], clock=time(8, 0))
        with self.assertRaisesMessage(services.ScheduleError, "leave"):
            services.resolve_disruption(
                lesson_id=lesson.pk,
                vehicle_id=self.car["CAR07"].pk,
                instructor_id=self.i01.pk,
                now=self.now,
            )
        resolved = services.resolve_disruption(
            lesson_id=lesson.pk,
            vehicle_id=self.car["CAR07"].pk,
            instructor_id=self.i02.pk,
            now=self.now,
        )
        self.assertEqual(resolved.status, Lesson.Status.BOOKED)
        self.assertEqual(resolved.instructor_id, self.i02.pk)

    def test_leave_is_idempotent(self):
        services.mark_instructor_leave(instructor_id=self.i01.pk, date=self.day, now=self.now)
        _leave, created, impacted = services.mark_instructor_leave(
            instructor_id=self.i01.pk, date=self.day, now=self.now
        )
        self.assertFalse(created)
        self.assertEqual(len(impacted), 0)
        self.assertEqual(InstructorLeave.objects.count(), 1)

    def test_breakdown_suggestions_ordering_and_no_duplicate_incident(self):
        instructor_user = role_user("coach_i01", "instructor")
        instructor = Instructor.objects.get(pk=self.i01.pk)
        instructor.user = instructor_user
        instructor.save()
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        # Give CAR08 extra booked minutes that day so ordering is visible.
        self.book(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR08"],
            clock=time(8, 0),
        )
        outage, created, impacted = services.report_breakdown(
            user=instructor_user, lesson_id=lesson.pk, reason="Car will not start", now=self.now
        )
        self.assertTrue(created)
        self.assertEqual([item.pk for item in impacted], [lesson.pk])
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        self.assertEqual(lesson.disruption_reason.startswith("CAR07 unavailable"), True)
        self.assertEqual(services._credit_totals(self.learner)["available"], 19)

        outage2, created2, _impacted2 = services.report_breakdown(
            user=instructor_user, lesson_id=lesson.pk, now=self.now
        )
        self.assertFalse(created2)
        self.assertEqual(outage2.pk, outage.pk)
        self.assertEqual(VehicleOutage.objects.count(), 1)

        suggestions = services.suggest_vehicles_for_lesson(lesson)
        codes = [item["vehicle"].code for item in suggestions]
        self.assertNotIn("CAR07", codes)
        self.assertNotIn("SCOOT01", codes)
        self.assertEqual(codes[0], "CAR01")
        self.assertIn("Fewest teaching minutes", suggestions[0]["reason"])
        pairs = [(item["minutes"], item["vehicle"].code) for item in suggestions]
        self.assertEqual(pairs, sorted(pairs))
        car08 = next(item for item in suggestions if item["vehicle"].code == "CAR08")
        self.assertEqual(car08["minutes"], 45)

    def test_no_spare_unresolved_and_penalty_free_release(self):
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        for vehicle in self.cars:
            if vehicle.pk != self.car["CAR07"].pk:
                VehicleOutage.objects.create(
                    vehicle=vehicle,
                    starts_at=aware(self.day, time(6, 0)),
                    ends_at=None,
                    reason="Workshop",
                )
        _outage, _created, impacted = services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk, reason="Breakdown", now=self.now
        )
        self.assertEqual(len(impacted), 1)
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        self.assertEqual(services.suggest_vehicles_for_lesson(lesson), [])
        before = services._credit_totals(self.learner)
        self.assertEqual((before["reserved"], before["used"]), (1, 0))

        released = services.cancel_lesson(
            lesson_id=lesson.pk, school=True, reason="School breakdown", now=self.now
        )
        self.assertEqual(released.status, Lesson.Status.CANCELLED)
        after = services._credit_totals(self.learner)
        self.assertEqual((after["reserved"], after["used"], after["available"]), (0, 0, 20))
        with self.assertRaisesMessage(services.ScheduleError, "active lesson"):
            services.cancel_lesson(lesson_id=lesson.pk, school=True, now=self.now)

    def test_stale_recommendation_and_repeat_resolution(self):
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk, reason="Breakdown", now=self.now
        )
        lesson.refresh_from_db()
        first_choice = services.suggest_vehicles_for_lesson(lesson)[0]["vehicle"]
        self.book(
            learner=self.peer,
            instructor=self.i02,
            vehicle=first_choice,
            clock=time(7, 0),
        )
        with self.assertRaises(services.ScheduleError):
            services.resolve_disruption(
                lesson_id=lesson.pk, vehicle_id=first_choice.pk, now=self.now
            )
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        resolved = services.resolve_disruption(
            lesson_id=lesson.pk, vehicle_id=self.car["CAR02"].pk, now=self.now
        )
        self.assertEqual((resolved.pk, resolved.status), (lesson.pk, Lesson.Status.BOOKED))
        with self.assertRaisesMessage(services.ScheduleError, "no longer waiting"):
            services.resolve_disruption(
                lesson_id=lesson.pk, vehicle_id=self.car["CAR03"].pk, now=self.now
            )

    def test_closing_outage_does_not_restore_booking(self):
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        outage, _created, _impacted = services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk, now=self.now
        )
        closed = services.close_outage(outage_id=outage.pk, now=aware(self.day, time(6, 0)))
        self.assertIsNotNone(closed.ends_at)
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        with self.assertRaisesMessage(services.ScheduleError, "already closed"):
            services.close_outage(outage_id=outage.pk, now=aware(self.day, time(6, 30)))

    def test_bounded_outage_only_flags_overlapping_bookings_and_respects_adjacency(self):
        now = aware(self.day, time(6, 30))
        overlapping = self.book(
            learner=self.learner, vehicle=self.car["CAR07"], clock=time(6, 30)
        )
        adjacent = self.book(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR07"],
            day=self.day,
            clock=time(7, 15),
        )
        tomorrow_lesson = self.book(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR07"],
            day=self.day + timedelta(days=1),
            clock=time(7, 0),
        )
        # Outage [06:30, 07:15) overlaps [06:30, 07:15), not adjacent [07:15, 08:00), not tomorrow [07:00, 07:45).
        outage, created, impacted = services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk,
            ends_at=aware(self.day, time(7, 15)),
            reason="Quick tyre check",
            now=now,
        )
        self.assertTrue(created)
        self.assertEqual([item.pk for item in impacted], [overlapping.pk])
        overlapping.refresh_from_db()
        adjacent.refresh_from_db()
        tomorrow_lesson.refresh_from_db()
        self.assertEqual(overlapping.status, Lesson.Status.NEEDS_RESCHEDULE)
        self.assertEqual(adjacent.status, Lesson.Status.BOOKED)
        self.assertEqual(tomorrow_lesson.status, Lesson.Status.BOOKED)

        # Repeated bounded report is idempotent and leaves adjacent/tomorrow untouched.
        outage2, created2, impacted2 = services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk,
            ends_at=aware(self.day, time(7, 15)),
            reason="Duplicate check",
            now=now,
        )
        self.assertFalse(created2)
        self.assertEqual(outage2.pk, outage.pk)
        self.assertEqual(impacted2, [])
        self.assertEqual(VehicleOutage.objects.count(), 1)
        adjacent.refresh_from_db()
        tomorrow_lesson.refresh_from_db()
        self.assertEqual(adjacent.status, Lesson.Status.BOOKED)
        self.assertEqual(tomorrow_lesson.status, Lesson.Status.BOOKED)

        # Bounded outage closing in 15 min from a later window does not flag tomorrow 07:00.
        short_now = aware(self.day, time(10, 0))
        services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk,
            ends_at=short_now + timedelta(minutes=15),
            reason="Short inspection",
            now=short_now,
        )
        tomorrow_lesson.refresh_from_db()
        self.assertEqual(tomorrow_lesson.status, Lesson.Status.BOOKED)

    def test_open_ended_outage_flags_future_days(self):
        tomorrow_lesson = self.book(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR07"],
            day=self.day + timedelta(days=1),
            clock=time(7, 0),
        )
        today_lesson = self.book(
            learner=self.learner,
            vehicle=self.car["CAR07"],
            clock=time(7, 0),
        )
        _outage, created, impacted = services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk,
            ends_at=None,
            reason="Engine overhaul",
            now=self.now,
        )
        self.assertTrue(created)
        self.assertEqual(
            {item.pk for item in impacted}, {today_lesson.pk, tomorrow_lesson.pk}
        )
        today_lesson.refresh_from_db()
        tomorrow_lesson.refresh_from_db()
        self.assertEqual(today_lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        self.assertEqual(tomorrow_lesson.status, Lesson.Status.NEEDS_RESCHEDULE)

    def test_both_instructor_and_vehicle_disruption_need_both_replacements(self):
        instructor_user = role_user("coach_dual", "instructor")
        instructor = Instructor.objects.get(pk=self.i01.pk)
        instructor.user = instructor_user
        instructor.save()
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        services.mark_instructor_leave(instructor_id=self.i01.pk, date=self.day, now=self.now)
        services.report_breakdown(user=instructor_user, lesson_id=lesson.pk, now=self.now)
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.NEEDS_RESCHEDULE)
        with self.assertRaisesMessage(services.ScheduleError, "leave"):
            services.resolve_disruption(
                lesson_id=lesson.pk,
                vehicle_id=self.car["CAR01"].pk,
                instructor_id=self.i01.pk,
                now=self.now,
            )
        with self.assertRaisesMessage(services.ScheduleError, "out of service"):
            services.resolve_disruption(
                lesson_id=lesson.pk,
                vehicle_id=self.car["CAR07"].pk,
                instructor_id=self.i02.pk,
                now=self.now,
            )
        resolved = services.resolve_disruption(
            lesson_id=lesson.pk,
            vehicle_id=self.car["CAR01"].pk,
            instructor_id=self.i02.pk,
            now=self.now,
        )
        self.assertEqual(resolved.status, Lesson.Status.BOOKED)

    def test_completion_once_with_progress_and_permissions(self):
        assigned_user = role_user("assigned_coach", "instructor")
        other_user = role_user("other_coach", "instructor")
        self.i01.user = assigned_user
        self.i01.save()
        self.i02.user = other_user
        self.i02.save()
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        before_end = aware(self.day, time(7, 44))
        ended = aware(self.day, time(7, 45))
        with self.assertRaisesMessage(services.ScheduleError, "not ended"):
            services.complete_lesson(
                lesson_id=lesson.pk,
                user=assigned_user,
                skill="Reverse parking",
                rating=4,
                note="Steady steering.",
                now=before_end,
            )
        with self.assertRaises(PermissionDenied):
            services.complete_lesson(
                lesson_id=lesson.pk,
                user=other_user,
                skill="Reverse parking",
                rating=4,
                note="Steady steering.",
                now=ended,
            )
        with self.assertRaisesMessage(services.ScheduleError, "ID-like"):
            services.complete_lesson(
                lesson_id=lesson.pk,
                user=assigned_user,
                skill="Reverse parking",
                rating=4,
                note="Card 123456789012 checked.",
                now=ended,
            )
        with self.assertRaisesMessage(services.ScheduleError, "rating"):
            services.complete_lesson(
                lesson_id=lesson.pk,
                user=assigned_user,
                skill="Reverse parking",
                rating=6,
                note="Steady steering.",
                now=ended,
            )
        done = services.complete_lesson(
            lesson_id=lesson.pk,
            user=assigned_user,
            skill="Reverse parking",
            rating=4,
            note="Reverse parking needs practice. Steering is consistent.",
            now=ended,
        )
        self.assertEqual(done.status, Lesson.Status.COMPLETED)
        self.assertEqual((done.skill, done.rating), ("Reverse parking", 4))
        self.assertEqual(done.completed_at, ended)
        totals = services._credit_totals(self.learner)
        self.assertEqual((totals["used"], totals["reserved"], totals["available"]), (1, 0, 19))
        with self.assertRaisesMessage(services.ScheduleError, "once"):
            services.complete_lesson(
                lesson_id=lesson.pk,
                user=assigned_user,
                skill="Reverse parking",
                rating=4,
                note="Duplicate submission.",
                now=ended,
            )
        lesson.refresh_from_db()
        self.assertEqual(lesson.note, "Reverse parking needs practice. Steering is consistent.")

    def test_free_text_privacy_checks(self):
        cases = [
            "Aadhaar 1234 5678 9012",
            "PAN ABCDE1234F",
            "Licence MH12 20190001234",
            "Vehicle MH12AB1234",
            "Phone 9876543210",
        ]
        for text in cases:
            with self.subTest(text=text):
                with self.assertRaisesMessage(services.ScheduleError, "ID-like"):
                    services._clean_text(text, field_name="note", max_length=400)
        self.assertEqual(
            services._clean_text("Reverse parking needs practice.", field_name="note", max_length=400),
            "Reverse parking needs practice.",
        )
        with self.assertRaisesMessage(services.ScheduleError, "under 10"):
            services._clean_text("a" * 20, field_name="note", max_length=10)

    def test_busy_database_retry_message(self):
        with patch.object(
            Lesson.objects, "create", side_effect=OperationalError("database is locked")
        ):
            with self.assertRaisesMessage(services.BusyError, "Please try again"):
                self.book(learner=self.learner, vehicle=self.car["CAR01"], clock=time(8, 0))

    def test_summary_scoping_and_next_lesson(self):
        lesson = self.book(learner=self.learner, vehicle=self.car["CAR07"], clock=time(7, 0))
        services.mark_vehicle_unavailable(
            vehicle_id=self.car["CAR07"].pk, now=self.now
        )
        admin_user = role_user("admin_summary", "admin")
        learner_user = role_user("learner_summary", "learner")
        self.learner.user = learner_user
        self.learner.save()
        with patch("django.utils.timezone.now", return_value=self.now):
            admin_summary = services.summary(admin_user)
            learner_summary = services.summary(learner_user)
        self.assertEqual(admin_summary["unresolved"], 1)
        self.assertIsNone(admin_summary["available"])
        self.assertEqual(learner_summary["unresolved"], 1)
        self.assertEqual(
            (learner_summary["available"], learner_summary["reserved"], learner_summary["used"]),
            (19, 1, 0),
        )


class TimetableViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = role_user("admin_view", "admin")
        cls.learner_user = role_user("learner_view", "learner")
        cls.coach_user = role_user("coach_view", "instructor")
        cls.other_coach_user = role_user("coach_other_view", "instructor")
        cls.i01 = Instructor.objects.create(
            code="I01", name="Coach One", shift_start=time(6), shift_end=time(13), user=cls.coach_user
        )
        cls.i02 = Instructor.objects.create(
            code="I02", name="Coach Two", shift_start=time(6), shift_end=time(13), user=cls.other_coach_user
        )
        cls.cars = [
            Vehicle.objects.create(code=f"CAR{number:02}", kind="car")
            for number in range(1, 13)
        ]
        cls.car = {vehicle.code: vehicle for vehicle in cls.cars}
        ready_profiles()
        cls.learner = Learner.objects.create(
            name="Demo Learner",
            phone="0000000001",
            stage="enrolled",
            course_code="car",
            pickup="Learner Secret Gate",
            preferred_time="Morning",
            instructor_preference="Coach One",
            user=cls.learner_user,
        )
        cls.peer = Learner.objects.create(
            name="Demo Peer",
            phone="0000000002",
            stage="enrolled",
            course_code="car",
            pickup="Peer Private Gate",
        )
        cls.today = timezone.localdate()
        cls.now = timezone.now()

    def future_day(self, offset=1):
        return self.today + timedelta(days=offset)

    def make_lesson(self, learner=None, instructor=None, vehicle=None, day=None, clock=time(7, 0), status="booked"):
        day = day or self.future_day()
        start = aware(day, clock)
        return Lesson.objects.create(
            learner=learner or self.learner,
            instructor=instructor or self.i01,
            vehicle=vehicle or self.car["CAR07"],
            start=start,
            end=start + timedelta(minutes=45),
            status=status,
        )

    def test_week_grid_scopes_simultaneous_lessons_and_preserves_filters(self):
        monday = date(2030, 1, 7)
        own = self.make_lesson(day=monday)
        peer = self.make_lesson(self.peer, self.i02, self.car["CAR01"], day=monday)
        outside = self.make_lesson(day=monday + timedelta(days=7))
        url = reverse("timetable:day") + "?date=2030-01-13"
        for user in (self.admin, self.coach_user, self.learner_user):
            self.client.force_login(user)
            page = self.client.get(url)
            self.assertContains(page, f"date=2030-01-07#lesson-{own.pk}")
            self.assertNotContains(page, f"#lesson-{outside.pk}")
            self.assertContains(page, f"#lesson-{peer.pk}", count=int(user == self.admin))
        self.client.force_login(self.admin)
        page = self.client.get(url + "&vehicle=" + str(own.vehicle_id))
        self.assertNotContains(page, f"#lesson-{peer.pk}")
        self.assertContains(page, f"date=2030-01-20&amp;vehicle={own.vehicle_id}")

    def test_role_day_scoping_and_admin_controls(self):
        self.make_lesson()
        self.make_lesson(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR01"],
            clock=time(8, 0),
        )
        day_url = reverse("timetable:day") + f"?date={self.future_day().isoformat()}"
        self.client.force_login(self.admin)
        response = self.client.get(day_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demo Learner")
        self.assertContains(response, "Demo Peer")
        self.assertContains(response, "Book a lesson")
        self.assertContains(response, "Learner Secret Gate")

        self.client.force_login(self.learner_user)
        response = self.client.get(day_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demo Learner")
        self.assertNotContains(response, "Demo Peer")
        self.assertNotContains(response, "Peer Private Gate")
        self.assertNotContains(response, "Book a lesson")

        self.client.force_login(self.coach_user)
        response = self.client.get(day_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Learner Secret Gate")
        self.assertNotContains(response, "Peer Private Gate")
        self.assertNotContains(response, "Demo Peer")

        self.client.force_login(self.other_coach_user)
        response = self.client.get(day_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Learner Secret Gate")
        self.assertContains(response, "Peer Private Gate")

    def test_action_permissions_and_http_methods(self):
        lesson = self.make_lesson()
        for name, kwargs in {
            "book": {},
            "move": {"lesson_id": lesson.pk},
            "cancel": {"lesson_id": lesson.pk},
            "resolve": {"lesson_id": lesson.pk},
            "leave": {},
            "outage": {},
            "release": {"lesson_id": lesson.pk},
        }.items():
            url = reverse(f"timetable:{name}", kwargs=kwargs)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(self.coach_user)
        for name, kwargs in {
            "complete": {"lesson_id": lesson.pk},
            "breakdown": {"lesson_id": lesson.pk},
        }.items():
            url = reverse(f"timetable:{name}", kwargs=kwargs)
            self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(self.admin)
        self.assertEqual(
            self.client.get(reverse("timetable:complete", args=[lesson.pk])).status_code,
            403,
        )
        self.client.force_login(self.learner_user)
        for name, kwargs in {
            "book": {},
            "cancel": {"lesson_id": lesson.pk},
            "complete": {"lesson_id": lesson.pk},
            "breakdown": {"lesson_id": lesson.pk},
        }.items():
            url = reverse(f"timetable:{name}", kwargs=kwargs)
            self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.force_login(self.coach_user)
        self.assertEqual(self.client.post(reverse("timetable:book"), {}).status_code, 403)
        self.client.force_login(self.other_coach_user)
        denied = self.client.post(
            reverse("timetable:breakdown", args=[lesson.pk]), {"reason": "x"}
        )
        self.assertEqual(denied.status_code, 403)
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)

        self.client.force_login(self.coach_user)
        self.assertEqual(
            self.client.post(
                reverse("timetable:breakdown", args=[lesson.pk]), {"reason": "x"}
            ).status_code,
            302,
        )
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)
        self.assertTrue(lesson.change_pending)
        self.assertNotEqual(lesson.vehicle.code, "CAR07")

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        self.assertEqual(
            csrf_client.post(
                reverse("timetable:book"),
                {
                    "learner": self.peer.pk,
                    "instructor": self.i02.pk,
                    "vehicle": self.car["CAR02"].pk,
                    "date": self.future_day().isoformat(),
                    "start_time": "09:00",
                },
            ).status_code,
            403,
        )

    def test_busy_message_in_view(self):
        self.client.force_login(self.admin)
        with patch(
            "timetable.views.services.create_lesson",
            side_effect=services.BusyError("The timetable is busy. Please try again."),
        ):
            response = self.client.post(
                reverse("timetable:book"),
                {
                    "learner": self.learner.pk,
                    "instructor": self.i01.pk,
                    "vehicle": self.car["CAR01"].pk,
                    "date": self.future_day().isoformat(),
                    "start_time": "09:00",
                    "return_date": self.future_day().isoformat(),
                },
                follow=True,
            )
        self.assertContains(response, "Please try again")

    def test_admin_booking_moving_cancel_and_conflict_message(self):
        self.client.force_login(self.admin)
        day = self.future_day()
        payload = {
            "learner": self.learner.pk,
            "instructor": self.i01.pk,
            "vehicle": self.car["CAR07"].pk,
            "date": day.isoformat(),
            "start_time": "07:00",
            "return_date": day.isoformat(),
        }
        response = self.client.post(reverse("timetable:book"), payload, follow=True)
        self.assertContains(response, "Lesson booked")
        lesson = Lesson.objects.get()
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)
        self.assertEqual(timezone.localtime(lesson.end).time(), time(7, 45))

        conflict = self.client.post(
            reverse("timetable:book"),
            {**payload, "start_time": "07:30"},
            follow=True,
        )
        self.assertContains(conflict, "learner already has")
        self.assertEqual(Lesson.objects.count(), 1)

        move = self.client.post(
            reverse("timetable:move", args=[lesson.pk]),
            {
                "instructor": self.i02.pk,
                "vehicle": self.car["CAR01"].pk,
                "date": day.isoformat(),
                "start_time": "07:45",
                "version": lesson.updated_at.isoformat(),
                "return_date": day.isoformat(),
            },
            follow=True,
        )
        self.assertContains(move, "Move proposed")
        lesson.refresh_from_db()
        # Original booking remains intact until the learner accepts the proposed move.
        self.assertTrue(lesson.has_proposal)
        self.assertEqual(lesson.start, aware(day, time(7, 0)))
        self.assertEqual(lesson.proposed_start, aware(day, time(7, 45)))
        self.assertEqual(lesson.proposed_vehicle_id, self.car["CAR01"].pk)
        recovery.respond(lesson.pk, self.learner, lesson.updated_at, "accept", self.learner_user)
        lesson.refresh_from_db()
        self.assertEqual(lesson.start, aware(day, time(7, 45)))
        self.assertEqual(lesson.vehicle_id, self.car["CAR01"].pk)

        cancelled = self.client.post(
            reverse("timetable:cancel", args=[lesson.pk]),
            {"version": lesson.updated_at.isoformat(), "return_date": day.isoformat()},
            follow=True,
        )
        self.assertContains(cancelled, "cancelled")
        lesson.refresh_from_db()
        self.assertTrue(lesson.status in (Lesson.Status.CANCELLED, Lesson.Status.LATE_CANCELLED))

    def test_admin_leave_outage_resolve_and_release(self):
        self.client.force_login(self.admin)
        day = self.future_day()
        lesson = self.make_lesson(day=day)
        response = self.client.post(
            reverse("timetable:leave"),
            {
                "instructor": self.i01.pk,
                "date": day.isoformat(),
                "reason": "Training day",
                "return_date": day.isoformat(),
            },
            follow=True,
        )
        self.assertContains(response, "Replacement offers: 1")
        lesson.refresh_from_db()
        self.assertTrue(lesson.change_pending)
        self.assertEqual((lesson.status, lesson.instructor_id), (Lesson.Status.BOOKED, self.i02.pk))
        self.assertEqual(lesson.vehicle.code, "CAR07")
        version = lesson.updated_at

        outage_response = self.client.post(
            reverse("timetable:outage"),
            {
                "vehicle": self.car["CAR07"].pk,
                "reason": "Clutch issue",
                "return_date": day.isoformat(),
            },
            follow=True,
        )
        self.assertContains(outage_response, "Replacement offers: 1")
        lesson.refresh_from_db()
        self.assertTrue(lesson.change_pending)
        self.assertNotEqual(lesson.vehicle.code, "CAR07")
        with self.assertRaises(services.ScheduleError):
            recovery.respond(lesson.pk, self.learner, version, "accept", self.learner_user)
        release = self.client.post(
            reverse("timetable:release", args=[lesson.pk]),
            {"reason": "School disruption", "version": lesson.updated_at.isoformat(), "return_date": day.isoformat()},
            follow=True,
        )
        self.assertContains(release, "without charging")
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.CANCELLED)

    def test_decline_is_free_and_replay_cannot_accept(self):
        row = self.make_lesson()
        self.client.force_login(self.admin)
        self.client.post(reverse("timetable:emergency", args=[row.pk]),
                         {"version": row.updated_at.isoformat(), "not_started": "on"})
        row.refresh_from_db()
        self.assertEqual(row.instructor, self.i02)
        self.assertTrue(row.change_pending)
        now = row.start - timedelta(minutes=1)
        with self.assertRaises(services.ScheduleError):
            recovery.respond(row.pk, self.peer, row.updated_at, "accept", self.admin, now)
        with self.assertRaises(services.ScheduleError):
            services.complete_lesson(lesson_id=row.pk, user=self.other_coach_user,
                                     skill="Turns", rating=4, note="Good", now=row.end)
        recovery.respond(row.pk, self.learner, row.updated_at, "decline", self.learner_user, now)
        with self.assertRaises(services.ScheduleError):
            recovery.respond(row.pk, self.learner, row.updated_at, "accept", self.learner_user, now)
        self.assertEqual(services._credit_totals(self.learner)["used"], 0)
        self.assertEqual(services._credit_totals(self.learner)["reserved"], 0)

    def test_leave_approval_protects_in_progress_and_expires_once(self):
        from .models import LeaveRequest
        active = self.make_lesson()
        later = self.make_lesson(clock=time(10))
        day = self.future_day()
        application = LeaveRequest.objects.create(instructor=self.i01, date=day)
        self.client.force_login(self.admin)
        with patch("django.utils.timezone.now", return_value=active.start + timedelta(minutes=10)):
            self.client.post(reverse("timetable:leave_decide", args=[application.pk, "approve"]))
        active.refresh_from_db()
        later.refresh_from_db()
        self.assertFalse(active.change_pending)
        self.assertEqual(active.status, "booked")
        self.assertTrue(later.change_pending)
        self.assertEqual(later.instructor, self.i02)
        for _ in range(2):
            recovery.sweep(later.recovery_due)
        later.refresh_from_db()
        self.assertEqual(later.status, "cancelled")
        self.assertEqual(later.events.filter(action="Offer expired").count(), 1)
        self.assertEqual(services._credit_totals(self.learner)["reserved"], 1)

    def test_waitlist_offers_only_once(self):
        from .models import WaitEntry
        row = self.make_lesson(self.peer)
        self.client.force_login(self.learner_user)
        for _ in range(2):
            self.client.post(reverse("timetable:waitlist"), {"day": self.future_day()})
        self.assertEqual(WaitEntry.objects.count(), 1)
        services.cancel_lesson(lesson_id=row.pk, school=True)
        offer = Lesson.objects.get(learner=self.learner)
        self.assertTrue(offer.change_pending)
        self.assertEqual(offer.start, row.start)
        self.assertFalse(WaitEntry.objects.exists())
        self.client.post(reverse("timetable:acknowledge", args=[offer.pk]),
                         {"version": offer.updated_at.isoformat(), "decision": "accept"})
        offer.refresh_from_db()
        self.assertFalse(offer.change_pending)
        self.assertIsNone(offer.recovery_due)

    def test_no_cover_retry_after_leave_reversal(self):
        row = self.make_lesson()
        day = self.future_day()
        for i in range(8):
            for coach in [self.i01, self.i02]:
                InstructorLeave.objects.create(instructor=coach, date=day + timedelta(days=i))
        recovery.flag(row, "Instructor I01 on leave", self.now)
        self.assertEqual(recovery.retry([row.pk]), 0)
        leave = InstructorLeave.objects.get(instructor=self.i01, date=day)
        self.client.force_login(self.admin)
        self.client.post(reverse("timetable:reverse_leave", args=[leave.pk]))
        row.refresh_from_db()
        self.assertTrue(row.change_pending)
        self.assertEqual(row.instructor, self.i01)

    def test_instructor_can_cancel_own_approved_leave_only(self):
        from .models import LeaveRequest
        day = self.future_day()
        row = self.make_lesson()
        for i in range(8):
            for coach in [self.i01, self.i02]:
                InstructorLeave.objects.create(instructor=coach, date=day + timedelta(days=i))
        recovery.flag(row, "Instructor I01 on leave", self.now)
        own_leave = InstructorLeave.objects.get(instructor=self.i01, date=day)
        other_leave = InstructorLeave.objects.get(instructor=self.i02, date=day)
        req = LeaveRequest.objects.create(
            instructor=self.i01, date=day, status=LeaveRequest.Status.APPROVED
        )

        # Instructor I01 sees Cancel leave button on My leave, cannot cancel I02's leave.
        self.client.force_login(self.i01.user)
        page = self.client.get(reverse("timetable:leave_requests"))
        self.assertContains(page, "Cancel leave")
        self.assertEqual(
            self.client.post(reverse("timetable:reverse_leave", args=[other_leave.pk])).status_code,
            404,
        )
        self.assertTrue(InstructorLeave.objects.filter(pk=other_leave.pk).exists())

        # Cancelling own approved leave removes InstructorLeave, marks LeaveRequest withdrawn, and retries lessons.
        resp = self.client.post(reverse("timetable:reverse_leave", args=[own_leave.pk]), follow=True)
        self.assertContains(resp, "Leave cancelled for")
        self.assertFalse(InstructorLeave.objects.filter(pk=own_leave.pk).exists())
        req.refresh_from_db()
        self.assertEqual(req.status, LeaveRequest.Status.WITHDRAWN)
        row.refresh_from_db()
        self.assertTrue(row.change_pending)
        self.assertEqual(row.instructor, self.i01)

    def test_shift_expiry_and_weather_avoid_conflicts(self):
        row = self.make_lesson()
        self.make_lesson(self.peer, self.i02, self.car["CAR01"])
        InstructorProfile.objects.filter(instructor=self.i01).update(instructor_licence_valid_until=self.today)
        hours = {datetime.combine(self.future_day(), time(7)): (95, 2000, 10)}
        with patch("timetable.weather.forecast", return_value=hours):
            recovery.sweep(row.start - timedelta(hours=1))
        row.refresh_from_db()
        self.assertTrue(row.change_pending)
        self.assertEqual(row.instructor, self.i02)
        self.assertEqual(timezone.localtime(row.start).time(), time(8))

    def test_weather_cancellation_is_free_even_before_worker_runs(self):
        row = self.make_lesson()
        hours = {datetime.combine(self.future_day(), time(7)): (95, 2000, 10)}
        self.client.force_login(self.learner_user)
        with patch("timetable.weather.forecast", return_value=hours), patch(
                "django.utils.timezone.now", return_value=row.start - timedelta(minutes=10)):
            self.client.post(reverse("my_cancel", args=[row.pk]), {"version": row.updated_at.isoformat()})
        row.refresh_from_db()
        self.assertEqual(row.status, "cancelled")
        self.assertEqual(services._credit_totals(self.learner)["used"], 0)

    def test_no_eligible_car_releases_credit_at_deadline(self):
        row = self.make_lesson(day=self.future_day(3))
        VehicleProfile.objects.update(active=False)
        recovery.sweep(self.now)
        row.refresh_from_db()
        self.assertEqual(row.status, "needs_reschedule")
        self.assertEqual(row.recovery_due, self.now + timedelta(days=1))
        recovery.sweep(row.recovery_due)
        row.refresh_from_db()
        self.assertEqual(row.status, "cancelled")
        self.assertEqual(services._credit_totals(self.learner)["reserved"], 0)

    def test_phone_consent_only_for_walkins(self):
        row = self.make_lesson(self.peer)
        self.client.force_login(self.admin)
        self.client.post(reverse("timetable:leave"), {"instructor": self.i01.pk, "date": self.future_day()})
        row.refresh_from_db()
        self.assertTrue(row.change_pending)
        url = reverse("timetable:acknowledge", args=[row.pk])
        data = {"version": row.updated_at.isoformat(), "decision": "accept"}
        self.client.post(url, data)
        row.refresh_from_db()
        self.assertTrue(row.change_pending)
        self.client.post(url, {**data, "phone_consent": "on"})
        row.refresh_from_db()
        self.assertFalse(row.change_pending)
        self.assertEqual(row.events.first().actor, self.admin)

    def test_weather_thresholds_and_overlapping_hours(self):
        lesson = self.make_lesson(clock=time(7, 30))
        first = datetime.combine(self.future_day(), time(7))
        second = first + timedelta(hours=1)
        with self.settings(WEATHER_VISIBILITY_M=1000, WEATHER_GUST_KMH=60):
            for value, expected in [
                ((0, 1000, 59), ""),
                ((0, 999, 20), "Low visibility"),
                ((45, 1200, 10), "fog"),
                ((95, 5000, 32), "Thunderstorm"),
                ((99, 2000, 34), "hail"),
                ((82, 1500, 35), "heavy rain"),
                ((2, 1800, 60), "Storm risk"),
            ]:
                with self.subTest(value=value):
                    hours = {first: (1, 4000, 10), second: value}
                    alert, incomplete = weather.conditions(lesson, hours)
                    self.assertFalse(incomplete)
                    self.assertEqual(bool(alert), bool(expected))
                    self.assertIn(expected, alert)
            self.assertEqual(weather.conditions(lesson, {}), ("", True))
            partial = {first: (95, None, 40)}
            self.assertEqual(weather.conditions(lesson, partial), ("Thunderstorm", True))

    @patch("timetable.weather.forecast")
    def test_weather_decisions_require_authority_and_match_the_reviewed_forecast(self, forecast):
        lesson = self.make_lesson()
        other = self.make_lesson(self.peer, self.i02, self.car["CAR01"])
        hour = datetime.combine(self.future_day(), time(7))
        forecast.return_value = {hour: (95, 500, 36)}
        url = reverse("timetable:allow_weather", args=[lesson.pk])
        day = reverse("timetable:day") + f"?date={self.future_day()}"
        self.client.force_login(self.learner_user)
        learner = self.client.get(day)
        self.assertContains(learner, "Weather hold")
        self.assertNotContains(learner, "Allow this class")
        self.assertContains(self.client.get(reverse("schedule_updates")), "Weather hold")
        payload = {
            "reviewed": "yes", "version": lesson.updated_at.isoformat(),
            "conditions": "Thunderstorm · Low visibility (500 m)",
        }
        for user in (self.learner_user, self.other_coach_user):
            self.client.force_login(user)
            self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.client.force_login(self.coach_user)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.client.get(day), "Allow this class")
        for field in ("version", "conditions", "reviewed"):
            self.client.post(url, {**payload, field: ""})
        self.assertFalse(WeatherOverride.objects.exists())
        self.client.post(url, payload)
        decision = WeatherOverride.objects.get()
        self.assertEqual(decision.allowed_by, self.coach_user)
        self.assertContains(self.client.get(day), "Allowed by instructor")
        self.client.force_login(self.learner_user)
        self.assertContains(self.client.get(day), "Class allowed")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(day), "Allow this class", count=1)
        forecast.return_value = {hour: (99, 200, 40)}
        self.assertContains(self.client.get(day), "Allow this class", count=2)
        self.client.post(url, payload)
        self.assertEqual(WeatherOverride.objects.count(), 1)
        payload["conditions"] = "Thunderstorm with hail · Low visibility (200 m)"
        self.client.post(url, payload)
        self.assertTrue(WeatherOverride.objects.filter(allowed_by=self.admin, role="admin").exists())
        self.assertFalse(WeatherOverride.objects.filter(lesson=other).exists())
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)
        lesson.start += timedelta(minutes=5)
        lesson.save()
        self.assertContains(self.client.get(day), "Allow this class", count=2)

    @patch("timetable.weather.forecast")
    def test_weather_hold_blocks_live_training_until_review(self, forecast):
        lesson = self.make_lesson()
        hour = datetime.combine(self.future_day(), time(7))
        forecast.return_value = {hour: (95, 3000, 10)}
        data = dict(lesson_id=lesson.pk, user=self.coach_user, now=lesson.start, skill="", note="Steering")
        with self.assertRaisesMessage(services.ScheduleError, "Weather hold"):
            services.save_training_draft(**data)
        self.client.force_login(self.admin)
        self.client.post(reverse("timetable:allow_weather", args=[lesson.pk]), {
            "reviewed": "yes", "version": lesson.updated_at.isoformat(), "conditions": "Thunderstorm",
        })
        services.save_training_draft(**data)
        self.assertEqual(TrainingDraft.objects.get().note, "Steering")

    @patch("timetable.weather.urlopen", side_effect=TimeoutError())
    def test_weather_outage_is_visible_and_retries_are_cached(self, fetch):
        self.make_lesson()
        self.client.force_login(self.coach_user)
        from django.core.cache import cache
        cache.delete(weather.CACHE_KEY)
        self.addCleanup(cache.delete, weather.CACHE_KEY)
        with self.settings(WEATHER_ENABLED=True):
            for _ in range(2):
                page = self.client.get(reverse("timetable:day"), {"date": self.future_day()})
                self.assertContains(page, "Pune forecast unavailable")
                self.assertNotContains(page, "Allow this class")
            fetch.assert_called_once()

    def test_training_notes_are_private_and_carry_into_completion(self):
        lesson = self.make_lesson()
        url = reverse("timetable:training_note", args=[lesson.pk])
        day = reverse("timetable:day") + f"?date={self.future_day().isoformat()}"
        data = {"skill": "Left turns", "note": "Check the left mirror earlier."}
        self.client.force_login(self.coach_user)
        self.client.post(url, data)
        self.assertFalse(TrainingDraft.objects.exists())
        with patch("django.utils.timezone.now", return_value=lesson.start + timedelta(minutes=10)):
            self.assertContains(self.client.get(day), "Training notes")
            self.client.post(url, {"note": "ABCDE1234F"})
            self.assertFalse(TrainingDraft.objects.exists())
            self.client.post(url, {"note": "First observation"})
            self.client.post(url, data)
            self.assertEqual(TrainingDraft.objects.get().note, data["note"])
            self.assertContains(self.client.get(day), data["note"])
            lesson.refresh_from_db()
            self.assertEqual(lesson.note, "")
            self.assertEqual(lesson.status, Lesson.Status.BOOKED)
            for user in (self.other_coach_user, self.admin, self.learner_user):
                self.client.force_login(user)
                self.assertEqual(self.client.post(url, data).status_code, 403)
                self.assertNotContains(self.client.get(day), data["note"])
            self.client.force_login(self.coach_user)
        with patch("django.utils.timezone.now", return_value=lesson.end):
            tasks = self.client.get(reverse("timetable:tasks"))
            self.assertContains(tasks, data["note"])
            self.assertContains(tasks, 'value="Left turns"')
            self.client.post(reverse("timetable:complete", args=[lesson.pk]), {
                **data, "rating": 4, "note": "Final note after review.",
            })
            self.client.post(url, data)
            self.assertFalse(TrainingDraft.objects.exists())
            lesson.refresh_from_db()
            self.assertEqual(lesson.note, "Final note after review.")

    def test_vehicle_issue_is_reviewable_without_changing_bookings_or_availability(self):
        lesson = self.make_lesson()
        other = self.make_lesson(day=self.future_day(2))
        url = reverse("timetable:vehicle_issue", args=[lesson.pk])
        payload = {"vehicle_id": lesson.vehicle_id, "reason": "Passenger seat cover torn"}
        self.client.force_login(self.coach_user)
        page = self.client.get(reverse("timetable:day"), {"date": self.future_day()})
        self.assertContains(page, f'action="{url}"')
        self.assertContains(page, "Full breakdown")
        for _ in range(2):
            self.assertContains(self.client.post(url, payload, follow=True), "Bookings are unchanged")
        issue = VehicleIssue.objects.get()
        self.assertEqual(issue.note, payload["reason"])
        self.assertEqual(issue.vehicle, lesson.vehicle)
        self.assertEqual(issue.instructor, self.i01)
        self.assertFalse(VehicleOutage.objects.exists())
        for item in (lesson, other):
            item.refresh_from_db()
            self.assertEqual(item.status, Lesson.Status.BOOKED)
        review = reverse("timetable:review_issue", args=[issue.pk])
        self.assertEqual(self.client.post(review).status_code, 403)
        self.client.force_login(self.admin)
        fleet_url = reverse("timetable:fleet")
        self.assertContains(self.client.get(fleet_url), "Vehicle issues awaiting review")
        vehicle = self.client.get(reverse("timetable:vehicle_detail", args=[issue.vehicle_id]))
        self.assertContains(vehicle, payload["reason"])
        self.assertContains(self.client.post(review, follow=True), "Issue marked as reviewed")
        self.assertNotContains(self.client.get(fleet_url), "Vehicle issues awaiting review")
        self.assertFalse(VehicleOutage.objects.exists())

    def test_vehicle_issue_rejects_unassigned_stale_or_invalid_reports(self):
        lesson = self.make_lesson()
        url = reverse("timetable:vehicle_issue", args=[lesson.pk])
        payload = {"vehicle_id": lesson.vehicle_id, "reason": "Torn seat cover"}
        for user in (self.admin, self.other_coach_user, self.learner_user):
            self.client.force_login(user)
            self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.client.force_login(self.coach_user)
        self.assertEqual(self.client.get(url).status_code, 405)
        for reason in ("", " ", "ABCDE1234F", "x" * 161):
            self.client.post(url, {**payload, "reason": reason})
        lesson.vehicle = self.car["CAR01"]
        lesson.save(update_fields=["vehicle"])
        self.assertContains(self.client.post(url, payload, follow=True), "assignment changed")
        self.client.post(reverse("timetable:breakdown", args=[lesson.pk]), payload)
        self.assertFalse(VehicleIssue.objects.exists())
        self.assertFalse(VehicleOutage.objects.exists())

    def test_instructor_tasks_are_private_and_completion_returns_to_queue(self):
        yesterday = self.today - timedelta(days=1)
        own = self.make_lesson(day=yesterday)
        self.make_lesson(self.peer, self.i02, self.car["CAR01"], day=yesterday)
        self.make_lesson(day=self.future_day())
        url = reverse("timetable:tasks")
        for user in (self.admin, self.learner_user):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.coach_user)
        home = self.client.get(reverse("home"))
        self.assertContains(home, "1 lesson note due")
        self.assertContains(home, "Learner Secret Gate")
        self.assertNotContains(home, "Demo Peer")
        day = self.client.get(reverse("timetable:day"), {"date": yesterday.isoformat()})
        self.assertContains(day, f'?lesson={own.pk}#entry-{own.pk}')
        self.assertNotContains(day, "Save completion")
        tasks = self.client.get(url)
        self.assertEqual(tasks.context["pending_completion"], [own])
        self.assertNotContains(tasks, "Demo Peer")
        saved = self.client.post(
            reverse("timetable:complete", args=[own.pk]),
            {"return_to": "tasks", "skill": "Parking", "rating": "4", "note": "Good control."},
            follow=True,
        )
        self.assertRedirects(saved, url)
        self.assertContains(saved, "All lesson notes are up to date")
        self.assertNotContains(saved, "Save completion")

    def test_instructor_tasks_separate_tests_from_practice_and_focus_requested_lesson(self):
        yesterday = self.today - timedelta(days=1)
        first = self.make_lesson(day=yesterday)
        second = self.make_lesson(day=yesterday, clock=time(8))
        test = self.make_lesson(day=yesterday, clock=time(9))
        test.purpose = Lesson.Purpose.TEST
        test.save(update_fields=["purpose"])
        self.client.force_login(self.coach_user)
        page = self.client.get(reverse("timetable:tasks"), {"lesson": second.pk})
        self.assertEqual(page.context["pending_completion"], [first, second])
        self.assertContains(page, f'id="entry-{second.pk}" open')
        self.assertContains(page, reverse("timetable:test_check", args=[test.pk]))
        self.assertContains(page, "Update odometer &amp; issues")
        self.assertNotContains(page, reverse("timetable:complete", args=[test.pk]))

    def test_instructor_completion_and_other_instructor_denied(self):
        day = self.future_day()
        lesson = self.make_lesson(day=day)
        past_lesson = self.make_lesson(
            day=self.today - timedelta(days=1), vehicle=self.car["CAR01"]
        )
        self.client.force_login(self.other_coach_user)
        response = self.client.post(
            reverse("timetable:complete", args=[past_lesson.pk]),
            {"skill": "Parking", "rating": "4", "note": "Good control."},
        )
        self.assertEqual(response.status_code, 403)
        past_lesson.refresh_from_db()
        self.assertEqual(past_lesson.status, Lesson.Status.BOOKED)

        self.client.force_login(self.coach_user)
        response = self.client.post(
            reverse("timetable:complete", args=[past_lesson.pk]),
            {"skill": "Parking", "rating": "4", "note": "Card ABCDE1234F"},
            follow=True,
        )
        self.assertContains(response, "ID-like")
        past_lesson.refresh_from_db()
        self.assertEqual(past_lesson.status, Lesson.Status.BOOKED)
        response = self.client.post(
            reverse("timetable:complete", args=[past_lesson.pk]),
            {"skill": "Parking", "rating": "4", "note": "Good control."},
            follow=True,
        )
        self.assertContains(response, "progress saved")
        past_lesson.refresh_from_db()
        self.assertEqual(past_lesson.status, Lesson.Status.COMPLETED)
        self.assertEqual(past_lesson.note, "Good control.")
        self.assertEqual(lesson.status, Lesson.Status.BOOKED)

    def test_history_access_scoping(self):
        active = self.make_lesson()
        completed = self.make_lesson(
            day=self.today - timedelta(days=2), status=Lesson.Status.COMPLETED
        )
        completed.skill = "Reverse parking"
        completed.rating = 4
        completed.note = "Reverse parking needs practice."
        completed.save()
        peer_lesson = self.make_lesson(
            learner=self.peer,
            instructor=self.i02,
            vehicle=self.car["CAR01"],
            day=self.today - timedelta(days=2),
            clock=time(8, 0),
            status=Lesson.Status.COMPLETED,
        )
        peer_lesson.skill = "Peer skill"
        peer_lesson.note = "Peer private note."
        peer_lesson.save()

        self.client.force_login(self.learner_user)
        own = self.client.get(reverse("timetable:history", args=[self.learner.pk]))
        self.assertEqual(own.status_code, 200)
        self.assertContains(own, "Reverse parking needs practice.")
        denied = self.client.get(reverse("timetable:history", args=[self.peer.pk]))
        self.assertIn(denied.status_code, (403, 404))
        self.assertNotContains(denied, "Peer private note.", status_code=denied.status_code)

        self.client.force_login(self.admin)
        admin = self.client.get(reverse("timetable:history", args=[self.peer.pk]))
        self.assertEqual(admin.status_code, 200)
        self.assertContains(admin, "Peer private note.")

        self.client.force_login(self.coach_user)
        allowed = self.client.get(reverse("timetable:history", args=[self.learner.pk]))
        self.assertEqual(allowed.status_code, 200)
        self.assertContains(allowed, "Reverse parking needs practice.")
        instructor_denied = self.client.get(reverse("timetable:history", args=[self.peer.pk]))
        self.assertEqual(instructor_denied.status_code, 403)
        self.assertNotContains(instructor_denied, "Peer private note.", status_code=403)

        active.status = Lesson.Status.COMPLETED
        active.skill = "Done"
        active.rating = 5
        active.note = "Done."
        active.save()
        ended_access = self.client.get(reverse("timetable:history", args=[self.learner.pk]))
        self.assertEqual(ended_access.status_code, 403)


class TimetableSeedTests(TestCase):
    def test_seed_is_repeatable_and_relative_to_today(self):
        day = date(2030, 3, 10)
        instructor = Instructor.objects.create(
            code="I01", name="Coach One", shift_start=time(6), shift_end=time(13)
        )
        for number in range(1, 13):
            Vehicle.objects.create(code=f"CAR{number:02}", kind="car")
        learner = Learner.objects.create(
            name="Demo Learner",
            phone="0000000001",
            stage="enrolled",
            course_code="car",
        )
        timetable_seed.seed(day)
        count = Lesson.objects.count()
        timetable_seed.seed(day)
        self.assertEqual(Lesson.objects.count(), count)
        self.assertEqual(count, 13)
        future = Lesson.objects.get(seed_key="demo-car07-tomorrow")
        self.assertEqual(future.status, Lesson.Status.BOOKED)
        self.assertEqual(future.learner_id, learner.pk)
        self.assertEqual(future.instructor_id, instructor.pk)
        self.assertEqual(future.vehicle.code, "CAR07")
        self.assertEqual(timezone.localtime(future.start).date(), day + timedelta(days=1))
        self.assertEqual(timezone.localtime(future.start).time(), time(7, 0))
        self.assertEqual(
            Lesson.objects.filter(seed_key__startswith="demo-completed-").count(), 11
        )
        pending = Lesson.objects.get(seed_key="demo-pending-12")
        self.assertEqual(pending.status, Lesson.Status.BOOKED)
        self.assertEqual(timezone.localtime(pending.start).date(), day - timedelta(days=1))
        self.assertLess(pending.end, aware(day, time(0, 0)))


class ConcurrentBookingTests(TransactionTestCase):
    def test_simultaneous_requests_cannot_double_book(self):
        day = date(2030, 1, 7)
        now = aware(day, time(5, 0))
        instructor = Instructor.objects.create(
            code="I01", name="Coach One", shift_start=time(6), shift_end=time(13)
        )
        vehicle = Vehicle.objects.create(code="CAR07", kind="car")
        first = Learner.objects.create(
            name="Demo Learner", phone="0000000001", stage="enrolled", course_code="car"
        )
        second = Learner.objects.create(
            name="Demo Peer", phone="0000000002", stage="enrolled", course_code="car"
        )
        ready_profiles()
        barrier = threading.Barrier(2)
        successes = []
        conflicts = []

        def worker(learner_id):
            try:
                barrier.wait(timeout=5)
                lesson = services.create_lesson(
                    learner_id=learner_id,
                    instructor_id=instructor.pk,
                    vehicle_id=vehicle.pk,
                    date=day,
                    start_time=time(7, 0),
                    now=now,
                )
                successes.append(lesson.pk)
            except services.ScheduleError as exc:
                conflicts.append(str(exc))
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=worker, args=(first.pk,)),
            threading.Thread(target=worker, args=(second.pk,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
        self.assertEqual(Lesson.objects.count(), 1)
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(conflicts), 1)


class FleetAndInstructorPanelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.day = timezone.localdate()
        cls.admin = role_user("fleet_admin", "admin")
        cls.coach_user = role_user("fleet_coach", "instructor")
        cls.learner_user = role_user("fleet_learner", "learner")
        cls.i01 = Instructor.objects.create(
            code="I01",
            name="Demo Coach 1",
            shift_start=time(6, 0),
            shift_end=time(13, 0),
            user=cls.coach_user,
        )
        cls.car01 = Vehicle.objects.create(code="CAR01", kind="car")
        cls.car07 = Vehicle.objects.create(code="CAR07", kind="car")
        cls.scoot01 = Vehicle.objects.create(code="SCOOT01", kind="scooter")
        ready_profiles()
        cls.learner = Learner.objects.create(
            name="Demo Fleet Learner",
            phone="0000000001",
            stage="enrolled",
            course_code="car",
            user=cls.learner_user,
        )

    def test_fleet_and_instructor_routes_are_admin_only(self):
        urls = [
            reverse("timetable:fleet"),
            reverse("timetable:vehicle_detail", args=[self.car07.pk]),
            reverse("timetable:instructors"),
            reverse("timetable:instructor_detail", args=[self.i01.pk]),
        ]
        for url in urls:
            self.assertRedirects(
                self.client.get(url), f"{reverse('login')}?next={url}"
            )
        for user in (self.learner_user, self.coach_user):
            self.client.force_login(user)
            for url in urls:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(
                self.client.post(
                    reverse("timetable:vehicle_create"), {"code": "CAR99", "kind": "car"}
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    reverse("timetable:instructor_create"),
                    {
                        "code": "I99",
                        "name": "Bad Coach",
                        "shift_start": "06:00",
                        "shift_end": "13:00",
                    },
                ).status_code,
                403,
            )

    def test_choose_create_update_vehicle_and_service_log(self):
        self.client.force_login(self.admin)

        # Choose vehicle dropdown redirects directly to detail page
        chosen = self.client.get(
            reverse("timetable:fleet"), {"vehicle": self.car07.pk}
        )
        self.assertRedirects(
            chosen, reverse("timetable:vehicle_detail", args=[self.car07.pk])
        )

        # Create a new car
        created_resp = self.client.post(
            reverse("timetable:vehicle_create"),
            {
                "code": "car13",
                "kind": "car",
                "make_model": "Tata Altroz XM",
                "transmission": "manual",
                "fuel_type": "petrol",
                "model_year": "2024",
                "odometer_km": "10000",
            },
        )
        car13 = Vehicle.objects.get(code="CAR13")
        self.assertRedirects(
            created_resp, reverse("timetable:vehicle_detail", args=[car13.pk])
        )
        # Duplicate code rejected
        dup = self.client.post(
            reverse("timetable:vehicle_create"), {"code": "CAR13", "kind": "car"}
        )
        self.assertEqual(dup.status_code, 400)

        # Update compliance, insurance, PUC, mileage, and cost
        update_resp = self.client.post(
            reverse("timetable:vehicle_detail", args=[car13.pk]),
            {
                "make_model": "Tata Altroz XM",
                "transmission": "manual",
                "fuel_type": "petrol",
                "model_year": "2024",
                "colour": "White",
                "active": "on",
                "dual_control_fitted": "on",
                "l_plate_displayed": "on",
                "branding_displayed": "on",
                "rc_verified": "on",
                "insurance_provider": "Demo Insurer",
                "insurance_valid_until": (self.day - timedelta(days=2)).isoformat(),
                "puc_valid_until": (self.day + timedelta(days=10)).isoformat(),
                "fitness_valid_until": (self.day + timedelta(days=120)).isoformat(),
                "road_tax_valid_until": (self.day + timedelta(days=365)).isoformat(),
                "odometer_km": "15200",
                "last_service_km": "10000",
                "service_interval_km": "5000",
                "avg_kmpl": "19.5",
                "daily_cost": "350.50",
                "notes": "Clutch inspection scheduled",
            },
        )
        self.assertRedirects(
            update_resp, reverse("timetable:vehicle_detail", args=[car13.pk])
        )
        profile = VehicleProfile.objects.get(vehicle=car13)
        self.assertEqual(profile.daily_cost_paise, 35050)
        self.assertEqual(profile.odometer_km, 15200)

        detail_page = self.client.get(
            reverse("timetable:vehicle_detail", args=[car13.pk])
        )
        self.assertContains(detail_page, "Insurance expired")
        self.assertContains(detail_page, "PUC expires in 10 days")
        self.assertContains(detail_page, "Periodic service overdue by 200 km")

        # Log periodic service advances odometer & last_service_km
        svc_resp = self.client.post(
            reverse("timetable:vehicle_service", args=[car13.pk]),
            {
                "service_date": self.day.isoformat(),
                "odometer_km": "15500",
                "kind": "periodic",
                "cost": "4200.25",
                "summary": "Oil change and brake pads",
            },
        )
        self.assertRedirects(
            svc_resp, reverse("timetable:vehicle_detail", args=[car13.pk])
        )
        profile.refresh_from_db()
        self.assertEqual(profile.odometer_km, 15500)
        self.assertEqual(profile.last_service_km, 15500)
        self.assertEqual(ServiceLog.objects.get(vehicle=car13).cost_paise, 420025)

    def test_inactive_vehicle_excluded_from_suggestions(self):
        VehicleProfile.objects.filter(vehicle=self.car01).update(active=False)
        tomorrow = self.day + timedelta(days=1)
        lesson = services.create_lesson(
            learner_id=self.learner.pk,
            instructor_id=self.i01.pk,
            vehicle_id=self.car07.pk,
            date=tomorrow,
            start_time=time(7, 0),
            now=aware(self.day, time(5, 0)),
        )
        suggestions = services.suggest_vehicles_for_lesson(lesson)
        codes = [item["vehicle"].code for item in suggestions]
        self.assertNotIn("CAR01", codes)

    def test_instructor_crud_cmvr_warnings_and_shift_guard(self):
        self.client.force_login(self.admin)

        # Jump via chooser
        jump = self.client.get(
            reverse("timetable:instructors"), {"instructor": self.i01.pk}
        )
        self.assertRedirects(
            jump, reverse("timetable:instructor_detail", args=[self.i01.pk])
        )

        # Create instructor outside school hours fails
        bad_shift = self.client.post(
            reverse("timetable:instructor_create"),
            {
                "code": "I11",
                "name": "Early Coach",
                "shift_start": "05:00",
                "shift_end": "12:00",
            },
        )
        self.assertEqual(bad_shift.status_code, 400)

        # Valid create
        ok_resp = self.client.post(
            reverse("timetable:instructor_create"),
            {
                "code": "I11",
                "name": "Demo Coach 11",
                "shift_start": "13:00",
                "shift_end": "20:00",
                "phone": "0000001011",
                "experience_years": "3",
                "teaches_car": "on",
                "teaches_scooter": "on",
            },
        )
        inst = Instructor.objects.get(code="I11")
        self.assertRedirects(
            ok_resp, reverse("timetable:instructor_detail", args=[inst.pk])
        )
        login_url = reverse("timetable:instructor_login", args=[inst.pk])
        password = "Coach-login-test-720!"
        self.client.post(login_url, {"new_password1": password, "new_password2": password})
        inst.refresh_from_db()
        self.assertFalse(inst.user.check_password(password))
        self.assertFalse(inst.user.is_active)
        self.assertFalse(inst.user.has_usable_password())
        self.assertEqual(inst.user.username, "coach_i11")
        self.assertTrue(inst.user.groups.filter(name="instructor").exists())
        detail = self.client.get(reverse("timetable:instructor_detail", args=[inst.pk]))
        self.assertContains(detail, "5+ years driving experience")

        # Cannot shrink I01 shift across an upcoming booked lesson
        tomorrow = self.day + timedelta(days=1)
        services.create_lesson(
            learner_id=self.learner.pk,
            instructor_id=self.i01.pk,
            vehicle_id=self.car07.pk,
            date=tomorrow,
            start_time=time(7, 0),
            now=aware(self.day, time(5, 0)),
        )
        shrink = self.client.post(
            reverse("timetable:instructor_detail", args=[self.i01.pk]),
            {
                "name": "Demo Coach 1",
                "shift_start": "09:00",
                "shift_end": "13:00",
                "experience_years": "6",
                "active": "on",
                "teaches_car": "on",
            },
        )
        self.assertEqual(shrink.status_code, 400)
        self.assertContains(shrink, "Cannot shrink shift", status_code=400)

    def test_rejects_sensitive_fields_and_uploads_on_fleet_panel(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.admin)
        for payload in (
            {"code": "CAR20", "kind": "car", "rc_number": "MH12AB1234"},
            {"code": "CAR21", "kind": "car", "policy_number": "POL99999"},
            {
                "code": "CAR22",
                "kind": "car",
                "file": SimpleUploadedFile("rc.pdf", b"fake"),
            },
        ):
            with self.subTest(keys=list(payload.keys())):
                self.assertEqual(
                    self.client.post(reverse("timetable:vehicle_create"), payload).status_code,
                    400,
                )
        self.assertEqual(
            self.client.post(
                reverse("timetable:instructor_detail", args=[self.i01.pk]),
                {
                    "name": "Demo Coach 1",
                    "shift_start": "06:00",
                    "shift_end": "13:00",
                    "experience_years": "6",
                    "dl_number": "MH1220201234567",
                },
            ).status_code,
            400,
        )

    def test_repeated_outages_warning_and_seed_profiles_repeatable(self):
        now = timezone.now()
        for idx in (1, 2):
            VehicleOutage.objects.create(
                vehicle=self.car07,
                starts_at=now - timedelta(days=idx * 2),
                ends_at=now - timedelta(days=idx * 2 - 1),
                reason=f"Fault {idx}",
            )
        comp = fleet.vehicle_compliance(
            self.car07, None, today=self.day, recent_outage_count=2
        )
        self.assertIn("repeated_breakdowns", [w["code"] for w in comp["warnings"]])

        timetable_seed.seed(self.day)
        v_count = VehicleProfile.objects.count()
        i_count = InstructorProfile.objects.count()
        s_count = ServiceLog.objects.count()
        timetable_seed.seed(self.day)
        self.assertEqual(VehicleProfile.objects.count(), v_count)
        self.assertEqual(InstructorProfile.objects.count(), i_count)
        self.assertEqual(ServiceLog.objects.count(), s_count)

    def test_weighted_equalisation_ranking_and_page(self):
        car_efficient = Vehicle.objects.create(code="CAR15", kind="car")
        car_heavy = Vehicle.objects.create(code="CAR16", kind="car")
        VehicleProfile.objects.create(
            vehicle=car_efficient, dual_control_fitted=True,
            make_model="CNG Hatchback",
            fuel_type="cng",
            active=True,
            odometer_km=10000,
            last_service_km=9500,
            service_interval_km=5000,
            avg_kmpl="26.5",
            daily_cost_paise=25000,
            insurance_valid_until=self.day + timedelta(days=180),
        )
        VehicleProfile.objects.create(
            vehicle=car_heavy, dual_control_fitted=True,
            make_model="Heavy Sedan",
            fuel_type="petrol",
            active=True,
            odometer_km=35000,
            last_service_km=29500,
            service_interval_km=5000,
            avg_kmpl="14.0",
            daily_cost_paise=45000,
            insurance_valid_until=self.day - timedelta(days=5),
        )
        # Mark CAR01 inactive and CAR07 active outage -> both excluded
        VehicleProfile.objects.filter(vehicle=self.car01).update(active=False)
        VehicleOutage.objects.create(
            vehicle=self.car07,
            starts_at=timezone.now() - timedelta(minutes=10),
            ends_at=None,
            reason="Flat tyre",
        )
        # Add 2 recent outages on car_heavy
        now = timezone.now()
        for days_ago in (3, 6):
            VehicleOutage.objects.create(
                vehicle=car_heavy,
                starts_at=now - timedelta(days=days_ago),
                ends_at=now - timedelta(days=days_ago - 1),
                reason="Minor fault",
            )

        overview = fleet.equalisation_overview(kind_filter="car", today=self.day, now=now)
        ranked_codes = [r["vehicle"].code for r in overview["ranked"]]
        self.assertEqual(ranked_codes[0], "CAR15")
        self.assertEqual(ranked_codes, ["CAR15"])
        self.assertEqual(overview["ranked"][0]["score"], 0.0)
        excluded_codes = {e["vehicle"].code for e in overview["excluded"]}
        self.assertEqual(excluded_codes, {"CAR01", "CAR07", "CAR16"})

        # Keep scoring independent from the eligibility filter.
        heavy_row = fleet.rank_vehicles_for_equalisation([
            dict(vehicle=v, profile=VehicleProfile.objects.get(vehicle=v), recent_outages=count)
            for v, count in [(car_efficient, 0), (car_heavy, 2)]
        ], today=self.day)[-1]
        self.assertEqual(heavy_row["breakdown"], {
            "cost": 20, "fuel": 15, "odometer": 15, "service": 25,
            "compliance": 20, "outages": 30, "load": 0,
        })

        # Admin can view equalisation board; learner/coach denied
        url = reverse("timetable:equalisation")
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        for user in (self.learner_user, self.coach_user):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "CAR15")
        self.assertContains(page, "Insurance expired")

        # Breakdown replacement suggestion uses the same weighted order
        tomorrow = self.day + timedelta(days=1)
        with self.assertRaisesMessage(services.ScheduleError, "Insurance expired"):
            services.create_lesson(learner_id=self.learner.pk, instructor_id=self.i01.pk,
                                   vehicle_id=car_heavy.pk, date=tomorrow, start_time=time(7))
        lesson = services.create_lesson(
            learner_id=self.learner.pk,
            instructor_id=self.i01.pk,
            vehicle_id=car_efficient.pk,
            date=tomorrow,
            start_time=time(7, 0),
            now=aware(self.day, time(5, 0)),
        )
        suggestions = services.suggest_vehicles_for_lesson(lesson)
        self.assertEqual(suggestions[0]["vehicle"].code, "CAR15")
        self.assertIn("Best equalisation score", suggestions[0]["reason"])


class TestChecklistTests(TestCase):
    def setUp(self):
        self.admin = role_user("tc_admin", "admin")
        self.coach_user = role_user("tc_coach", "instructor")
        self.other_coach_user = role_user("tc_coach2", "instructor")
        self.learner_user = role_user("tc_learner", "learner")
        self.i01 = Instructor.objects.create(
            code="T01",
            name="Coach One",
            shift_start=time(6, 0),
            shift_end=time(20, 0),
            user=self.coach_user,
        )
        self.i02 = Instructor.objects.create(
            code="T02",
            name="Coach Two",
            shift_start=time(6, 0),
            shift_end=time(20, 0),
            user=self.other_coach_user,
        )
        self.car = Vehicle.objects.create(code="TCAR1", kind=Vehicle.Kind.CAR)
        self.learner = Learner.objects.create(
            name="Test Learner",
            course_code="plus",
            stage=Learner.Stage.ENROLLED,
            phone="9999900099",
            user=self.learner_user,
        )
        self.profile = VehicleProfile.objects.create(
            vehicle=self.car,
            dual_control_fitted=True,
            insurance_valid_until=date(2099, 1, 1),
            odometer_km=12500,
        )
        InstructorProfile.objects.create(
            instructor=self.i01,
            teaches_car=True,
            instructor_licence_seen=True,
            instructor_licence_valid_until=date(2099, 1, 1),
        )
        InstructorProfile.objects.create(
            instructor=self.i02,
            teaches_car=True,
            instructor_licence_seen=True,
            instructor_licence_valid_until=date(2099, 1, 1),
        )
        today = timezone.localdate()
        self.day = today
        self.test_lesson = Lesson.objects.create(
            purpose=Lesson.Purpose.TEST,
            learner=self.learner,
            instructor=self.i01,
            vehicle=self.car,
            start=aware(today, time(10, 0)),
            end=aware(today, time(11, 0)),
            status=Lesson.Status.BOOKED,
        )
        self.practice_lesson = Lesson.objects.create(
            purpose=Lesson.Purpose.PRACTICE,
            learner=self.learner,
            instructor=self.i01,
            vehicle=self.car,
            start=aware(today + timedelta(days=1), time(9, 0)),
            end=aware(today + timedelta(days=1), time(10, 0)),
            status=Lesson.Status.BOOKED,
        )

    def test_timing_gates_and_demo_override(self):
        before = aware(self.day, time(9, 30))
        during = aware(self.day, time(10, 15))
        after = aware(self.day, time(11, 15))

        with self.assertRaisesMessage(services.ScheduleError, "when the test begins"):
            services.save_test_checklist(
                lesson_id=self.test_lesson.pk,
                user=self.coach_user,
                data={"chk_mirrors_seat": True, "notes": "Early check"},
                action="notes",
                now=before,
            )

        # During test: notes & checkboxes save, post-test stays locked
        checklist, outage, impacted = services.save_test_checklist(
            lesson_id=self.test_lesson.pk,
            user=self.coach_user,
            data={
                "chk_mirrors_seat": True,
                "chk_brakes_handbrake": True,
                "notes": "Steady steering and mirrors",
            },
            action="notes",
            now=during,
        )
        self.assertEqual(checklist.checked_count, 2)
        self.assertEqual(checklist.odometer_before_km, 12500)
        self.assertIsNone(checklist.post_test_submitted_at)
        self.assertIsNone(outage)
        self.assertEqual(impacted, [])

        with self.assertRaisesMessage(services.ScheduleError, "after the test ends"):
            services.save_test_checklist(
                lesson_id=self.test_lesson.pk,
                user=self.coach_user,
                data={"odometer_after_km": 12518},
                action="post_test",
                now=during,
            )

        # Demo mode unlocks both notes and post-test update even before start / on practice lesson
        demo_check, _outage, _impacted = services.save_test_checklist(
            lesson_id=self.practice_lesson.pk,
            user=self.coach_user,
            data={
                "chk_mirrors_seat": True,
                "chk_l_plate_docs": True,
                "notes": "Demo checklist run",
                "odometer_after_km": 12512,
            },
            action="post_test",
            demo=True,
            now=before,
        )
        self.assertTrue(demo_check.is_demo)
        self.assertEqual(demo_check.odometer_before_km, 12500)
        self.assertEqual(demo_check.odometer_after_km, 12512)
        self.assertEqual(demo_check.distance_km, 12)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.odometer_km, 12512)

        # After test: rollback rejected, valid odometer + issue + outage works
        with self.assertRaisesMessage(services.ScheduleError, "cannot be lower"):
            services.save_test_checklist(
                lesson_id=self.test_lesson.pk,
                user=self.coach_user,
                data={"odometer_after_km": 12499},
                action="post_test",
                now=after,
            )

        with self.assertRaisesMessage(services.ScheduleError, "issue details"):
            services.save_test_checklist(
                lesson_id=self.test_lesson.pk,
                user=self.coach_user,
                data={"odometer_after_km": 12525, "has_issue": True, "issue_note": ""},
                action="post_test",
                now=after,
            )

        checklist, outage, impacted = services.save_test_checklist(
            lesson_id=self.test_lesson.pk,
            user=self.coach_user,
            data={
                "chk_mirrors_seat": True,
                "chk_brakes_handbrake": True,
                "chk_parking_reverse": True,
                "notes": "Completed route smoothly",
                "odometer_after_km": 12525,
                "has_issue": True,
                "issue_note": "Left indicator bulb out",
                "mark_outage": True,
            },
            action="post_test",
            now=after,
        )
        self.assertEqual(checklist.checked_count, 3)
        self.assertTrue(checklist.has_issue)
        self.assertIsNotNone(outage)
        self.assertEqual(checklist.outage_id, outage.pk)
        self.assertEqual(len(impacted), 1)
        self.assertEqual(impacted[0].pk, self.practice_lesson.pk)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.odometer_km, 12525)

    def test_permissions_privacy_and_views(self):
        url = reverse("timetable:test_check", args=[self.test_lesson.pk])
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

        # Admin, learner, and other coach cannot access instructor checklist form
        for user in (self.admin, self.learner_user, self.other_coach_user):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {"action": "notes"}).status_code, 403)

        # Practice lesson without demo shows locked notice with demo button & rejects POST
        self.client.force_login(self.coach_user)
        practice_url = reverse("timetable:test_check", args=[self.practice_lesson.pk])
        locked_page = self.client.get(practice_url)
        self.assertEqual(locked_page.status_code, 200)
        self.assertContains(locked_page, "Show checklist now (Demo)")
        with self.assertRaisesMessage(services.ScheduleError, "only available for RTO test"):
            services.save_test_checklist(
                lesson_id=self.practice_lesson.pk,
                user=self.coach_user,
                data={"notes": "Nope"},
                action="notes",
            )

        # Demo mode renders unlocked form on schedule and checklist page
        day_page = self.client.get(
            f"{reverse('timetable:day')}?date={self.day.isoformat()}&show_previous=1&demo_check=1"
        )
        self.assertEqual(day_page.status_code, 200)
        self.assertContains(day_page, "Demo mode active")
        self.assertContains(day_page, "Open test checklist (Demo)")

        demo_page = self.client.get(f"{url}?demo=1")
        self.assertEqual(demo_page.status_code, 200)
        self.assertContains(demo_page, "1. During test")
        self.assertContains(demo_page, "2. After test")

        # ID-like numbers rejected in notes
        bad = self.client.post(
            f"{url}?demo=1",
            {"action": "notes", "demo": "1", "notes": "ID 1234 5678 9012"},
            follow=True,
        )
        self.assertContains(bad, "Remove ID-like numbers")

        # Valid post-test submission via demo view shows up on admin vehicle page
        resp = self.client.post(
            f"{url}?demo=1",
            {
                "action": "post_test",
                "demo": "1",
                "chk_tyres_fuel": "on",
                "chk_dual_controls": "on",
                "notes": "Demo test run fine",
                "odometer_after_km": "12530",
                "has_issue": "on",
                "issue_note": "Low washer fluid",
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "12,530 km")
        self.assertContains(resp, "Vehicle issue logged")
        self.assertFalse(VehicleOutage.objects.filter(vehicle=self.car).exists())

        self.client.force_login(self.admin)
        vpage = self.client.get(reverse("timetable:vehicle_detail", args=[self.car.pk]))
        self.assertEqual(vpage.status_code, 200)
        self.assertContains(vpage, "Low washer fluid")
        self.assertContains(vpage, "12500 → 12530 km")
        self.assertContains(vpage, "Demo")
