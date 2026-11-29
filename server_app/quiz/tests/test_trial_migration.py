from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class SectionTrialMigrationTests(TransactionTestCase):
    def test_existing_sample_survives_and_other_sections_can_be_tried(self):
        previous = [("quiz", "0006_reset_section_access")]
        current = [("quiz", "0007_trials_for_each_section")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(previous)
        apps = executor.loader.project_state(previous).apps
        learner = apps.get_model("quiz", "Learner").objects.create()
        bank = apps.get_model("quiz", "Bank").objects.create(pk="3", name="3rd Class", position=0)
        Section = apps.get_model("quiz", "Section")
        first = Section.objects.create(pk="3A1", bank=bank, name="Section A1", position=0)
        second = Section.objects.create(pk="3A2", bank=bank, name="Section A2", position=1)
        chapter = apps.get_model("quiz", "Chapter").objects.create(pk="chapter", section=first, name="Chapter", position=0)
        question = apps.get_model("quiz", "Question").objects.create(chapter=chapter,
            source_id="sample", version="1", fingerprint="sample", prompt="Saved sample",
            choices=[{"letter": "A", "text": "Answer"}], correct_answer="A", position=0)
        trial = apps.get_model("quiz", "FreeTrial").objects.create(learner=learner, section=first)
        trial.questions.add(question)

        executor = MigrationExecutor(connection)
        executor.migrate(current)
        FreeTrial = executor.loader.project_state(current).apps.get_model("quiz", "FreeTrial")
        saved = FreeTrial.objects.get(pk=trial.pk)
        self.assertEqual(saved.started_at, trial.started_at)
        self.assertEqual(list(saved.questions.values_list("pk", flat=True)), [question.pk])
        FreeTrial.objects.create(learner_id=learner.pk, section_id=second.pk)
        self.assertEqual(FreeTrial.objects.filter(learner_id=learner.pk).count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FreeTrial.objects.create(learner_id=learner.pk, section_id=first.pk)
