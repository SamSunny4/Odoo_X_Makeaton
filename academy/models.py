from django.db import models


class Quiz(models.Model):
    learner = models.ForeignKey("core.Learner", on_delete=models.CASCADE)
    percent = models.PositiveSmallIntegerField()
    taken = models.DateTimeField(auto_now_add=True)


class FamilyAccess(models.Model):
    learner = models.OneToOneField("core.Learner", on_delete=models.CASCADE)
    token = models.UUIDField(unique=True)
    expires = models.DateTimeField()


class EnrolmentFile(models.Model):
    class Kind(models.TextChoices):
        ID = "id", "Identity proof"
        ADDRESS = "address", "Address proof"
        PHOTO = "photo", "Photograph"
        SIGNATURE = "signature", "Enrolment signature"

    learner = models.ForeignKey("core.Learner", on_delete=models.CASCADE)
    kind = models.CharField(max_length=15, choices=Kind.choices)
    content = models.BinaryField()
    mime = models.CharField(max_length=32)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "kind"], name="one_file_per_kind")]


class Attendance(models.Model):
    learner = models.ForeignKey("core.Learner", on_delete=models.CASCADE)
    subject = models.CharField(max_length=12, choices=[
        ("theory", "Theory"), ("signs", "Road signs"), ("simulator", "Simulator")
    ])
    day = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "subject", "day"], name="daily_attendance")]


class Review(models.Model):
    learner = models.OneToOneField("core.Learner", on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=300)
    interested = models.BooleanField(default=False)


class Fuel(models.Model):
    vehicle = models.ForeignKey("core.Vehicle", on_delete=models.PROTECT)
    day = models.DateField()
    litres = models.DecimalField(max_digits=7, decimal_places=2)
    odometer = models.PositiveIntegerField()
    paise = models.PositiveIntegerField()
    request_key = models.CharField(max_length=64, unique=True, null=True, blank=True)


class Fine(models.Model):
    vehicle = models.ForeignKey("core.Vehicle", on_delete=models.PROTECT)
    occurred = models.DateTimeField()
    paise = models.PositiveIntegerField()
    request_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    lesson = models.ForeignKey("timetable.Lesson", null=True, on_delete=models.PROTECT)
    driver = models.CharField(max_length=12, choices=[
        ("unknown", "Unconfirmed"), ("learner", "Learner"), ("instructor", "Instructor")
    ], default="unknown")
    confirmed_by = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL)


class SkillMilestone(models.Model):
    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not started"
        PRACTISING = "practising", "Practising"
        CONFIDENT = "confident", "Confident"
        TEST_READY = "test_ready", "Test-ready"

    learner = models.ForeignKey("core.Learner", on_delete=models.CASCADE, related_name="milestones")
    # The primary card includes legacy milestones from before multi-course enrolment.
    secondary_enrolment = models.ForeignKey(
        "core.CourseEnrolment", null=True, blank=True, on_delete=models.CASCADE,
        related_name="milestones",
    )
    code = models.CharField(max_length=40)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NOT_STARTED)
    updated_by = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["learner", "code"], condition=models.Q(secondary_enrolment__isnull=True),
                name="one_primary_milestone_per_skill",
            ),
            models.UniqueConstraint(
                fields=["secondary_enrolment", "code"], name="one_secondary_milestone_per_skill",
            ),
        ]
