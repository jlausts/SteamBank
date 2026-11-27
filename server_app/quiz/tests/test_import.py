from contextlib import redirect_stdout
import io
from unittest.mock import patch
import uuid

from django.core.management import call_command
from django.test import TestCase
from quiz.models import Answer, Attempt, AttemptItem, Learner, Question, Section


class ImportTests(TestCase):
    def test_idempotent_import_retains_old_question_versions_and_answers(self):
        output = io.StringIO()
        call_command("import_questions", stdout=output)
        self.assertEqual(Question.objects.filter(active=True).count(), 7099)
        call_command("import_questions", stdout=output)
        self.assertEqual(Question.objects.count(), 7099)
        question = Question.objects.filter(active=True).first()
        attempt = Attempt.objects.create(learner=Learner.objects.create(), section=question.chapter.section,
                                         mode="exam", start_key=uuid.uuid4())
        item = AttemptItem.objects.create(attempt=attempt, question=question, position=0)
        answer = Answer.objects.create(item=item, selected=question.correct_answer, correct=True)
        from scripts.build_all_quizzes import collect_catalog
        catalog, report = collect_catalog()
        target = next(q for b in catalog["classes"] for s in b["sections"] for c in s["chapters"] for q in c["questions"] if q["id"] == question.source_id)
        target["question"] += " Updated wording."
        with patch("scripts.build_all_quizzes.collect_catalog", return_value=(catalog, report)):
            call_command("import_questions", stdout=output)
        question.refresh_from_db()
        self.assertFalse(question.active)
        self.assertEqual(Question.objects.count(), 7100)
        self.assertEqual(Question.objects.filter(active=True).count(), 7099)
        answer.refresh_from_db()
        self.assertEqual(answer.item.question.prompt, question.prompt)
        self.assertTrue(answer.correct)
