import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from timetable.recovery import sweep


def run_worker():
    while True:
        close_old_connections()
        try:
            sweep()
        except Exception:
            logging.getLogger(__name__).exception("Schedule recovery failed. Retrying in one minute.")
        finally:
            close_old_connections()
        time.sleep(60)


class Command(BaseCommand):
    help = "Retry unresolved lessons, recheck eligibility and expire unconfirmed offers."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        if options["watch"]:
            run_worker()
        else:
            self.stdout.write(f"{sweep()} replacement offers created.")
