from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from academy.models import EnrolmentFile
from core.models import Learner


# Match both fictional name and number, never database IDs or another learner's name alone.
SAMPLES = {
    1: ("Demo Learner", 1), 2: ("Demo Peer", 3), 3: ("Demo River", 2),
    4: ("Demo Lake", 6), 99: ("Demo Trial", 8),
    1101: ("Aarav Kulkarni", 21), 1102: ("Ananya Gokhale", 4),
    1103: ("Siddharth Rao", 10), 1104: ("Tanvi Deshpande", 7),
    1105: ("Kunal Shinde", 11), 1106: ("Ishita Nair", 9),
    1107: ("Omkar Sawant", 13), 1108: ("Riya Mahajan", 12), 1109: ("Nikhil Chavan", 15),
    1201: ("Pranav Kulkarni", 18), 1202: ("Aditi Joshi", 14),
    1203: ("Varun Deshmukh", 20), 1204: ("Shruti Patil", 17),
    1205: ("Devendra More", 16), 1206: ("Manasi Gokhale", 19),
    1207: ("Harshvardhan Kale", 5), 1208: ("Pooja Sane", 22),
    1209: ("Sameer Kulkarni", 23), 1210: ("Rutuja Bhave", 24),
}


@transaction.atomic
def seed_portraits():
    folder = Path(__file__).resolve().parents[2] / "demo_portraits"
    samples = {f"{number:010}": pair for number, pair in SAMPLES.items()}
    learners = Learner.objects.select_for_update().filter(
        phone__in=samples, course_exit="",
    ).exclude(licence_record__test_result="pass")
    count = 0
    for learner in learners:
        name, index = samples[learner.phone]
        if learner.name != name:
            continue
        _, created = EnrolmentFile.objects.get_or_create(
            learner=learner, kind=EnrolmentFile.Kind.PHOTO,
            defaults={"mime": "image/jpeg", "content": (folder / f"{index:02}.jpg").read_bytes()},
        )
        count += created
    return count


class Command(BaseCommand):
    help = "Fill missing photos on the fictional demo roster without changing bookings."

    def handle(self, *args, **options):
        self.stdout.write(f"Added {seed_portraits()} demo portraits.")
