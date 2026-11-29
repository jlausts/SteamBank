from collections import Counter
from datetime import datetime, timezone as datetime_timezone
import json
from pathlib import Path
import tempfile
import uuid
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase

from quiz.models import Attempt, AttemptItem, Bank, Chapter, FreeTrial, Learner, PromoUsage, Question, Section, SectionAccess
from quiz.plans import PlanError, redeem_code, trial_for
from .helpers import sign_in


class PlanFixtures(TestCase):
    @classmethod
    def setUpTestData(cls):
        bank = Bank.objects.create(pk="3", name="3rd Class", position=0)
        cls.section = Section.objects.create(pk="3A1", bank=bank, name="Section A1", position=0)
        cls.other_section = Section.objects.create(pk="3A2", bank=bank, name="Section A2", position=1)
        fourth = Bank.objects.create(pk="4", name="4th Class", has_chapters=False, position=1)
        cls.flat_section = Section.objects.create(pk="4A", bank=fourth, name="Section A", position=0)
        for section in (cls.section, cls.other_section, cls.flat_section):
            for chapter_position in range(1 if section == cls.flat_section else 2):
                chapter = Chapter.objects.create(pk=f"{section.pk}-{chapter_position}", section=section,
                    name=f"Chapter {chapter_position + 1}", position=chapter_position)
                Question.objects.bulk_create([
                    Question(source_id=f"{chapter.pk}-{n}", version="1", fingerprint=f"{chapter.pk}-{n}", chapter=chapter,
                        prompt=f"Private wording {n}", choices=[{"letter": "A", "text": "Yes"}, {"letter": "B", "text": "No"}],
                        correct_answer="A", position=n) for n in range(70)
                ])

    def setUp(self):
        cache.clear()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.csv = Path(self.directory.name) / "codes.csv"
        self.write_codes("free,2026-11-30,-1")
        self.settings_override = self.settings(STEAMBANK_PROMO_CODES_FILE=self.csv)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        clock = patch("quiz.plans.timezone.now", return_value=datetime(2026, 11, 28, 18, tzinfo=datetime_timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        self.client = Client(enforce_csrf_checks=True)
        self.user = sign_in(self.client)
        self.learner = Learner.objects.get(user=self.user)

    def write_codes(self, rows):
        self.csv.write_text("code,expiry,max_uses\n" + rows + "\n", encoding="utf-8")

    def post_form(self, path, data=None, client=None):
        client = client or self.client
        return client.post(path, data or {}, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def post_api(self, path, data, client=None):
        client = client or self.client
        return client.post(path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def start(self, **overrides):
        return self.post_api("/api/attempts/", {"startKey": str(uuid.uuid4()), "sectionId": "3A1", "mode": "exam", **overrides})


class PlanTests(PlanFixtures):
    def test_new_accounts_have_automatic_samples_but_cannot_bypass_full_access(self):
        data = self.client.get("/api/bootstrap/").json()
        self.assertEqual(data["plan"]["ownedCount"], 0)
        self.assertEqual(data["plan"]["trialSectionCount"], 3)
        for bank in data["catalog"]["classes"]:
            for section in bank["sections"]:
                self.assertEqual(section["access"], "trial")
                self.assertTrue(all(chapter["availableCount"] == 3 for chapter in section["chapters"]))
        self.assertFalse(Attempt.objects.exists())
        self.assertFalse(SectionAccess.objects.exists())
        self.assertFalse(FreeTrial.objects.exists())
        self.assertNotIn("Private wording", json.dumps(data))
        exam = self.start(isTrial=False, paid=True).json()["attempt"]
        self.assertTrue(exam["isTrial"])
        self.assertEqual(exam["total"], 6)
        chapter = self.start(mode="chapter", chapterId="3A1-0", isTrial=False).json()["attempt"]
        self.assertTrue(chapter["isTrial"])
        self.assertEqual(chapter["total"], 3)
        self.assertEqual(self.post_api(f'/api/attempts/{chapter["id"]}/question/', {"position": 3}).status_code, 404)
        self.assertFalse(SectionAccess.objects.exists())

    def test_section_checkout_shows_name_counts_price_promo_and_owned_state(self):
        self.assertEqual(self.client.get("/plans/").status_code, 404)
        self.assertNotContains(self.client.get("/"), "Upgrade plan")
        self.assertNotContains(self.client.get("/accounts/"), "Upgrade plan")
        self.section.name = "3A1: Applied Mechanics & Thermodynamics"
        self.section.save(update_fields=["name"])
        page = self.client.get("/plans/3A1/checkout/")
        self.assertContains(page, '<h1 id="checkout-heading">3A1, Applied Mechanics &amp; Thermodynamics</h1>', html=True)
        self.assertContains(page, "140 questions")
        self.assertContains(page, "2 chapters")
        self.assertContains(page, "Buy · $30.00 CAD", count=1)
        self.assertContains(page, 'name="code"')
        self.assertContains(page, 'href="/?section=3A1"')
        self.assertIn("no-store", page["Cache-Control"])
        self.assertContains(self.client.get("/plans/4A/checkout/"), "0 chapters")
        self.assertEqual(self.client.get("/plans/unknown/checkout/").status_code, 404)
        response = self.post_form("/plans/3A1/checkout/", {"code": " FrEe "})
        self.assertRedirects(response, "/plans/3A1/checkout/")
        self.assertContains(self.client.get(response.url), "Full question bank unlocked")
        self.assertEqual(self.client.get("/api/bootstrap/").json()["plan"]["ownedCount"], 1)
        self.assertEqual(self.start().json()["attempt"]["total"], 100)
        self.assertFalse(self.client.get("/api/bootstrap/").json()["savedExam"]["isTrial"])

    def test_promo_forms_require_verified_login_csrf_and_explicit_post(self):
        self.assertEqual(Client().get("/plans/3A1/checkout/").status_code, 302)
        self.assertEqual(Client().post("/plans/3A1/checkout/", {"code": "free"}).status_code, 302)
        self.assertEqual(self.client.post("/plans/3A1/checkout/", {"code": "free"}).status_code, 403)
        self.client.get("/plans/3A1/checkout/?code=free")
        self.assertFalse(SectionAccess.objects.exists())
        self.assertFalse(FreeTrial.objects.exists())
        self.user.emailaddress_set.update(verified=False)
        self.assertContains(self.post_form("/plans/3A1/checkout/", {"code": "free"}), "Verify")
        self.assertFalse(SectionAccess.objects.exists())

    def test_each_section_has_its_own_trial_with_three_fixed_questions_per_chapter(self):
        response = self.start(mode="chapter", chapterId="3A1-0")
        self.assertEqual(response.status_code, 200)
        trial = FreeTrial.objects.get(learner=self.learner)
        ids = set(trial.questions.values_list("pk", flat=True))
        self.assertEqual(Counter(trial.questions.values_list("chapter_id", flat=True)), {"3A1-0": 3, "3A1-1": 3})
        self.start(mode="chapter", chapterId="3A1-0")
        other_chapter = self.start(sectionId="3A2", mode="chapter", chapterId="3A2-0").json()["attempt"]
        self.assertEqual(FreeTrial.objects.count(), 2)
        self.assertEqual(set(trial.questions.values_list("pk", flat=True)), ids)
        other_trial = FreeTrial.objects.get(learner=self.learner, section=self.other_section)
        self.assertEqual(Counter(other_trial.questions.values_list("chapter_id", flat=True)), {"3A2-0": 3, "3A2-1": 3})
        self.assertEqual(other_chapter["total"], 3)
        self.assertTrue(other_chapter["isTrial"])
        self.assertTrue(set(AttemptItem.objects.filter(attempt_id=other_chapter["id"]).values_list("question_id", flat=True)).isdisjoint(ids))
        data = self.client.get("/api/bootstrap/").json()
        sections = {section["id"]: section for bank in data["catalog"]["classes"] for section in bank["sections"]}
        self.assertEqual(data["plan"]["trialSectionCount"], 3)
        for section_id in ("3A1", "3A2"):
            self.assertEqual(sections[section_id]["access"], "trial")
            self.assertEqual(sections[section_id]["trialCount"], 6)
            self.assertEqual([chapter["availableCount"] for chapter in sections[section_id]["chapters"]], [3, 3])
        self.assertEqual(sections["4A"]["access"], "trial")
        self.assertEqual(sections["4A"]["trialCount"], 3)
        self.assertFalse(SectionAccess.objects.exists())
        for _ in range(3):
            chapter = self.start(mode="chapter", chapterId="3A1-0").json()["attempt"]
            self.assertEqual(chapter["total"], 3)
            self.assertTrue(chapter["isTrial"])
            self.assertLessEqual(set(AttemptItem.objects.filter(attempt_id=chapter["id"]).values_list("question_id", flat=True)), ids)
        exam = self.start().json()["attempt"]
        self.assertEqual(exam["total"], 6)
        self.assertEqual(set(AttemptItem.objects.filter(attempt_id=exam["id"]).values_list("question_id", flat=True)), ids)
        for position in range(6):
            self.assertEqual(self.post_api(f'/api/attempts/{exam["id"]}/question/', {"position": position}).status_code, 200)
            response = self.post_api(f'/api/attempts/{exam["id"]}/answers/{position}/', {"answer": "A"})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["attempt"]["status"], "complete")
        self.assertEqual(self.client.get(f'/api/attempts/{exam["id"]}/results/').json()["attempt"]["correct"], 6)
        self.assertEqual(self.post_api(f'/api/attempts/{exam["id"]}/question/', {"position": 6}).status_code, 404)

        flat_exam = self.start(sectionId="4A").json()["attempt"]
        self.assertEqual(flat_exam["total"], 3)
        self.assertTrue(flat_exam["isTrial"])
        self.assertEqual(FreeTrial.objects.count(), 3)
        self.assertFalse(SectionAccess.objects.exists())

    def test_trials_are_private_to_each_account_and_section(self):
        trial_for(self.learner, self.section)
        trial_for(self.learner, self.other_section)
        other_client = Client(enforce_csrf_checks=True)
        sign_in(other_client)
        data = other_client.get("/api/bootstrap/").json()
        self.assertEqual(data["plan"]["trialSectionCount"], 3)
        self.assertTrue(all(section["access"] == "trial" and section["trialCount"] > 0
                            for bank in data["catalog"]["classes"] for section in bank["sections"]))
        response = self.post_api("/api/attempts/", {
            "startKey": str(uuid.uuid4()), "sectionId": "3A1", "mode": "exam",
        }, client=other_client)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["attempt"]["isTrial"])
        self.assertEqual(FreeTrial.objects.count(), 3)
        self.assertEqual(self.client.get(f'/api/attempts/{response.json()["attempt"]["id"]}/').status_code, 404)
        trial = FreeTrial.objects.get(learner=self.learner, section=self.section)
        wrong_section_question = FreeTrial.objects.get(learner=self.learner, section=self.other_section).questions.first()
        attempt = Attempt.objects.create(learner=self.learner, section=trial.section, mode="chapter",
            chapter=trial.questions.first().chapter, is_trial=True, start_key=uuid.uuid4())
        AttemptItem.objects.create(attempt=attempt, question=wrong_section_question, position=0)
        self.assertEqual(self.post_api(f"/api/attempts/{attempt.pk}/question/", {"position": 0}).status_code, 403)
        self.assertEqual(self.post_api(f"/api/attempts/{attempt.pk}/answers/0/", {"answer": "A"}).status_code, 403)

    def test_trial_survives_login_and_reimport_without_new_questions(self):
        trial = trial_for(self.learner, self.section)
        ids = set(trial.questions.values_list("pk", flat=True))
        Question.objects.filter(pk__in=ids).update(active=False)
        self.client.logout()
        sign_in(self.client, self.user)
        attempt = self.start().json()["attempt"]
        self.assertEqual(set(AttemptItem.objects.filter(attempt_id=attempt["id"]).values_list("question_id", flat=True)), ids)
        self.assertTrue(attempt["isTrial"])

    def test_trial_short_chapter_and_bank_without_chapters(self):
        chapter = self.flat_section.chapters.get()
        Question.objects.filter(chapter=chapter, position__gte=2).update(active=False)
        data = self.client.get("/api/bootstrap/").json()
        section = next(section for bank in data["catalog"]["classes"] for section in bank["sections"] if section["id"] == "4A")
        self.assertEqual(section["trialCount"], 2)
        response = self.start(sectionId="4A")
        self.assertEqual(response.json()["attempt"]["total"], 2)
        self.assertEqual(FreeTrial.objects.get(learner=self.learner, section=self.flat_section).questions.count(), 2)

    def test_old_full_attempt_and_tampered_trial_item_do_not_bypass_access(self):
        trial = trial_for(self.learner, self.section)
        other_question = Question.objects.filter(chapter__section=self.section).exclude(pk__in=trial.questions.values("pk")).first()
        for is_trial in (False, True):
            attempt = Attempt.objects.create(learner=self.learner, section=self.section, mode="chapter", chapter=other_question.chapter,
                is_trial=is_trial, start_key=uuid.uuid4())
            AttemptItem.objects.create(attempt=attempt, question=other_question, position=0)
            self.assertEqual(self.post_api(f"/api/attempts/{attempt.pk}/question/", {"position": 0}).status_code, 403)
            self.assertEqual(self.post_api(f"/api/attempts/{attempt.pk}/answers/0/", {"answer": "A"}).status_code, 403)

    def test_unlimited_code_counts_once_per_new_section_and_retries_are_safe(self):
        self.assertTrue(redeem_code(self.learner, self.section, "FREE"))
        self.assertFalse(redeem_code(self.learner, self.section, "free"))
        self.assertTrue(redeem_code(self.learner, self.other_section, "free"))
        self.assertEqual(PromoUsage.objects.get(pk="free").uses, 2)
        self.assertEqual(SectionAccess.objects.count(), 2)
        self.write_codes("free,2020-01-01,0")
        self.assertFalse(redeem_code(self.learner, self.section, "free"))
        self.assertEqual(PromoUsage.objects.get(pk="free").uses, 2)

    def test_limits_are_global_persist_across_file_edits_and_account_deletion(self):
        self.write_codes("once,2026-11-30,1")
        redeem_code(self.learner, self.section, "once")
        other = Learner.objects.get(user=sign_in(Client()))
        with self.assertRaisesMessage(PlanError, "no uses remaining"):
            redeem_code(other, self.section, "once")
        self.learner.delete()
        with self.assertRaisesMessage(PlanError, "no uses remaining"):
            redeem_code(other, self.section, "once")
        self.write_codes("once,2026-11-30,2")
        self.assertTrue(redeem_code(other, self.section, "once"))
        self.assertEqual(PromoUsage.objects.get(pk="once").uses, 2)

    def test_expiry_includes_the_whole_day_in_edmonton(self):
        with patch("quiz.plans.timezone.now", return_value=datetime(2026, 12, 1, 6, 59, 59, tzinfo=datetime_timezone.utc)):
            self.assertTrue(redeem_code(self.learner, self.section, "free"))
        with patch("quiz.plans.timezone.now", return_value=datetime(2026, 12, 1, 7, 0, 0, tzinfo=datetime_timezone.utc)):
            with self.assertRaisesMessage(PlanError, "expired"):
                redeem_code(self.learner, self.other_section, "free")
        self.assertEqual(PromoUsage.objects.get().uses, 1)

    def test_invalid_disabled_expired_and_malformed_codes_never_grant_access(self):
        for rows, code, message in [
            ("free,2026-11-30,-1", "nope", "not valid"),
            ("free,2026-11-30,0", "free", "no uses remaining"),
            ("free,2026-11-27,-1", "free", "expired"),
            ("free,not-a-date,-1", "free", "temporarily unavailable"),
            ("free,2026-11-30,-2", "free", "temporarily unavailable"),
            ("free,2026-11-30,-1\nFREE,2026-11-30,2", "free", "temporarily unavailable"),
        ]:
            with self.subTest(rows=rows):
                self.write_codes(rows)
                response = self.post_form("/plans/3A1/checkout/", {"code": code})
                self.assertContains(response, message)
                self.assertFalse(SectionAccess.objects.exists())
        self.csv.unlink()
        self.assertContains(self.post_form("/plans/3A1/checkout/", {"code": "free"}), "temporarily unavailable")
        self.assertFalse(SectionAccess.objects.exists())

    def test_promo_file_is_not_served_or_disclosed(self):
        for path in ("/promo_codes.csv", "/static/promo_codes.csv", "/static/../promo_codes.csv"):
            self.assertIn(self.client.get(path).status_code, (400, 404))
        self.assertNotContains(self.client.get("/plans/3A1/checkout/"), 'value="free"')

    def test_upgrade_preserves_trial_history_and_unlocks_only_selected_section(self):
        trial = trial_for(self.learner, self.section)
        preview = self.start().json()["attempt"]
        redeem_code(self.learner, self.section, "free")
        full = self.start(replaceId=preview["id"]).json()["attempt"]
        self.assertEqual(full["total"], 100)
        self.assertFalse(full["isTrial"])
        self.assertEqual(Attempt.objects.get(pk=preview["id"]).items.count(), 6)
        self.assertEqual(trial.questions.count(), 6)
        other = self.start(sectionId="3A2", mode="chapter", chapterId="3A2-0").json()["attempt"]
        self.assertEqual(other["total"], 3)
        self.assertTrue(other["isTrial"])
        data = self.client.get("/api/bootstrap/").json()
        self.assertEqual(data["plan"]["ownedCount"], 1)
        self.assertEqual(data["plan"]["trialSectionCount"], 2)
