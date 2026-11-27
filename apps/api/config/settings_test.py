"""Test settings: same as production settings, minus external caches and slow hashing."""
from .settings import *  # noqa: F401,F403
from .settings import REST_FRAMEWORK

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

CELERY_TASK_ALWAYS_EAGER = True

# DRF reads throttle rates once at import, so test rates must be set here.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_THROTTLE_RATES": {"anon": "1000/minute", "user": "1000/minute", "login": "3/minute"},
}
