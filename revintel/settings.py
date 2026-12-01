"""Local-only settings. No external services are configured."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Local dev key; override via env var. Not a secret: app is local-only.
SECRET_KEY = os.environ.get("REVINTEL_SECRET_KEY", "local-dev-only-not-secret")
DEBUG = os.environ.get("REVINTEL_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]

INSTALLED_APPS = [  # no auth/admin/sessions: local single-user analytics app, no migrations needed
    "django.contrib.staticfiles",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "revintel.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]
WSGI_APPLICATION = "revintel.wsgi.application"

# Working DB (gitignored). Override with REVINTEL_DB for real-data runs kept elsewhere.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("REVINTEL_DB", str(BASE_DIR / "outputs" / "revintel.sqlite3")),
    }
}

USE_TZ = False
TIME_ZONE = "Asia/Kolkata"
LANGUAGE_CODE = "en-in"
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Project paths
CONFIG_DIR = BASE_DIR / "config"
OUTPUT_DIR = Path(os.environ.get("REVINTEL_OUTPUT_DIR", str(BASE_DIR / "outputs")))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
