from django.apps import AppConfig


class TimetableConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "timetable"

    def ready(self):
        import os
        import sys
        from threading import Thread

        if sys.argv[1:2] == ["runserver"] and (
                os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv):
            from .management.commands.recover_schedule import run_worker
            Thread(target=run_worker, daemon=True, name="schedule-recovery").start()
