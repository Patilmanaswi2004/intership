"""CareerBridge - Django settings.

FLAT LAYOUT: every project file lives in ONE folder (no sub-folders).
To make that work, the block right below registers this folder as an importable
package called "careers" *before* Django loads the apps. After that, Django treats
the folder as an ordinary app (careers.models, careers.views, careers.admin ...).
"""
import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path

from django.contrib.messages import constants as message_constants
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent

# --------------------------------------------------------------------------
# Flat-layout shim: expose this folder as the package "careers".
# --------------------------------------------------------------------------
if "careers" not in sys.modules:
    _spec = importlib.machinery.ModuleSpec("careers", None, is_package=True)
    _spec.submodule_search_locations = [str(BASE_DIR)]
    sys.modules["careers"] = importlib.util.module_from_spec(_spec)


# --------------------------------------------------------------------------
# Tiny .env loader (no extra dependency). Real environment variables win.
# --------------------------------------------------------------------------
def _load_dotenv(path):
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")


def env(name, default=""):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


DEBUG = env_bool("DEBUG", False)
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

# --------------------------------------------------------------------------
# Core security settings
# --------------------------------------------------------------------------
SECRET_KEY = env("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured(
            "SECRET_KEY is not set. Copy .env.example to .env and set SECRET_KEY "
            "(generate one with: python -c \"import secrets; print(secrets.token_urlsafe(50))\")."
        )

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

# Convenience for Render.com (it exposes the public hostname automatically).
_render_host = env("RENDER_EXTERNAL_HOSTNAME")
if _render_host:
    ALLOWED_HOSTS.append(_render_host)
    CSRF_TRUSTED_ORIGINS.append("https://" + _render_host)

FORCE_HTTPS = env_bool("FORCE_HTTPS", False)
BEHIND_PROXY = env_bool("BEHIND_PROXY", FORCE_HTTPS)
TRUST_FORWARDED_FOR = env_bool("TRUST_FORWARDED_FOR", BEHIND_PROXY)

if BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if FORCE_HTTPS and not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(env("HSTS_SECONDS", "2592000"))  # 30 days

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Admin URL (change it in production to something non-obvious).
ADMIN_URL = env("ADMIN_URL", "django-admin/").strip("/") + "/"

# --------------------------------------------------------------------------
# Applications and middleware
# --------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "careers",
]

try:
    import whitenoise  # noqa: F401

    HAVE_WHITENOISE = True
except ImportError:  # pragma: no cover - only when requirements are not installed
    HAVE_WHITENOISE = False

MIDDLEWARE = ["django.middleware.security.SecurityMiddleware"]
if HAVE_WHITENOISE:
    MIDDLEWARE.append("whitenoise.middleware.WhiteNoiseMiddleware")
MIDDLEWARE += [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "careers.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "careers.urls"
WSGI_APPLICATION = "wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR],  # flat layout: templates sit next to the .py files
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "careers.context_processors.site",
            ],
        },
    },
]

# --------------------------------------------------------------------------
# Database: SQLite by default, MySQL or PostgreSQL through environment variables
# --------------------------------------------------------------------------
# Supabase project (the publishable key is PUBLIC by design and is not used for database access).
SUPABASE_URL = env("SUPABASE_URL").rstrip("/")
SUPABASE_PUBLISHABLE_KEY = env("SUPABASE_PUBLISHABLE_KEY")
_supabase_ref = SUPABASE_URL.split("//")[-1].split(".")[0] if SUPABASE_URL else ""

DB_ENGINE = "sqlite" if TESTING else env("DB_ENGINE", "sqlite").lower()  # tests never touch a remote DB
_pg_host = env("DB_HOST") or ("db.%s.supabase.co" % _supabase_ref if _supabase_ref else "127.0.0.1")

if DB_ENGINE == "mysql":
    import pymysql

    pymysql.version_info = (1, 4, 6, "final", 0)  # satisfy Django's mysqlclient version check
    pymysql.install_as_MySQLdb()
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": env("DB_NAME", "careerbridge"),
            "USER": env("DB_USER", "root"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "127.0.0.1"),
            "PORT": env("DB_PORT", "3306"),
            "CONN_MAX_AGE": 60,
            "OPTIONS": {"charset": "utf8mb4"},
        }
    }
elif DB_ENGINE in ("postgres", "postgresql"):
    if not env("DB_PASSWORD"):
        raise ImproperlyConfigured(
            "DB_ENGINE=postgres but DB_PASSWORD is empty. Put your Supabase database password "
            "(Project Settings > Database) in the .env file, or set DB_ENGINE=sqlite."
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("DB_NAME", "careerbridge"),
            "USER": env("DB_USER", "postgres"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": _pg_host,
            "PORT": env("DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
            # Supabase (and most hosted Postgres) requires SSL.
            "OPTIONS": {
                "sslmode": env("DB_SSLMODE", "require" if "supabase" in _pg_host else "prefer")
            },
            # Set DB_POOLER=1 when connecting through a transaction pooler (Supabase port 6543).
            "DISABLE_SERVER_SIDE_CURSORS": env_bool("DB_POOLER", False),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": env("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = ["careers.auth_backends.EmailOrUsernameBackend"]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "home"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Login brute-force throttle (per IP + username). Uses Django's cache.
LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCK_SECONDS = 15 * 60

# --------------------------------------------------------------------------
# Internationalisation
# --------------------------------------------------------------------------
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Static files and private uploads
# --------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedStaticFilesStorage"
            if HAVE_WHITENOISE
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        )
    },
}

# Resumes are PRIVATE: they are never served from a public URL. They are streamed
# by a permission-checked view. Keep MEDIA_ROOT outside any public web root.
MEDIA_ROOT = Path(env("MEDIA_ROOT") or (BASE_DIR / "private_uploads"))
FILE_UPLOAD_PERMISSIONS = 0o640
RESUME_MAX_BYTES = 2 * 1024 * 1024  # 2 MB

FORMS_URLFIELD_ASSUME_HTTPS = True
MESSAGE_TAGS = {message_constants.ERROR: "danger"}

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}

# --------------------------------------------------------------------------
# Test-only tweaks: skip migrations (tables are created in one pass) + fast hasher
# --------------------------------------------------------------------------
if TESTING:
    MIGRATION_MODULES = {
        "auth": None,
        "contenttypes": None,
        "admin": None,
        "sessions": None,
        "careers": None,
    }
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
