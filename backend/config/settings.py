"""
Django settings for the perfume shop.

On your own computer the defaults are fine. When you put the site online, set
these environment variables:

    DJANGO_DEBUG=0
    DJANGO_SECRET_KEY=<a long random string>
    DJANGO_ALLOWED_HOSTS=example.com,www.example.com

The optional variables further down are only needed in special cases.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent   # the backend folder
ROOT_DIR = BASE_DIR.parent                          # the project folder
FRONTEND_DIR = ROOT_DIR / "frontend"                # the page, styles, scripts and hero photo


def env_flag(name, default):
    """Read a true/false environment variable. Missing means the default."""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name):
    """Read a comma-separated environment variable as a list."""
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


# --- Security -----------------------------------------------------------------

DEBUG = env_flag("DJANGO_DEBUG", True)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError("Set DJANGO_SECRET_KEY before running with DJANGO_DEBUG=0.")
    # Used only on your computer. Never used online, because DEBUG is off there.
    SECRET_KEY = "django-insecure-local-development-key-do-not-use-online"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
if not ALLOWED_HOSTS:
    if not DEBUG:
        raise RuntimeError("Set DJANGO_ALLOWED_HOSTS (for example: example.com) before running with DJANGO_DEBUG=0.")
    ALLOWED_HOSTS = ["*"]

# Extra origins allowed to send forms to this site, for example https://example.com.
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# The shop's name is used as the prefix of order numbers, for example SF-20261203-AB12.
ORDER_NUMBER_PREFIX = os.environ.get("DJANGO_ORDER_NUMBER_PREFIX", "SF")

# Carry the session in a header instead of a cookie. Set DJANGO_PREVIEW_TOKEN_MODE=1 only
# when the site is shown inside another site's frame (a preview) and the browser will not
# keep cookies. See store/middleware.py. It must never be on when the site is online.
PREVIEW_TOKEN_MODE = env_flag("DJANGO_PREVIEW_TOKEN_MODE", False)
if PREVIEW_TOKEN_MODE and not DEBUG:
    raise RuntimeError("DJANGO_PREVIEW_TOKEN_MODE is for local previews only. Turn it off online.")


# --- Applications -------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "store",
]

# In development, forms are accepted from the same host over https as well. This is
# what lets a preview shown through an https proxy work. It is never used online.
CSRF_MIDDLEWARE = "django.middleware.csrf.CsrfViewMiddleware"
if DEBUG:
    CSRF_MIDDLEWARE = "store.middleware.DevelopmentCsrfMiddleware"
if PREVIEW_TOKEN_MODE:
    CSRF_MIDDLEWARE = "store.middleware.PreviewCsrfMiddleware"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    CSRF_MIDDLEWARE,
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if PREVIEW_TOKEN_MODE:
    # Must run before the session middleware, which reads the key this one puts in place.
    session_middleware = "django.contrib.sessions.middleware.SessionMiddleware"
    MIDDLEWARE.insert(MIDDLEWARE.index(session_middleware), "store.middleware.PreviewSessionMiddleware")

# Mark the session and CSRF cookies as Partitioned. Set DJANGO_COOKIE_PARTITIONED=1 only
# when the site is shown inside another site's frame (a preview) and the browser may block
# third-party cookies. The cookies must also be Secure and SameSite=None (see below).
if env_flag("DJANGO_COOKIE_PARTITIONED", False):
    MIDDLEWARE.insert(1, "store.middleware.PartitionedCookiesMiddleware")

# Set this to 1 only when the site is shown inside another site's frame (a preview).
# Online, leave it off so other sites cannot frame the shop and trick people into clicking.
if env_flag("DJANGO_ALLOW_FRAMING", False):
    MIDDLEWARE.remove("django.middleware.clickjacking.XFrameOptionsMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [FRONTEND_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Database -----------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        # Take the write lock when a transaction starts. With SQLite's default, two orders
        # placed at the same moment (two tabs) both read the cart first and the second then
        # fails with "database is locked". With this the second waits, then finds the cart
        # already emptied and is told so.
        "OPTIONS": {"transaction_mode": "IMMEDIATE"},
    }
}

AUTH_USER_MODEL = "store.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# --- Internationalisation and time --------------------------------------------

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True


# --- Static files (styles, scripts, hero photo) and uploaded product photos ----

STATIC_URL = "/static/"
STATICFILES_DIRS = [FRONTEND_DIR]
STATIC_ROOT = BASE_DIR / "staticfiles"
STATIC_ROOT.mkdir(exist_ok=True)  # WhiteNoise warns when this folder is missing; collectstatic fills it

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"


# --- Cookies ------------------------------------------------------------------
# Defaults: secure when online. The overrides exist for a preview that runs inside
# another site's frame, where the browser treats the cookies as third-party.
# SameSite=None only works together with Secure, and Partitioned (above) needs both.

SESSION_COOKIE_SAMESITE = os.environ.get("DJANGO_SESSION_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SAMESITE = os.environ.get("DJANGO_CSRF_COOKIE_SAMESITE", "Lax")
SESSION_COOKIE_SECURE = env_flag("DJANGO_SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_flag("DJANGO_CSRF_COOKIE_SECURE", not DEBUG)

if env_flag("DJANGO_COOKIE_PARTITIONED", False) and not (
    SESSION_COOKIE_SECURE
    and CSRF_COOKIE_SECURE
    and SESSION_COOKIE_SAMESITE.lower() == "none"
    and CSRF_COOKIE_SAMESITE.lower() == "none"
):
    # Without all four, browsers ignore Partitioned. Say so instead of failing quietly.
    raise RuntimeError(
        "DJANGO_COOKIE_PARTITIONED needs DJANGO_SESSION_COOKIE_SECURE=1, DJANGO_CSRF_COOKIE_SECURE=1, "
        "DJANGO_SESSION_COOKIE_SAMESITE=None and DJANGO_CSRF_COOKIE_SAMESITE=None."
    )


# --- Extra protection when online ---------------------------------------------

if not DEBUG:
    # WhiteNoise serves the collected static files. Run collectstatic first.
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }
    SECURE_SSL_REDIRECT = env_flag("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # If the site sits behind a proxy that adds X-Forwarded-Proto, keep this on.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# A failed security check on the API answers with JSON, not an HTML page.
CSRF_FAILURE_VIEW = "store.views.csrf_failure"
