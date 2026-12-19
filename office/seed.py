from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from core.models import Learner

from .models import Callback, Charge, LicenceRecord, Payment
from .services import (
    add_calendar_months,
    enrol_learner,
    record_payment,
    schedule_callback,
)


def seed(today):
    """Idempotent office seed data using fictional records and stable request keys."""
    admin = User.objects.filter(username="office_demo").first()

    # Ensure every seeded enrolled learner has exactly one initial server-priced charge.
    enrolled_learners = Learner.objects.filter(
        stage=Learner.Stage.ENROLLED,
        name__in=["Demo Learner", "Demo Peer", "Demo River", "Demo Lake"],
    ).order_by("pk")
    for learner in enrolled_learners:
        if not Charge.objects.filter(learner=learner, kind=Charge.Kind.INITIAL).exists():
            enrol_learner(
                learner.pk,
                request_key=f"seed:initial:{learner.phone}",
                charged_on=today,
                actor=admin,
            )

    demo_learner = Learner.objects.filter(name="Demo Learner", phone="0000000001").first()
    if demo_learner is not None:
        if not Payment.objects.filter(request_key="seed:payment:demo-learner-half").exists():
            record_payment(
                demo_learner.pk,
                amount_paise=375000,
                mode=Payment.Mode.UPI,
                paid_on=today,
                request_key="seed:payment:demo-learner-half",
                actor=admin,
            )

        # Issue date whose 6-month expiry falls within the 0-14 day warning window.
        expiring_issue_date = add_calendar_months(today + timedelta(days=7), -6)
        LicenceRecord.objects.get_or_create(
            learner=demo_learner,
            defaults={
                "id_seen": True,
                "address_proof_seen": True,
                "photo_seen": True,
                "checked_by": admin,
                "checked_at": timezone.now(),
                "ll_issue_date": expiring_issue_date,
                "test_date": None,
                "test_result": LicenceRecord.TestResult.PENDING,
            },
        )

    # Separate unconverted sample trial enquiry with no charge, credits, or LL dates.
    trial, _ = Learner.objects.get_or_create(
        name="Demo Trial",
        phone="0000000099",
        defaults={
            "source": Learner.Source.WEB,
            "stage": Learner.Stage.TRIAL,
            "course_code": "car",
            "has_ll": False,
            "preferred_time": "Evening",
            "pickup": "Demo Market Road",
            "instructor_preference": "No preference",
        },
    )

    if not Callback.objects.filter(request_key="seed:callback:trial-enquiry").exists():
        schedule_callback(
            trial.pk,
            reason=Callback.Reason.ENQUIRY,
            due_date=today,
            request_key="seed:callback:trial-enquiry",
            note="Confirm evening trial preference",
            actor=admin,
        )

    demo_peer = Learner.objects.filter(name="Demo Peer", phone="0000000002").first()
    if demo_peer is not None and not Callback.objects.filter(
        request_key="seed:callback:peer-renewal"
    ).exists():
        cb, _ = schedule_callback(
            demo_peer.pk,
            reason=Callback.Reason.RENEWAL,
            due_date=today - timedelta(days=2),
            request_key="seed:callback:peer-renewal",
            note="Manual renewal follow-up check",
            actor=admin,
        )
        cb.outcome = Callback.Outcome.RETRY
        cb.save(update_fields=["outcome"])
