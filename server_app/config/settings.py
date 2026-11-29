"""Local development settings. Credentials belong in server_app/.env."""
import os
from pathlib import Path
from dotenv import load_dotenv
from accounts.providers import apple_app_from_environment

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
# Store a generated local secret outside source control; keep sessions across restarts.
SECRET_FILE = BASE_DIR / ".local-secret"
if not SECRET_FILE.exists():
    from django.core.management.utils import get_random_secret_key
    try:
        with SECRET_FILE.open("x") as handle:
            handle.write(get_random_secret_key())
        SECRET_FILE.chmod(0o600)
    except FileExistsError:
        pass
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or SECRET_FILE.read_text()
DEBUG = False
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "allauth", "allauth.account", "allauth.socialaccount",
    "allauth.socialaccount.providers.google", "allauth.socialaccount.providers.microsoft",
    "allauth.socialaccount.providers.apple",
    "accounts.apps.AccountsConfig", "quiz",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.AccountPagesMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"],
              "APP_DIRS": True, "OPTIONS": {"context_processors": [
                  "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
                  "django.contrib.messages.context_processors.messages",
                  "accounts.context_processors.authentication_options"]}}]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3",
    "NAME": os.environ.get("STEAMBANK_DB") or BASE_DIR / "db.sqlite3",
    # Serialize write transactions before reads, including simultaneous answer requests.
    "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"}}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-ca"
TIME_ZONE = "America/Edmonton"
USE_TZ = True
STEAMBANK_PROMO_CODES_FILE = Path(os.environ.get("STEAMBANK_PROMO_CODES_FILE") or BASE_DIR / "promo_codes.csv")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
STEAMBANK_PUBLIC_URL = os.environ.get("STEAMBANK_PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
SESSION_COOKIE_NAME = "steambank_session"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "quiz.views.csrf_failure"
DATA_UPLOAD_MAX_MEMORY_SIZE = 8192
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True

AUTHENTICATION_BACKENDS = ["allauth.account.auth_backends.AuthenticationBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_UNIQUE_EMAIL = True
# Email is fixed at signup; the account page only manages password/logout/deletion.
ACCOUNT_MAX_EMAIL_ADDRESSES = 1
ACCOUNT_ADAPTER = "accounts.adapter.AccountAdapter"
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[SteamBank] "
ACCOUNT_SESSION_REMEMBER = None
ACCOUNT_LOGOUT_ON_GET = False
ACCOUNT_PREVENT_ENUMERATION = True
ACCOUNT_RATE_LIMITS = {"plan_checkout": "30/m/user", "payment_status": "30/m/user"}
# Email-only for now. Keep provider integration available for a later stage.
STEAMBANK_SOCIAL_LOGIN_ENABLED = os.environ.get("STEAMBANK_SOCIAL_LOGIN_ENABLED", "false").lower() == "true"
# Retain allauth's rate limits and require an explicit, CSRF-protected provider POST.
SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False
SOCIALACCOUNT_PROVIDERS = {
    "google": {"SCOPE": ["profile", "email"], "AUTH_PARAMS": {"prompt": "select_account"}, "OAUTH_PKCE_ENABLED": True},
    "microsoft": {"OAUTH_PKCE_ENABLED": True},
    "apple": {"SCOPE": ["name", "email"]},
}
if STEAMBANK_SOCIAL_LOGIN_ENABLED:
    for provider in ("google", "microsoft"):
        client_id = os.environ.get(f"{provider.upper()}_CLIENT_ID", "").strip()
        client_secret = os.environ.get(f"{provider.upper()}_CLIENT_SECRET", "").strip()
        if client_id and client_secret:
            app = {"client_id": client_id, "secret": client_secret}
            if provider == "microsoft":
                app["settings"] = {"tenant": os.environ.get("MICROSOFT_TENANT", "common")}
            SOCIALACCOUNT_PROVIDERS[provider]["APPS"] = [app]
    apple_app = apple_app_from_environment(BASE_DIR)
    if apple_app:
        SOCIALACCOUNT_PROVIDERS["apple"]["APPS"] = [apple_app]

# Console mail is useful locally: verification/reset links appear in the terminal.
# Use SMTP and a real sender before accepting public registrations.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "SteamBank <noreply@localhost>")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").lower() == "true"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "false").lower() == "true"
EMAIL_TIMEOUT = 15
ACCOUNT_DEFAULT_HTTP_PROTOCOL = os.environ.get("ACCOUNT_DEFAULT_HTTP_PROTOCOL", "http")
SESSION_COOKIE_SECURE = os.environ.get("DJANGO_SECURE_COOKIES", "false").lower() == "true"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
# Opt in only when the HTTPS proxy strips incoming X-Forwarded-Proto and sets its own.
if os.environ.get("DJANGO_TRUST_PROXY_HTTPS", "false").lower() == "true":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
