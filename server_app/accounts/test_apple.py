"""Apple's POST callback, signed identities, and private-key configuration."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase, TestCase

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from quiz.models import Learner
from quiz.tests.helpers import sign_in, verified_user
from .providers import apple_app_from_environment


def pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


class AppleConfigurationTests(SimpleTestCase):
    def test_partial_configuration_keeps_apple_disabled(self):
        self.assertIsNone(apple_app_from_environment(Path("/unused"), {}))
        self.assertIsNone(apple_app_from_environment(Path("/unused"), {"APPLE_CLIENT_ID": "web.id"}))

    def test_relative_key_path_maps_to_allauth_settings(self):
        with TemporaryDirectory() as directory:
            certificate = pem(ec.generate_private_key(ec.SECP256R1()))
            Path(directory, "apple.p8").write_text(certificate)
            app = apple_app_from_environment(Path(directory), {
                "APPLE_CLIENT_ID": "web.id", "APPLE_TEAM_ID": "TEAM", "APPLE_KEY_ID": "KEY",
                "APPLE_PRIVATE_KEY_PATH": "apple.p8",
            })
        self.assertEqual(app, {"client_id": "web.id", "key": "TEAM", "secret": "KEY",
                               "settings": {"certificate_key": certificate}})

    def test_missing_invalid_or_wrong_curve_keys_fail_without_disclosing_contents(self):
        with TemporaryDirectory() as directory:
            path = Path(directory, "apple.p8")
            config = {"APPLE_CLIENT_ID": "web.id", "APPLE_TEAM_ID": "TEAM", "APPLE_KEY_ID": "KEY",
                      "APPLE_PRIVATE_KEY_PATH": str(path)}
            with self.assertRaisesMessage(ImproperlyConfigured, "readable Apple .p8"):
                apple_app_from_environment(Path(directory), config)
            for content in ("secret-invalid-key-content", pem(ec.generate_private_key(ec.SECP384R1()))):
                path.write_text(content)
                with self.assertRaisesMessage(ImproperlyConfigured, "unencrypted P-256") as error:
                    apple_app_from_environment(Path(directory), config)
                self.assertNotIn(content, str(error.exception))


class AppleSignInTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.signing_key = ec.generate_private_key(ec.SECP256R1())
        cls.identity_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.apple_settings = {"apple": {"APPS": [{
            "client_id": "test.apple.web", "key": "TESTTEAM", "secret": "TESTKEY",
            "settings": {"certificate_key": pem(cls.signing_key)},
        }]}}

    def setUp(self):
        cache.clear()
        override = self.settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=self.apple_settings, ACCOUNT_RATE_LIMITS=False,
            ACCOUNT_DEFAULT_HTTP_PROTOCOL="https", SESSION_COOKIE_SECURE=True,
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
        override.enable()
        self.addCleanup(override.disable)
        self.client = Client(enforce_csrf_checks=True)
        self.email = "hidden-person@privaterelay.appleid.com"

    def form_post(self, path, data=None):
        self.client.get(path, secure=True)
        return self.client.post(path, data or {}, secure=True, HTTP_ORIGIN="https://testserver",
                                HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value)

    def start(self, process="login"):
        response = self.form_post(f"/accounts/apple/login/?process={process}")
        self.assertEqual(response.status_code, 302)
        parsed = urlsplit(response.url)
        self.assertEqual(parsed.hostname, "appleid.apple.com")
        return parse_qs(parsed.query)

    def callback(self, *, claims=None, process="login", state=None, corrupt_signature=False):
        params = self.start(process)
        identity = {"iss": "https://appleid.apple.com", "aud": "test.apple.web", "sub": "stable-apple-person",
                    "email": self.email, "email_verified": "true", "iat": int(time.time()),
                    "exp": int(time.time()) + 300, **(claims or {})}
        token = jwt.encode(identity, self.identity_key, algorithm="RS256", headers={"kid": "apple-test-key"})
        if corrupt_signature:
            pieces = token.split(".")
            pieces[2] = ("A" if pieces[2][0] != "A" else "B") + pieces[2][1:]
            token = ".".join(pieces)
        # Cross-site form_post has no normal session cookie under SameSite=Lax.
        cross_site = Client(enforce_csrf_checks=True)
        bridge = cross_site.post("/accounts/apple/login/callback/", {
            "code": "test-code", "state": state or params["state"][0], "id_token": token,
            "user": json.dumps({"name": {"firstName": "Apple", "lastName": "Learner"},
                                "email": "unsigned-spoof@example.com"}),
        }, secure=True, HTTP_ORIGIN="https://appleid.apple.com")
        self.assertEqual(bridge.status_code, 302)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, bridge.cookies)
        self.client.cookies.update(bridge.cookies)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.identity_key.public_key(), as_dict=True)
        jwk.update(kid="apple-test-key", alg="RS256")

        def token_exchange(client, code, pkce_code_verifier=None):
            self.assertEqual(code, "test-code")
            assertion = client.generate_client_secret()
            decoded = jwt.decode(assertion, self.signing_key.public_key(), algorithms=["ES256"],
                                 audience="https://appleid.apple.com", issuer="TESTTEAM")
            self.assertEqual(decoded["sub"], "test.apple.web")
            self.assertEqual(jwt.get_unverified_header(assertion)["kid"], "TESTKEY")
            return {"access_token": "test-access-token", "id_token": token}

        with patch("allauth.socialaccount.providers.apple.client.AppleOAuth2Client.get_access_token",
                   autospec=True, side_effect=token_exchange) as exchange, patch(
            "allauth.socialaccount.adapter.DefaultSocialAccountAdapter.get_requests_session",
        ) as session:
            session.return_value.__enter__.return_value.get.return_value.json.return_value = {"keys": [jwk]}
            response = self.client.get(bridge.url, secure=True, follow=True)
        return response, exchange

    def test_apple_button_and_authorization_request(self):
        page = self.client.get("/accounts/login/", secure=True)
        self.assertContains(page, 'action="/accounts/apple/login/?process=login"')
        self.assertNotContains(page, "PRIVATE KEY")
        self.assertNotContains(page, "TESTKEY")
        self.assertEqual(self.client.post("/accounts/apple/login/", secure=True).status_code, 403)
        params = self.start()
        self.assertEqual(params["response_mode"], ["form_post"])
        self.assertEqual(params["client_id"], ["test.apple.web"])
        self.assertEqual(params["redirect_uri"], ["https://testserver/accounts/apple/login/callback/"])
        self.assertEqual(set(params["scope"][0].split()), {"name", "email"})
        self.assertTrue(params["state"][0])

    def test_relay_email_signup_adopts_history_and_returning_login_reuses_account(self):
        legacy = Learner.objects.create()
        session = self.client.session
        session["learner_id"] = str(legacy.pk)
        session.save()
        response, exchange = self.callback()
        self.assertContains(response, 'id="classCards"')
        exchange.assert_called_once()
        user = get_user_model().objects.get(email=self.email)
        self.assertTrue(EmailAddress.objects.get(user=user).verified)
        self.assertEqual(Learner.objects.get(user=user).pk, legacy.pk)
        self.assertEqual(SocialAccount.objects.get(user=user).uid, "stable-apple-person")
        self.assertFalse(get_user_model().objects.filter(email="unsigned-spoof@example.com").exists())
        self.form_post("/accounts/logout/")
        self.callback()
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(self.client.session["learner_id"], str(legacy.pk))

    def test_apple_can_be_explicitly_connected_to_existing_account(self):
        user = sign_in(self.client, verified_user("local@example.com"))
        learner_id = Learner.objects.get(user=user).pk
        self.callback(process="connect")
        self.assertEqual(SocialAccount.objects.get(user=user).provider, "apple")
        self.form_post("/accounts/logout/")
        self.callback()
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(Learner.objects.get(user=user).pk, learner_id)

    def test_matching_email_does_not_claim_an_existing_account(self):
        user = verified_user(self.email)
        self.callback()
        self.assertNotEqual(self.client.session.get("_auth_user_id"), str(user.pk))
        self.assertFalse(SocialAccount.objects.filter(user=user).exists())

    def test_forged_state_is_rejected_before_token_exchange(self):
        response, exchange = self.callback(state="forged-state")
        self.assertContains(response, "Couldn’t complete sign-in", status_code=401)
        exchange.assert_not_called()
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_wrong_audience_issuer_expiry_or_signature_cannot_sign_in(self):
        for claims, corrupt in (({"aud": "another-app"}, False), ({"iss": "https://other.invalid"}, False),
                                ({"exp": int(time.time()) - 60}, False), ({}, True)):
            with self.subTest(claims=claims, corrupt_signature=corrupt):
                response, _ = self.callback(claims=claims, corrupt_signature=corrupt)
                self.assertContains(response, "Couldn’t complete sign-in", status_code=401)
                self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(get_user_model().objects.count(), 0)
