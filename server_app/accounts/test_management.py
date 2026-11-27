"""Fixed signup email and explicitly confirmed, account-scoped deletion."""
import uuid
from unittest.mock import patch

from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from quiz.models import Answer, Attempt, AttemptItem, Bank, Chapter, Learner, Question, QuestionHistory, Section
from quiz.tests.helpers import sign_in, verified_user

PASSWORD = "Steam-test-passphrase-726!"


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ACCOUNT_RATE_LIMITS=False)
class AccountManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        bank = Bank.objects.create(pk="3", name="3rd Class", has_chapters=True, position=0)
        cls.section = Section.objects.create(pk="3A1", bank=bank, name="Section", position=0)
        cls.chapter = Chapter.objects.create(pk="chapter", section=cls.section, name="Chapter", position=0)
        cls.question = Question.objects.create(source_id="q", version="1", fingerprint="fp", chapter=cls.chapter,
            prompt="Test question", choices=[{"letter": "A", "text": "Answer"}], correct_answer="A", position=0)

    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.user = sign_in(self.client, verified_user("owner@example.com"))
        self.learner = Learner.objects.get(user=self.user)

    def post(self, path="/accounts/delete/", data=None, *, client=None, follow=False):
        client = client or self.client
        client.get(path)
        return client.post(path, data or {}, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value, follow=follow)

    def add_history(self, learner, *, status="active", mode="exam"):
        attempt = Attempt.objects.create(learner=learner, section=self.section, mode=mode,
            chapter=self.chapter if mode == "chapter" else None, status=status, start_key=uuid.uuid4())
        item = AttemptItem.objects.create(attempt=attempt, question=self.question, position=0)
        Answer.objects.create(item=item, selected="A", correct=True)
        # Unanswered questions are also removed on account deletion.
        AttemptItem.objects.create(attempt=attempt, question=self.question, position=1)
        QuestionHistory.objects.get_or_create(learner=learner, fingerprint="fp", defaults={"exam_uses": 1})
        return attempt

    def test_account_page_has_three_actions_and_no_email_form(self):
        for path in ("/accounts/", "/accounts/email/"):
            page = self.client.get(path)
            for label in ("Change password", "Sign out", "Delete account", self.user.email):
                self.assertContains(page, label)
            for label in ("Change email", "New email address", "Make Primary", "Add Email", "Sign-in services"):
                self.assertNotContains(page, label)
            self.assertIn("no-store", page["Cache-Control"])
        self.assertContains(self.client.get("/accounts/password/change/"), 'href="/accounts/"')

    def test_old_email_editing_posts_are_disabled(self):
        for action in ("action_add", "action_primary", "action_remove", "action_send"):
            response = self.post("/accounts/email/", {action: "", "email": "replacement@example.com"})
            self.assertEqual(response.status_code, 405)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "owner@example.com")
        self.assertEqual(list(EmailAddress.objects.filter(user=self.user).values_list("email", flat=True)), [self.user.email])
        self.assertEqual(len(mail.outbox), 0)

    def test_old_pending_replacement_link_cannot_change_signup_email(self):
        pending = EmailAddress.objects.create(user=self.user, email="pending@example.com")
        link = reverse("account_confirm_email", args=[EmailConfirmationHMAC(pending).key])
        self.post(link, follow=True)
        pending.refresh_from_db()
        self.user.refresh_from_db()
        self.assertFalse(pending.verified)
        self.assertEqual(self.user.email, "owner@example.com")
        self.assertTrue(EmailAddress.objects.get(user=self.user, email=self.user.email).verified)

    def test_delete_requires_login_csrf_post_and_correct_password(self):
        self.add_history(self.learner)
        anonymous = Client()
        for method in (anonymous.get, anonymous.post):
            self.assertRedirects(method("/accounts/delete/"), "/accounts/login/?next=/accounts/delete/")
        self.assertContains(self.client.get("/accounts/delete/"), "This cannot be undone")
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertEqual(self.client.post("/accounts/delete/", {"password": PASSWORD}).status_code, 403)
        for password in ("", "wrong-password"):
            response = self.post(data={"password": password})
            self.assertTrue(response.context["form"].errors)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertEqual(Answer.objects.filter(item__attempt__learner=self.learner).count(), 1)
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 200)

    def test_delete_removes_only_own_account_and_progress_and_revokes_other_browser(self):
        owner_pk, learner_pk = self.user.pk, self.learner.pk
        for status in ("active", "quit", "complete"):
            self.add_history(self.learner, status=status)
        self.add_history(self.learner, mode="chapter")
        SocialAccount.objects.create(user=self.user, provider="google", uid="test-owner")
        other_user = verified_user("someone-else@example.com")
        other_learner = Learner.objects.create(user=other_user)
        other_attempt = self.add_history(other_learner)
        legacy = Learner.objects.create()
        legacy_attempt = self.add_history(legacy)
        second = Client()
        sign_in(second, self.user)
        # Submitted IDs cannot redirect the operation to another person's data.
        response = self.post(data={"password": PASSWORD, "user_id": other_user.pk, "learner_id": str(other_learner.pk)})
        self.assertRedirects(response, "/accounts/login/")
        self.assertFalse(get_user_model().objects.filter(pk=owner_pk).exists())
        self.assertFalse(EmailAddress.objects.filter(user_id=owner_pk).exists())
        self.assertFalse(SocialAccount.objects.filter(user_id=owner_pk).exists())
        self.assertFalse(Learner.objects.filter(pk=learner_pk).exists())
        self.assertFalse(Attempt.objects.filter(learner_id=learner_pk).exists())
        self.assertFalse(QuestionHistory.objects.filter(learner_id=learner_pk).exists())
        self.assertEqual(Answer.objects.count(), 2)
        self.assertEqual(AttemptItem.objects.count(), 4)
        self.assertEqual(set(Attempt.objects.values_list("pk", flat=True)), {other_attempt.pk, legacy_attempt.pk})
        self.assertTrue(get_user_model().objects.filter(pk=other_user.pk).exists())
        self.assertTrue(EmailAddress.objects.filter(user=other_user, verified=True).exists())
        self.assertEqual(Question.objects.count(), 1)
        self.assertEqual(Chapter.objects.count(), 1)
        for client in (self.client, second):
            self.assertEqual(client.get("/api/bootstrap/").status_code, 401)
            self.assertNotIn("learner_id", self.client.session)
        self.post("/accounts/login/", {"login": "owner@example.com", "password": PASSWORD})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_new_account_can_be_deleted_without_study_history(self):
        response = self.post(data={"password": PASSWORD})
        self.assertRedirects(response, "/accounts/login/")
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_failed_deletion_rolls_back_account_and_all_progress(self):
        attempt = self.add_history(self.learner)
        with patch.object(get_user_model(), "delete", side_effect=RuntimeError("deletion failed")):
            with self.assertRaisesMessage(RuntimeError, "deletion failed"):
                self.post(data={"password": PASSWORD})
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertTrue(Learner.objects.filter(pk=self.learner.pk).exists())
        self.assertTrue(Attempt.objects.filter(pk=attempt.pk).exists())
        self.assertEqual(AttemptItem.objects.filter(attempt=attempt).count(), 2)
        self.assertEqual(Answer.objects.filter(item__attempt=attempt).count(), 1)
        self.assertTrue(QuestionHistory.objects.filter(learner=self.learner).exists())
        self.assertEqual(self.client.get("/api/bootstrap/").status_code, 200)

    @override_settings(ACCOUNT_RATE_LIMITS={"reauthenticate": "2/m/user"})
    def test_delete_password_guesses_are_rate_limited(self):
        for _ in range(2):
            self.assertEqual(self.post(data={"password": "wrong"}).status_code, 200)
        self.assertEqual(self.post(data={"password": PASSWORD}).status_code, 429)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
