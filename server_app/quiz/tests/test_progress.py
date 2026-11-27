import uuid
from datetime import timedelta

from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from quiz.models import Answer, Attempt, AttemptItem, Bank, Chapter, Learner, Question, Section
from quiz.services import understanding_from_answers
from .helpers import sign_in


class UnderstandingRuleTests(SimpleTestCase):
    def test_first_correct_and_recovery_after_every_mistake(self):
        for outcomes, expected in [
            ([], False), ([True], True), ([False], False), ([False, True], False),
            ([False, True, True], True), ([False, True, False, True], False),
            ([False, True, False, True, True], True), ([True, False], False),
            ([True, False, True], False), ([True, False, True, True], True),
            ([False, True, True, False], False),
        ]:
            with self.subTest(outcomes=outcomes):
                known, tried = understanding_from_answers(("q", value) for value in outcomes)
                self.assertEqual("q" in known, expected)
                self.assertEqual("q" in tried, bool(outcomes))

    def test_streaks_belong_to_individual_questions(self):
        known, tried = understanding_from_answers([
            (1, False), (1, True), (2, True), (3, False), (1, True), (3, True), (2, False)
        ])
        self.assertEqual(known, {1})
        self.assertEqual(tried, {1, 2, 3})


class ProgressAPITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.bank = Bank.objects.create(pk="3", name="3rd Class", has_chapters=True, position=0)
        cls.section = Section.objects.create(pk="3A1", name="Mechanics", bank=cls.bank, position=0)
        cls.other_section = Section.objects.create(pk="3A2", name="Boilers", bank=cls.bank, position=1)
        cls.chapter = Chapter.objects.create(pk="3A1-ch1", section=cls.section, name="First chapter", position=0)
        cls.short_chapter = Chapter.objects.create(pk="3A1-ch2", section=cls.section, name="Short chapter", position=1)
        cls.other_chapter = Chapter.objects.create(pk="3A2-ch1", section=cls.other_section, name="Other chapter", position=0)
        cls.questions = []
        for chapter, size in [(cls.chapter, 4), (cls.short_chapter, 1), (cls.other_chapter, 2)]:
            for index in range(size):
                cls.questions.append(Question.objects.create(
                    source_id=f"{chapter.pk}-{index}", version="original", fingerprint=f"{chapter.pk}-{index}",
                    chapter=chapter, prompt=f"Private question {chapter.pk} {index}",
                    choices=[{"letter": "A", "text": "Wrong"}, {"letter": "B", "text": "Correct"}],
                    correct_answer="B", position=index,
                ))

    def setUp(self):
        sign_in(self.client)
        self.learner = Learner.objects.get(pk=self.client.session["learner_id"])

    def record(self, question, outcomes, *, learner=None, mode="chapter", status="complete"):
        records = []
        for correct in outcomes:
            attempt = Attempt.objects.create(learner=learner or self.learner, section=question.chapter.section,
                chapter=question.chapter if mode == "chapter" else None, mode=mode, status=status, start_key=uuid.uuid4())
            item = AttemptItem.objects.create(attempt=attempt, question=question, position=0, first_shown_at=timezone.now())
            records.append(Answer.objects.create(item=item, selected="B" if correct else "A", correct=correct))
        return records

    def report(self):
        response = self.client.get("/api/progress/3/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_new_learner_gets_all_sections_and_untried_counts(self):
        result = self.report()
        self.assertEqual(result["classId"], "3")
        self.assertEqual([s["id"] for s in result["sections"]], ["3A1", "3A2"])
        section = result["sections"][0]
        self.assertEqual((section["total"], section["understood"], section["notTried"], section["needsPractice"], section["percent"]), (5, 0, 5, 0, 0))
        self.assertEqual([ch["total"] for ch in section["chapters"]], [4, 1])

    def test_existing_answers_from_exams_and_quit_practice_are_used(self):
        self.record(self.questions[0], [True], mode="exam", status="quit")
        self.record(self.questions[1], [False, True, True], status="quit")
        self.record(self.questions[2], [False, True], status="active")
        before = Answer.objects.count()
        section = self.report()["sections"][0]
        self.assertEqual((section["understood"], section["needsPractice"], section["notTried"], section["percent"]), (2, 1, 2, 40))
        self.assertEqual(Answer.objects.count(), before)
        self.assertEqual(section["chapters"][0]["percent"], 50)

    def test_section_percentage_is_weighted_by_question_counts(self):
        for question in self.questions[:3]:
            self.record(question, [True])
        section = self.report()["sections"][0]
        self.assertEqual([ch["percent"] for ch in section["chapters"]], [75, 0])
        self.assertEqual(section["percent"], 60)
        self.assertEqual(section["understood"], 3)

    def test_wrong_answer_clears_understanding_and_two_later_correct_restore_it(self):
        question = self.questions[0]
        self.record(question, [True])
        self.assertEqual(self.report()["sections"][0]["understood"], 1)
        self.record(question, [False])
        self.assertEqual(self.report()["sections"][0]["needsPractice"], 1)
        self.record(question, [True])
        self.assertEqual(self.report()["sections"][0]["understood"], 0)
        self.record(question, [True])
        self.assertEqual(self.report()["sections"][0]["understood"], 1)

    def test_chronological_order_with_stable_tie_break(self):
        first, second = self.record(self.questions[0], [True, False])
        now = timezone.now()
        Answer.objects.filter(pk=first.pk).update(received_at=now)
        Answer.objects.filter(pk=second.pk).update(received_at=now - timedelta(days=1))
        # Recorded order is wrong, correct: still needs one recovery success.
        self.assertEqual(self.report()["sections"][0]["understood"], 0)
        third = self.record(self.questions[0], [True])[0]
        Answer.objects.filter(pk=third.pk).update(received_at=now)
        self.assertEqual(self.report()["sections"][0]["understood"], 1)

    def test_history_is_private_to_the_current_session(self):
        self.record(self.questions[0], [True])
        other = Client()
        sign_in(other)
        response = other.get(f"/api/progress/3/?learner_id={self.learner.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sections"][0]["understood"], 0)
        self.assertEqual(self.report()["sections"][0]["understood"], 1)

    def test_only_active_question_versions_count(self):
        old = self.questions[0]
        self.record(old, [True])
        old.active = False
        old.save(update_fields=["active"])
        Question.objects.create(source_id=old.source_id, version="changed", fingerprint="changed",
            chapter=old.chapter, prompt="Edited wording", choices=old.choices, correct_answer="B", position=0)
        section = self.report()["sections"][0]
        self.assertEqual((section["total"], section["understood"], section["notTried"]), (5, 0, 5))
        self.assertEqual(Answer.objects.count(), 1)

    def test_reserving_or_viewing_a_question_does_not_imply_understanding(self):
        attempt = Attempt.objects.create(learner=self.learner, section=self.section, mode="exam", start_key=uuid.uuid4())
        AttemptItem.objects.create(attempt=attempt, question=self.questions[0], position=0, first_shown_at=timezone.now())
        self.assertEqual(self.report()["sections"][0]["notTried"], 5)

    def test_duplicate_source_rows_have_independent_question_progress(self):
        first, second = self.questions[:2]
        second.fingerprint = first.fingerprint
        second.save(update_fields=["fingerprint"])
        self.record(first, [True])
        self.assertEqual(self.report()["sections"][0]["understood"], 1)

    def test_fourth_class_and_practice_only_questions(self):
        bank = Bank.objects.create(pk="4", name="4th Class", has_chapters=False, position=1)
        section = Section.objects.create(pk="4A", name="Part A", bank=bank, position=0)
        chapter = Chapter.objects.create(pk="4A-all", name="All questions", section=section, position=0)
        question = Question.objects.create(source_id="diagram", version="1", fingerprint="diagram", chapter=chapter,
            prompt="Diagram question", choices=[], correct_answer="A", exam_eligible=False, position=0)
        response = self.client.get("/api/progress/4/").json()
        self.assertEqual(response["sections"][0]["chapters"][0]["name"], "All questions")
        self.assertEqual(response["sections"][0]["total"], 1)

    def test_response_is_metadata_only_and_requires_a_session(self):
        response = self.client.get("/api/progress/3/")
        self.assertIn("no-store", response["Cache-Control"])
        for private in ("Private question", '"choices"', '"correctAnswer"', '"fingerprint"', '"version"'):
            self.assertNotIn(private, response.content.decode())
        self.assertEqual(Client().get("/api/progress/3/").status_code, 401)
        self.assertEqual(self.client.get("/api/progress/9/").status_code, 404)
        self.assertEqual(self.client.post("/api/progress/3/").status_code, 405)
