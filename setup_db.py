"""Create / update the database tables. Run this instead of plain `manage.py migrate`.

Why two passes? Because of the flat folder layout the CareerBridge tables are created with
Django's "syncdb" mode, and they reference Django's own user table. Pass 1 creates Django's
tables (users, sessions, admin ...), pass 2 creates the CareerBridge tables. Safe to re-run.
"""
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402

call_command("migrate", interactive=False)
call_command("migrate", run_syncdb=True, interactive=False)
call_command("check")
print("Database is ready.")
