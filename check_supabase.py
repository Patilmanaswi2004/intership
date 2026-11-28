"""Check the Supabase connection:  python check_supabase.py

1. Is the project URL reachable with the publishable key? (REST API ping)
2. If DB_ENGINE=postgres: can Django open the database connection? (needs DB_PASSWORD)
Nothing secret is printed.
"""
import os
import urllib.error
import urllib.request

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.db import connection  # noqa: E402

url, key = settings.SUPABASE_URL, settings.SUPABASE_PUBLISHABLE_KEY
if not url or not key:
    print("SUPABASE_URL / SUPABASE_PUBLISHABLE_KEY are not set in .env")
else:
    request = urllib.request.Request(url + "/rest/v1/", headers={"apikey": key})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print("API reachable: HTTP %s" % response.status)
    except urllib.error.HTTPError as exc:
        # 401/403/404 still prove the project answered; they just mean the API is locked down (good).
        print("API reachable: HTTP %s (the Data API is restricted - that is fine for this site)" % exc.code)
    except Exception as exc:  # noqa: BLE001
        print("API NOT reachable: %s" % exc)

engine = settings.DATABASES["default"]["ENGINE"]
if "postgresql" not in engine:
    print("Database engine is not PostgreSQL (DB_ENGINE=%s) - skipping the database test." % os.environ.get("DB_ENGINE", "sqlite"))
else:
    cfg = settings.DATABASES["default"]
    print("Trying database %s@%s:%s ..." % (cfg["USER"], cfg["HOST"], cfg["PORT"]))
    try:
        connection.ensure_connection()
        print("Database connection OK.")
    except Exception as exc:  # noqa: BLE001
        print("Database connection FAILED: %s" % str(exc).strip().splitlines()[0])
        print("Check DB_PASSWORD, DB_HOST (IPv6-only db host? use the pooler host from the dashboard) and DB_PORT.")
