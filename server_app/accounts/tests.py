"""Account flows, OAuth boundaries, and preservation/isolation of study history."""
import re
import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialToken
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from quiz.models import Answer, Attempt, AttemptItem, Bank, Chapter, Learner, Question, QuestionHistory, Section
from quiz.tests.helpers import sign_in, verified_user

PASSWORD = "Steam-test-passphrase-726!"
PROVIDERS = {
    "google": {"APPS": [{"client_id": "test-google-id", "secret": "test-google-secret"}], "OAUTH_PKCE_ENABLED": True},
    "microsoft": {"APPS": [{"client_id": "test-microsoft-id", "secret": "test-microsoft-secret", "settings": {"tenant": "common"}}], "OAUTH_PKCE_ENABLED": True},
}


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ACCOUNT_RATE_LIMITS=False)
class AccountTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)

    def post_form(self, path, data=None, *, client=None, follow=False):
        client = client or self.client
        client.get(path)
        return client.post(path, data or {}, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value, follow=follow)

    def email_link(self, fragment):
        body = next(message.body for message in reversed(mail.outbox) if fragment in message.body)
        url = next(url for url in re.findall(r"https?://[^\s<>]+", body) if fragment in url)
        return urlsplit(url).path

    def signup(self, email="new@example.com"):
        return self.post_form("/accounts/signup/", {"email": email, "password1": PASSWORD, "password2": PASSWORD})

    def test_anonymous_cannot_open_bank_or_api(self):
        self.assertRedirects(self.client.get("/"), "/accounts/login/?next=/")
        self.assertEqual(Learner.objects.count(), 0)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 401)
        self.assertEqual(self.client.get("/api/progress/3/").status_code, 401)
        self.assertContains(self.client.get("/accounts/login/"), "Welcome back")

    def test_signup_verification_then_login_and_logout(self):
        response = self.signup()
        self.assertRedirects(response, "/accounts/confirm-email/")
        user = get_user_model().objects.get(email="new@example.com")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotEqual(user.password, PASSWORD)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(Learner.objects.count(), 0)
        self.assertFalse(EmailAddress.objects.get(user=user).verified)
        link = self.email_link("/accounts/confirm-email/")
        self.assertContains(self.client.get(link), "Verify email")
        self.assertFalse(EmailAddress.objects.get(user=user).verified)  # GET is not confirmation.
        verified = self.post_form(link, follow=True)
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(EmailAddress.objects.get(user=user).verified)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 200)
        learner_id = self.client.session["learner_id"]
        self.client.get("/accounts/logout/")
        self.assertIn("_auth_user_id", self.client.session)  # Logout requires POST.
        self.assertEqual(self.client.post("/accounts/logout/").status_code, 403)
        self.post_form("/accounts/logout/")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn("learner_id", self.client.session)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 401)
        self.post_form("/accounts/login/", {"login": "NEW@example.com", "password": PASSWORD})
        self.assertEqual(self.client.session["learner_id"], learner_id)

    def test_unverified_password_cannot_open_quiz(self):
        self.signup()
        self.post_form("/accounts/login/", {"login": "new@example.com", "password": PASSWORD})
        self.assertNotIn("_auth_user_id", self.client.session)
        user = get_user_model().objects.get(email="new@example.com")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 403)
        self.assertNotContains(self.client.get("/"), 'id="classCards"')
        self.assertEqual(Learner.objects.count(), 0)

    def test_weak_password_and_mismatch_do_not_create_accounts(self):
        for first, second in (("short", "short"), (PASSWORD, "something-else")):
            response = self.post_form("/accounts/signup/", {"email": "weak@example.com", "password1": first, "password2": second})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].errors)
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_duplicate_signup_cannot_replace_verified_account(self):
        user = verified_user("existing@example.com")
        response = self.signup("EXISTING@example.com")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertNotIn("_auth_user_id", self.client.session)
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))

    def test_forms_require_csrf_and_login_redirect_is_local(self):
        for path in ("/accounts/signup/", "/accounts/login/", "/accounts/password/reset/"):
            self.assertEqual(self.client.post(path, {}).status_code, 403)
        verified_user("safe@example.com")
        response = self.post_form("/accounts/login/", {"login": "safe@example.com", "password": PASSWORD, "next": "https://evil.example/"})
        self.assertRedirects(response, "/")
        self.assertIn("no-store", self.client.get("/accounts/email/")["Cache-Control"])

    def test_password_reset_and_old_link_cannot_be_reused(self):
        user = verified_user("reset@example.com")
        response = self.post_form("/accounts/password/reset/", {"email": user.email})
        self.assertRedirects(response, "/accounts/password/reset/done/")
        link = self.email_link("/accounts/password/reset/key/")
        form = self.client.get(link, follow=True)
        self.assertEqual(form.status_code, 200)
        new_password = "A-new-steam-passphrase-937!"
        action = form.context["action_url"]
        response = self.post_form(action, {"password1": new_password, "password2": new_password})
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.check_password(new_password))
        self.assertFalse(user.check_password(PASSWORD))
        self.assertContains(self.client.get(link, follow=True), "invalid")

    def test_password_reset_unknown_email_has_same_public_response(self):
        verified_user("exists@example.com")
        for email in ("exists@example.com", "unknown@example.com"):
            response = self.post_form("/accounts/password/reset/", {"email": email})
            self.assertRedirects(response, "/accounts/password/reset/done/")

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=False, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_email_only_mode_hides_and_blocks_providers_even_with_credentials(self):
        for path in ("/accounts/login/", "/accounts/signup/"):
            page = self.client.get(path)
            self.assertNotContains(page, "provider-list")
            self.assertNotContains(page, "auth-divider")
            self.assertNotContains(page, "Continue with")
        for provider in ("google", "microsoft", "apple"):
            self.assertEqual(self.client.get(f"/accounts/{provider}/login/").status_code, 404)
            self.assertEqual(self.client.post(f"/accounts/{provider}/login/callback/", {}).status_code, 404)
        sign_in(self.client)
        self.assertNotContains(self.client.get("/accounts/email/"), "Sign-in services")
        self.assertEqual(self.client.get("/accounts/social/connections/").status_code, 404)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 200)

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS={"google": {}, "microsoft": {}, "apple": {}})
    def test_unconfigured_providers_have_clear_disabled_state(self):
        page = self.client.get("/accounts/login/")
        self.assertContains(page, "Google sign-in is not available yet")
        self.assertContains(page, "Microsoft sign-in is not available yet")
        self.assertContains(page, "Apple sign-in is not available yet")
        self.assertEqual(self.client.get("/accounts/google/login/").status_code, 503)
        self.assertEqual(self.client.get("/accounts/apple/login/").status_code, 503)
        self.assertNotContains(page, "CLIENT_SECRET")

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_provider_start_requires_post_csrf_and_has_state_and_pkce(self):
        login_page = self.client.get("/accounts/login/")
        self.assertContains(login_page, 'action="/accounts/google/login/?process=login"')
        self.assertNotContains(login_page, "test-google-secret")
        for provider, host in (("google", "accounts.google.com"), ("microsoft", "login.microsoftonline.com")):
            url = f"/accounts/{provider}/login/"
            self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.client.post(url).status_code, 403)
            response = self.post_form(url)
            self.assertEqual(response.status_code, 302)
            parsed = urlsplit(response.url)
            params = parse_qs(parsed.query)
            self.assertEqual(parsed.hostname, host)
            self.assertTrue(params["state"][0])
            self.assertTrue(params["code_challenge"][0])
            self.assertEqual(params["code_challenge_method"], ["S256"])
            self.assertEqual(params["redirect_uri"], [f"http://testserver/accounts/{provider}/login/callback/"])

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_invalid_callback_state_does_not_authenticate(self):
        with patch("allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token") as exchange:
            response = self.client.get("/accounts/google/login/callback/?code=bad&state=forged", follow=True)
        self.assertContains(response, "Couldn’t complete sign-in", status_code=401)
        exchange.assert_not_called()
        self.assertNotIn("_auth_user_id", self.client.session)

    def google_callback(self, email, uid="google-person", process="login"):
        start = self.post_form(f"/accounts/google/login/?process={process}")
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        # Mock the provider HTTP responses, retaining allauth's callback/state flow.
        with patch("allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token", return_value={"access_token": "test-access-token"}), patch(
            "allauth.socialaccount.providers.google.views.GoogleOAuth2Adapter._fetch_user_info",
            return_value={"id": uid, "email": email, "verified_email": True, "given_name": "Learner"},
        ):
            return self.client.get("/accounts/google/login/callback/", {"code": "test-code", "state": state}, follow=True)

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_verified_google_account_signup_and_returning_login(self):
        response = self.google_callback("google@example.com")
        self.assertContains(response, 'id="classCards"')
        user = get_user_model().objects.get(email="google@example.com")
        self.assertTrue(EmailAddress.objects.get(user=user).verified)
        self.assertEqual(SocialAccount.objects.get(user=user).provider, "google")
        self.assertEqual(SocialToken.objects.count(), 0)
        learner_id = Learner.objects.get(user=user).pk
        self.post_form("/accounts/logout/")
        self.google_callback("google@example.com")
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Learner.objects.get(user=user).pk, learner_id)

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_provider_email_match_does_not_silently_link_local_account(self):
        user = verified_user("existing@example.com")
        self.google_callback(user.email)
        self.assertNotEqual(self.client.session.get("_auth_user_id"), str(user.pk))
        self.assertFalse(SocialAccount.objects.filter(user=user).exists())

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_signed_in_user_can_connect_google_and_keep_same_learner(self):
        user = sign_in(self.client, verified_user("connect@example.com"))
        learner_id = Learner.objects.get(user=user).pk
        self.google_callback(user.email, process="connect")
        self.assertEqual(SocialAccount.objects.get(user=user).provider, "google")
        self.post_form("/accounts/logout/")
        self.google_callback(user.email)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(Learner.objects.get(user=user).pk, learner_id)

    @override_settings(STEAMBANK_SOCIAL_LOGIN_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
    def test_microsoft_signup_requires_email_confirmation_then_opens_app(self):
        start = self.post_form("/accounts/microsoft/login/")
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        with patch("allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token", return_value={"access_token": "test-ms-token"}), patch(
            "allauth.socialaccount.adapter.DefaultSocialAccountAdapter.get_requests_session",
        ) as session:
            session.return_value.__enter__.return_value.get.return_value.json.return_value = {
                "id": "ms-person", "mail": "microsoft@example.com", "givenName": "Learner",
            }
            response = self.client.get("/accounts/microsoft/login/callback/", {"code": "test-code", "state": state}, follow=True)
        self.assertContains(response, "Check your email")
        user = get_user_model().objects.get(email="microsoft@example.com")
        self.assertFalse(EmailAddress.objects.get(user=user).verified)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 401)
        self.post_form(self.email_link("/accounts/confirm-email/"), follow=True)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(SocialAccount.objects.get(user=user).provider, "microsoft")
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 200)

    @override_settings(ACCOUNT_RATE_LIMITS={"login_failed": "2/m/ip"})
    def test_login_failures_are_rate_limited(self):
        for _ in range(3):
            response = self.post_form("/accounts/login/", {"login": "missing@example.com", "password": "bad"})
        self.assertContains(response, "Too many failed login attempts")
        self.assertNotIn("_auth_user_id", self.client.session)


class LearnerAccountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        bank = Bank.objects.create(pk="3", name="3rd Class", has_chapters=True, position=0)
        cls.section = Section.objects.create(pk="3A1", bank=bank, name="Test section", position=0)
        chapter = Chapter.objects.create(pk="ch", section=cls.section, name="Chapter", position=0)
        cls.question = Question.objects.create(source_id="q", version="1", fingerprint="fp", chapter=chapter,
            prompt="Test", choices=[{"letter": "A", "text": "Answer"}], correct_answer="A", position=0)

    def attempt(self, learner, *, correct=True, status="active"):
        attempt = Attempt.objects.create(learner=learner, section=self.section, mode="exam", status=status, start_key=uuid.uuid4())
        item = AttemptItem.objects.create(attempt=attempt, question=self.question, position=0, first_shown_at=timezone.now())
        Answer.objects.create(item=item, selected="A", correct=correct)
        return attempt

    def set_legacy_cookie(self, learner):
        session = self.client.session
        session["learner_id"] = str(learner.pk)
        session.save()

    def test_first_verified_login_adopts_existing_browser_history(self):
        legacy = Learner.objects.create()
        attempt = self.attempt(legacy)
        self.set_legacy_cookie(legacy)
        user = sign_in(self.client)
        legacy.refresh_from_db()
        self.assertEqual(legacy.user, user)
        self.assertEqual(self.client.get("/api/bootstrap/").json()["savedExam"]["id"], str(attempt.pk))
        self.assertEqual(self.client.get("/api/progress/3/").json()["sections"][0]["understood"], 1)

    def test_two_devices_share_saved_attempt_answers_and_progress(self):
        user = sign_in(self.client)
        learner = Learner.objects.get(user=user)
        attempt = self.attempt(learner)
        other = Client()
        sign_in(other, user)
        self.assertEqual(other.session["learner_id"], str(learner.pk))
        self.assertEqual(other.get("/api/bootstrap/").json()["savedExam"]["id"], str(attempt.pk))
        self.assertEqual(other.get("/api/progress/3/").json()["sections"][0]["understood"], 1)
        self.assertEqual(Learner.objects.filter(user=user).count(), 1)

    def test_legacy_merge_preserves_answers_and_rotation_without_duplicate_active_exam(self):
        user = verified_user()
        target = Learner.objects.create(user=user)
        current = self.attempt(target)
        legacy = Learner.objects.create()
        old = self.attempt(legacy, correct=False)
        # Exercise retry-key collisions as well as history aggregation.
        old.start_key = current.start_key
        old.save()
        now = timezone.now()
        QuestionHistory.objects.create(learner=target, fingerprint="fp", exam_uses=2, times_shown=1)
        QuestionHistory.objects.create(learner=legacy, fingerprint="fp", exam_uses=3, times_shown=2, last_shown_at=now)
        QuestionHistory.objects.create(learner=legacy, fingerprint="other", practice_views=4)
        self.set_legacy_cookie(legacy)
        sign_in(self.client, user)
        old.refresh_from_db()
        self.assertEqual((old.learner, old.status), (target, "quit"))
        self.assertEqual(Answer.objects.count(), 2)
        self.assertEqual(Attempt.objects.filter(learner=target, mode="exam", status="active").count(), 1)
        history = QuestionHistory.objects.get(learner=target, fingerprint="fp")
        self.assertEqual((history.exam_uses, history.times_shown, history.last_shown_at), (5, 3, now))
        self.assertEqual(QuestionHistory.objects.get(learner=target, fingerprint="other").practice_views, 4)
        self.assertFalse(Learner.objects.filter(pk=legacy.pk).exists())
        self.client.get("/")
        self.assertEqual(QuestionHistory.objects.get(pk=history.pk).exam_uses, 5)

    def test_owned_learner_cannot_be_claimed_and_session_key_cannot_override_owner(self):
        owner = verified_user()
        owned = Learner.objects.create(user=owner)
        attempt = self.attempt(owned)
        self.set_legacy_cookie(owned)
        stranger = sign_in(self.client)
        self.assertNotEqual(Learner.objects.get(user=stranger).pk, owned.pk)
        self.set_legacy_cookie(owned)
        self.assertEqual(self.client.get(f"/api/attempts/{attempt.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/api/progress/3/").json()["sections"][0]["understood"], 0)
        owned.refresh_from_db()
        self.assertEqual(owned.user, owner)

    def test_malformed_legacy_cookie_does_not_break_login(self):
        session = self.client.session
        session["learner_id"] = "broken-old-cookie"
        session.save()
        user = sign_in(self.client)
        self.assertEqual(self.client.session["learner_id"], str(Learner.objects.get(user=user).pk))
