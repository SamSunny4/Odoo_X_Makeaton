"""FirstGear local demo. Use a separate database and keys in each checkout."""
import os
import secrets
import sys
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_DIR = BASE_DIR / ".local"
LOCAL_DIR.mkdir(exist_ok=True)
key_file = LOCAL_DIR / "secret-key"
if not key_file.exists():
    with key_file.open("x", encoding="ascii") as key:
        key.write(secrets.token_urlsafe(64))
SECRET_KEY = key_file.read_text(encoding="ascii").strip()

DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]

def _load_dotenv(path):
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")

if "test" not in sys.argv:
    _load_dotenv(BASE_DIR / ".env")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite").strip() or "gemini-2.5-flash-lite"
SCHOOL_PHONE = os.environ.get("FIRSTGEAR_SCHOOL_PHONE", "+910000000000").strip() or "+910000000000"
AI_CALLING_ENABLED = bool(GEMINI_API_KEY)

OTP_MODE = os.environ.get("FIRSTGEAR_OTP_MODE", "offline")
FIREBASE_WEB = {
    "apiKey": os.environ.get("FIREBASE_API_KEY"),
    "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN"),
    "projectId": os.environ.get("FIREBASE_PROJECT_ID"),
    "appId": os.environ.get("FIREBASE_APP_ID"),
}
FIREBASE_SERVER_KEY = os.environ.get("FIREBASE_SERVER_KEY", FIREBASE_WEB["apiKey"])
if OTP_MODE == "firebase":
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    if os.environ.get("FIRSTGEAR_HOST"):
        ALLOWED_HOSTS.append(os.environ["FIRSTGEAR_HOST"])
# Browsers share cookies across ports on localhost.
checkout = uuid5(NAMESPACE_URL, BASE_DIR.as_uri()).hex[:12]
SESSION_COOKIE_NAME = f"fg_session_{checkout}"
CSRF_COOKIE_NAME = f"fg_csrf_{checkout}"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "office",
    "timetable",
    "academy",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.roles.role_context",
            ],
        },
    },
]
WSGI_APPLICATION = "config.wsgi.application"

DEMO_DATABASE = BASE_DIR / "db.sqlite3"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DEMO_DATABASE,
        "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 5},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"

# No external requests during the test suite. Forecast tests inject hourly data.
WEATHER_ENABLED = "test" not in sys.argv and os.environ.get("FIRSTGEAR_WEATHER", "on") != "off"
WEATHER_VISIBILITY_M = int(os.environ.get("FIRSTGEAR_VISIBILITY_M", "1000"))
WEATHER_GUST_KMH = int(os.environ.get("FIRSTGEAR_GUST_KMH", "60"))
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [
    BASE_DIR / "static",
    BASE_DIR / "chatbox" / "static",
]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"
FILE_UPLOAD_HANDLERS = ["core.uploads.RejectUploads"]
