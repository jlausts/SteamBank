import json
import uuid
from datetime import timedelta
from types import SimpleNamespace

from django.test import Client, TestCase, SimpleTestCase
from django.utils import timezone
from quiz.models import Answer, Attempt, AttemptItem, Bank, Chapter, Learner, Question, QuestionHistory, Section
from quiz.services import select_exam
from .helpers import sign_in


class APITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        bank = Bank.objects.create(pk="3", name="3rd Class", has_chapters=True, position=0)
        cls.section = Section.objects.create(pk="3A1", bank=bank, name="Test section", position=0)
        cls.chapters = [Chapter.objects.create(pk=f"ch{i}", section=cls.section, name=f"Chapter {i}", position=i) for i in range(2)]
        Question.objects.bulk_create([
            Question(source_id=f"{c.pk}-{i}", version="v1", fingerprint=f"{c.pk}-{i}", chapter=c,
                     prompt=f"Private question {c.pk} {i}", choices=[{"letter": "A", "text": "Yes"}, {"letter": "B", "text": "No"}],
                     correct_answer="B", position=i) for c in cls.chapters for i in range(120)
        ])

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        sign_in(self.client, full_access=True)
        self.csrf = self.client.cookies["csrftoken"].value

    def post(self, path, data, client=None):
        client = client or self.client
        return client.post(path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def start(self, client=None, **overrides):
        payload = {"sectionId": "3A1", "mode": "exam", "startKey": str(uuid.uuid4()), **overrides}
        response = self.post("/api/attempts/", payload, client)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["attempt"]

    def show(self, attempt, position=0):
        response = self.post(f'/api/attempts/{attempt["id"]}/question/', {"position": position})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def submit(self, attempt, position=0, answer="B", **data):
        return self.post(f'/api/attempts/{attempt["id"]}/answers/{position}/', {"answer": answer, **data})

    def test_no_bank_or_keys_in_html_metadata_or_attempt(self):
        html = self.client.get("/").content.decode()
        boot = self.client.get("/api/bootstrap/").json()
        attempt = self.start()
        for payload in (html, json.dumps(boot), json.dumps(attempt)):
            self.assertNotIn("Private question", payload)
            self.assertNotIn("correctAnswer", payload)
            self.assertNotIn('"choices":', payload)
        self.assertEqual(len(attempt["dots"]), 100)
        response = self.show(attempt)
        self.assertNotIn("feedback", response["question"])
        self.assertEqual(json.dumps(response).count("Private question"), 1)
        self.assertIn("no-store", self.client.get("/api/bootstrap/")["Cache-Control"])

    def test_first_answer_is_final_and_duplicate_request_is_idempotent(self):
        attempt = self.start()
        self.show(attempt)
        response = self.submit(attempt, answer="A", correct=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["question"]["feedback"]["correct"])
        self.assertEqual(response.json()["question"]["feedback"]["correctAnswer"], "B")
        self.assertEqual(self.submit(attempt, answer="A").status_code, 200)
        self.assertEqual(self.submit(attempt, answer="B").status_code, 409)
        self.assertEqual(Answer.objects.count(), 1)
        self.assertFalse(Answer.objects.get().correct)
        self.assertEqual(self.show(attempt)["attempt"]["remaining"], 99)

    def test_must_show_question_before_answering_and_validate_positions(self):
        attempt = self.start()
        self.assertEqual(self.submit(attempt).status_code, 409)
        for position in (-1, True, "0", [0]):
            response = self.post(f'/api/attempts/{attempt["id"]}/question/', {"position": position})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.post(f'/api/attempts/{attempt["id"]}/question/', {"position": 100}).status_code, 404)
        self.show(attempt)
        self.assertEqual(self.submit(attempt, answer="G").status_code, 400)
        self.assertEqual(Answer.objects.count(), 0)

    def test_other_learner_cannot_access_or_mutate_attempt(self):
        attempt = self.start()
        other = Client(enforce_csrf_checks=True)
        sign_in(other)
        self.assertEqual(other.get(f'/api/attempts/{attempt["id"]}/').status_code, 404)
        self.assertEqual(other.get(f'/api/attempts/{attempt["id"]}/results/').status_code, 404)
        for endpoint, body in (("question/", {"position": 0}), ("answers/0/", {"answer": "B"}), ("quit/", {})):
            self.assertEqual(self.post(f'/api/attempts/{attempt["id"]}/{endpoint}', body, other).status_code, 404)
        self.assertIsNone(other.get("/api/bootstrap/").json()["savedExam"])

    def test_csrf_and_no_public_source_files(self):
        self.assertEqual(self.client.post("/api/attempts/", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(Client().get("/api/bootstrap/").status_code, 401)
        for path in ("/db.sqlite3", "/questions/4th/4A.txt", "/new_tests/index.html", "/static/../db.sqlite3", "/static/%2e%2e/db.sqlite3"):
            self.assertIn(self.client.get(path).status_code, (400, 404))
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        self.assertNotIn("bankData", self.client.get("/").content.decode())

    def test_bad_start_payload_and_methods_are_rejected(self):
        for data in ([], None, {}, {"startKey": "bad"}, {"startKey": str(uuid.uuid4()), "sectionId": [], "mode": "exam"}):
            self.assertEqual(self.post("/api/attempts/", data).status_code, 400)
        self.assertEqual(self.client.get("/api/attempts/").status_code, 405)
        self.assertEqual(self.post("/api/bootstrap/", {}).status_code, 405)

    def test_quit_retains_answers_and_exposures_but_removes_resume(self):
        attempt = self.start()
        self.show(attempt)
        self.submit(attempt)
        url = f'/api/attempts/{attempt["id"]}/quit/'
        self.assertEqual(self.post(url, {}).status_code, 200)
        self.assertEqual(self.post(url, {}).status_code, 200)
        self.assertIsNone(self.client.get("/api/bootstrap/").json()["savedExam"])
        self.assertEqual(Answer.objects.count(), 1)
        self.assertEqual(QuestionHistory.objects.count(), 100)
        self.assertEqual(Attempt.objects.get().status, "quit")
        self.assertEqual(self.submit(attempt).status_code, 409)

    def test_fresh_exams_avoid_repeats_then_use_minimum_available(self):
        seen = set()
        for expected_repeats in (0, 0, 60):
            attempt = self.start()
            ids = set(AttemptItem.objects.filter(attempt_id=attempt["id"]).values_list("question__fingerprint", flat=True))
            self.assertEqual(len(ids), 100)
            self.assertEqual(len(ids & seen), expected_repeats)
            seen |= ids
            self.post(f'/api/attempts/{attempt["id"]}/quit/', {})
        self.assertEqual(len(seen), 240)
        self.assertLessEqual(max(QuestionHistory.objects.values_list("exam_uses", flat=True)), 2)

    def test_start_retries_and_explicit_replacement(self):
        key = str(uuid.uuid4())
        attempt = self.start(startKey=key)
        self.assertEqual(self.start(startKey=key)["id"], attempt["id"])
        self.assertEqual(Attempt.objects.count(), 1)
        self.assertEqual(sum(QuestionHistory.objects.values_list("exam_uses", flat=True)), 100)
        self.assertEqual(self.post("/api/attempts/", {"startKey": str(uuid.uuid4()), "sectionId": "3A1", "mode": "exam"}).status_code, 409)
        new = self.start(replaceId=attempt["id"])
        self.assertNotEqual(new["id"], attempt["id"])
        self.assertEqual(Attempt.objects.filter(status="active").count(), 1)

    def test_shown_history_counts_once_per_occurrence(self):
        attempt = self.start(mode="chapter", chapterId="ch0")
        first = self.show(attempt)
        self.show(attempt)
        self.assertEqual(QuestionHistory.objects.count(), 1)
        history = QuestionHistory.objects.get()
        self.assertEqual((history.practice_views, history.times_shown), (1, 1))
        self.submit(attempt)
        next_attempt = self.start(mode="chapter", chapterId="ch0")
        self.assertEqual(next_attempt["remaining"], 120)
        self.assertEqual(Answer.objects.count(), 1)
        self.assertEqual(Attempt.objects.get(pk=attempt["id"]).status, "quit")

    def test_resume_preserves_position_and_grading(self):
        attempt = self.start()
        self.show(attempt, 37)
        self.submit(attempt, 37)
        self.client.get("/")
        saved = self.client.get("/api/bootstrap/").json()["savedExam"]
        self.assertEqual((saved["id"], saved["index"], saved["remaining"], saved["percent"]), (attempt["id"], 37, 99, 100))

    def test_completed_results_only_metadata_and_single_question_review(self):
        Question.objects.filter(chapter=self.chapters[0], position__gte=3).update(active=False)
        attempt = self.start(mode="chapter", chapterId="ch0")
        self.assertEqual(self.client.get(f'/api/attempts/{attempt["id"]}/results/').status_code, 409)
        for i, answer in enumerate(("A", "B", "B")):
            self.show(attempt, i)
            self.submit(attempt, i, answer)
        response = self.client.get(f'/api/attempts/{attempt["id"]}/results/')
        self.assertEqual(response.status_code, 200)
        state = response.json()["attempt"]
        self.assertEqual((state["status"], state["correct"], state["percent"]), ("complete", 2, 67))
        self.assertNotIn("Private question", response.content.decode())
        self.assertNotIn("correctAnswer", response.content.decode())
        review = self.show(attempt)
        self.assertEqual(json.dumps(review).count("Private question"), 1)
        self.assertEqual(Answer.objects.count(), 3)

    def test_independent_learners_have_independent_rotation(self):
        self.start()
        other = Client(enforce_csrf_checks=True)
        sign_in(other, full_access=True)
        attempt = self.start(client=other)
        learner_id = Attempt.objects.get(pk=attempt["id"]).learner_id
        self.assertEqual(QuestionHistory.objects.filter(learner_id=learner_id, exam_uses=1).count(), 100)


class SelectionTests(SimpleTestCase):
    def make_pool(self, sizes):
        chapters = [SimpleNamespace(pk=str(i)) for i in range(len(sizes))]
        questions = [SimpleNamespace(chapter_id=c.pk, fingerprint=f"{c.pk}-{i}") for c, size in zip(chapters, sizes) for i in range(size)]
        return chapters, questions

    def test_short_chapter_balance_and_grouping(self):
        chapters, questions = self.make_pool([5, 120, 120, 120])
        result = select_exam(chapters, questions, {})
        counts = [sum(q.chapter_id == c.pk for q in result) for c in chapters]
        self.assertEqual(counts[0], 5)
        self.assertLessEqual(max(counts[1:]) - min(counts[1:]), 1)
        self.assertEqual([q.chapter_id for q in result], sorted(q.chapter_id for q in result))

    def test_unseen_then_least_used_then_oldest(self):
        chapters, questions = self.make_pool([120])
        now = timezone.now()
        history = {q.fingerprint: SimpleNamespace(exam_uses=2, practice_views=0, times_shown=1, last_shown_at=now, last_used_at=now) for q in questions}
        for q in questions[:20]:
            del history[q.fingerprint]
        for q in questions[20:60]:
            history[q.fingerprint].exam_uses = 1
        for q in questions[60:100]:
            history[q.fingerprint].last_used_at = now - timedelta(days=10)
        result = select_exam(chapters, questions, history)
        self.assertEqual({q.fingerprint for q in result}, {q.fingerprint for q in questions[:100]})

    def test_unopened_questions_remain_preferred_after_abandoned_exams(self):
        chapters, questions = self.make_pool([120])
        now = timezone.now()
        history = {q.fingerprint: SimpleNamespace(exam_uses=1, practice_views=0, times_shown=1,
                                                 last_shown_at=now, last_used_at=now) for q in questions}
        # These questions were allocated repeatedly but never displayed. They
        # should still precede questions actually seen, regardless of use count.
        for q in questions[:100]:
            history[q.fingerprint].times_shown = 0
            history[q.fingerprint].exam_uses = 5
            history[q.fingerprint].last_shown_at = None
        result = select_exam(chapters, questions, history)
        self.assertEqual({q.fingerprint for q in result}, {q.fingerprint for q in questions[:100]})

    def test_duplicate_content_not_repeated_within_exam(self):
        chapters, questions = self.make_pool([70, 70])
        for i in range(20):
            questions[70+i].fingerprint = questions[i].fingerprint
        result = select_exam(chapters, questions, {})
        self.assertEqual(len({q.fingerprint for q in result}), 100)

    def test_undersized_bank_rejected(self):
        chapters, questions = self.make_pool([20, 30])
        with self.assertRaises(ValueError):
            select_exam(chapters, questions, {})
