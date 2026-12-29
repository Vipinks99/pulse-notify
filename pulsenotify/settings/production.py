"""Production overrides. Every value below is required, with no fallbacks."""

from .base import *  # noqa: F401,F403
from .base import os

DEBUG = False

# Must include the host used in PRICE_FEED_URL, e.g. "api.example.com,localhost"
ALLOWED_HOSTS = os.environ["ALLOWED_HOSTS"].split(",")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "HOST": os.environ["POSTGRES_HOST"],
        "PORT": os.environ["POSTGRES_PORT"],
    }
}

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
