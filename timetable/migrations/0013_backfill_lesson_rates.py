from django.db import migrations


def backfill_lesson_rates(apps, schema_editor):
    Lesson = apps.get_model("timetable", "Lesson")
    InstructorProfile = apps.get_model("timetable", "InstructorProfile")
    rates = dict(InstructorProfile.objects.values_list("instructor_id", "hourly_paise"))
    for lesson in Lesson.objects.filter(status="completed", instructor_rate_paise__isnull=True):
        lesson.instructor_rate_paise = rates.get(lesson.instructor_id, 0) or 0
        lesson.save(update_fields=["instructor_rate_paise"])


class Migration(migrations.Migration):
    dependencies = [
        ("timetable", "0012_instructorprofile_onboarding_attempt_at_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_lesson_rates, migrations.RunPython.noop),
    ]
