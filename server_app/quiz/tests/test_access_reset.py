import uuid

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class AccessResetMigrationTests(TransactionTestCase):
    def test_reset_removes_existing_grants_once_and_keeps_trial_and_answer_history(self):
        previous = [("quiz", "0005_purchase_creation_attempted")]
        current = [("quiz", "0006_reset_section_access")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(previous)
        apps = executor.loader.project_state(previous).apps

        User = apps.get_model("auth", "User")
        Learner = apps.get_model("quiz", "Learner")
        Bank = apps.get_model("quiz", "Bank")
        Section = apps.get_model("quiz", "Section")
        Chapter = apps.get_model("quiz", "Chapter")
        Question = apps.get_model("quiz", "Question")
        SectionAccess = apps.get_model("quiz", "SectionAccess")
        Attempt = apps.get_model("quiz", "Attempt")
        AttemptItem = apps.get_model("quiz", "AttemptItem")
        Answer = apps.get_model("quiz", "Answer")
        FreeTrial = apps.get_model("quiz", "FreeTrial")
        PromoUsage = apps.get_model("quiz", "PromoUsage")

        first = Learner.objects.create(user=User.objects.create(username="before-reset"))
        second = Learner.objects.create(user=User.objects.create(username="another-account"))
        bank = Bank.objects.create(pk="3", name="3rd Class", position=0)
        section = Section.objects.create(pk="3A1", bank=bank, name="Section A1", position=0)
        other_section = Section.objects.create(pk="3A2", bank=bank, name="Section A2", position=1)
        for learner, section_, source in ((first, section, "legacy"), (first, other_section, "manual"),
                                          (second, section, "promo"), (second, other_section, "stripe")):
            SectionAccess.objects.create(learner=learner, section=section_, source=source)
        chapter = Chapter.objects.create(pk="chapter", section=section, name="Chapter", position=0)
        question = Question.objects.create(chapter=chapter, source_id="q", version="1", fingerprint="q",
            prompt="Sample", choices=[{"letter": "A", "text": "Answer"}], correct_answer="A", position=0)
        full = Attempt.objects.create(learner=first, section=section, mode="exam", start_key=uuid.uuid4())
        item = AttemptItem.objects.create(attempt=full, question=question, position=0)
        Answer.objects.create(item=item, selected="A", correct=True)
        trial = FreeTrial.objects.create(learner=second, section=section)
        trial.questions.add(question)
        sample = Attempt.objects.create(learner=second, section=section, mode="exam", is_trial=True, start_key=uuid.uuid4())
        PromoUsage.objects.create(code="free", uses=1)

        executor = MigrationExecutor(connection)
        executor.migrate(current)
        self.assertFalse(SectionAccess.objects.exists())
        full.refresh_from_db()
        sample.refresh_from_db()
        self.assertEqual(full.status, "quit")
        self.assertIsNotNone(full.finished_at)
        self.assertEqual(sample.status, "active")
        self.assertEqual(Answer.objects.get().item_id, item.pk)
        self.assertEqual(trial.questions.count(), 1)
        self.assertEqual(PromoUsage.objects.get().uses, 1)
        self.assertEqual(User.objects.count(), 2)

        # Later unlocks survive another migrate/startup; the reset is not a policy
        # that continually removes legitimately acquired section access.
        SectionAccess.objects.create(learner=first, section=section, source="promo")
        MigrationExecutor(connection).migrate(current)
        self.assertEqual(SectionAccess.objects.count(), 1)
