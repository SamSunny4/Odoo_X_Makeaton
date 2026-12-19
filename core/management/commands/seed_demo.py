import secrets
from datetime import time

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from core.models import Instructor, Learner, Vehicle
from .seed_portraits import seed_portraits
from core.roles import role_of
from office import seed as office_seed
from timetable import seed as timetable_seed


def account(username, role, passwords):
    user = User.objects.filter(username=username).first()
    if user is None:
        passwords[username] = secrets.token_urlsafe(18)
        user = User.objects.create_user(username, password=passwords[username])
        user.groups.add(Group.objects.get_or_create(name=role)[0])
    elif role_of(user) != role:
        raise CommandError(f"Unexpected account role for {username}. Seed cancelled.")
    return user


def seed_roster(coach, learner, passwords):
    for number in range(1, 11):
        start, end = (6, 13) if number <= 5 else (13, 20)
        instructor, _ = Instructor.objects.get_or_create(
            code=f"I{number:02}",
            defaults={
                "name": f"Demo Coach {number}",
                "shift_start": time(start),
                "shift_end": time(end),
                "user": coach if number == 1 else None,
            },
        )
        if number > 1 and not instructor.user_id:
            username = f"coach_demo_{number:02}"
            if User.objects.filter(username=username).exists():
                raise CommandError(f"Username {username} is already taken. Seed cancelled.")
            instructor.user = account(username, "instructor", passwords)
            instructor.save(update_fields=["user"])
        if number == 1 and instructor.user_id != coach.pk:
            raise CommandError("Unexpected demo instructor link. Seed cancelled.")

    for prefix, kind, count in (("CAR", "car", 12), ("SCOOT", "scooter", 6)):
        for number in range(1, count + 1):
            Vehicle.objects.get_or_create(code=f"{prefix}{number:02}", defaults={"kind": kind})

    names = ["Demo Learner", "Demo Peer", "Demo River", "Demo Lake"]
    for number, name in enumerate(names, 1):
        linked_user = learner if number == 1 else None
        record, _ = Learner.objects.get_or_create(
            name=name,
            phone=f"{number:010}",
            defaults={
                "user": linked_user,
                "source": Learner.Source.WALK_IN,
                "stage": Learner.Stage.ENROLLED,
                "course_code": "car",
                "has_ll": True,
                "preferred_time": "Morning",
                "pickup": f"Demo Gate {number}",
            },
        )
        if record.user != linked_user:
            raise CommandError("Unexpected demo learner link. Seed cancelled.")


class Command(BaseCommand):
    help = "Create missing fictional demo records without resetting existing accounts."

    @transaction.atomic
    def handle(self, *args, **options):
        passwords = {}
        account("office_demo", "admin", passwords)
        coach = account("coach_demo", "instructor", passwords)
        learner = account("learner_demo", "learner", passwords)
        seed_roster(coach, learner, passwords)

        today = timezone.localdate()
        office_seed.seed(today)
        timetable_seed.seed(today)
        seed_portraits()

        # Feature tests can seed a disposable DB without replacing local passwords.
        if passwords and connection.settings_dict["NAME"] == settings.DEMO_DATABASE:
            for username, password in passwords.items():
                path = settings.LOCAL_DIR / f"{username}.txt"
                path.write_text(password, encoding="ascii")
            self.stdout.write("New passwords saved in .local/<username>.txt.")
        self.stdout.write(self.style.SUCCESS("Demo ready. Existing passwords unchanged."))
