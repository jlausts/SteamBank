from django.conf import settings
from .providers import SIGNIN_SERVICES


def authentication_options(request):
    return {
        "social_login_enabled": settings.STEAMBANK_SOCIAL_LOGIN_ENABLED,
        "signin_services": [
            {"id": provider, "name": name,
             "enabled": bool(settings.SOCIALACCOUNT_PROVIDERS.get(provider, {}).get("APPS"))}
            for provider, name in SIGNIN_SERVICES
        ] if settings.STEAMBANK_SOCIAL_LOGIN_ENABLED else [],
        "console_email": settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend",
    }
