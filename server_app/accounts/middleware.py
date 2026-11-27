from django.conf import settings
from django.shortcuts import render
from django.utils.cache import add_never_cache_headers
from .providers import SIGNIN_SERVICES


class AccountPagesMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        provider_path = request.path.startswith("/accounts/social/") or any(
            request.path.startswith(f"/accounts/{provider}/") for provider, _ in SIGNIN_SERVICES
        )
        if provider_path and not settings.STEAMBANK_SOCIAL_LOGIN_ENABLED:
            response = render(request, "account/provider_unavailable.html", status=404)
            add_never_cache_headers(response)
            return response
        for provider, _ in SIGNIN_SERVICES:
            if request.path.startswith(f"/accounts/{provider}/") and not settings.SOCIALACCOUNT_PROVIDERS.get(provider, {}).get("APPS"):
                response = render(request, "account/provider_unavailable.html", status=503)
                break
        else:
            response = self.get_response(request)
        if request.path.startswith("/accounts/"):
            add_never_cache_headers(response)
        return response
