import json
import uuid
from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone

from quiz.models import Answer, Attempt, AttemptItem, Bank, Chapter, Learner, Question, Section
from .helpers import sign_in


class TestHistoryAPITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        bank = Bank.objects.create(pk="3", name="3rd Class", has_chapters=True, position=0)
        cls.section = Section.objects.create(pk="3A1", bank=bank, name="Mechanics", position=0)
        cls.chapter = Chapter.objects.create(pk="small", section=cls.section, name="Small chapter", position=0)
        large = Chapter.objects.create(pk="large", section=cls.section, name="Large chapter", position=1)
        for chapter, count in ((cls.chapter, 3), (large, 110)):
            Question.objects.bulk_create([
                Question(source_id=f"{chapter.pk}-{n}", version="original", fingerprint=f"{chapter.pk}-{n}",
                    chapter=chapter, prompt="Private question wording", choices=[{"letter": "A", "text": "Yes"}, {"letter": "B", "text": "No"}],
                    correct_answer="A", position=n) for n in range(count)
            ])
        cls.questions = list(Question.objects.filter(chapter=cls.chapter).order_by("position"))
        other_bank = Bank.objects.create(pk="4", name="4th Class", has_chapters=False, position=1)
        cls.other_section = Section.objects.create(pk="4A", bank=other_bank, name="Fourth Class", position=0)

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.user = sign_in(self.client, full_access=True)
        self.learner = Learner.objects.get(user=self.user)

    def record(self, *, mode="exam", status="complete", correct=2, answered=3, learner=None, section=None):
        attempt = Attempt.objects.create(learner=learner or self.learner, section=section or self.section,
            chapter=self.chapter if mode == "chapter" else None, mode=mode, status=status,
            start_key=uuid.uuid4(), finished_at=timezone.now() if status != "active" else None)
        for index, question in enumerate(self.questions):
            item = AttemptItem.objects.create(attempt=attempt, question=question, position=index,
                first_shown_at=timezone.now() if index < answered else None)
            if index < answered:
                Answer.objects.create(item=item, selected="A" if index < correct else "B", correct=index < correct)
        return attempt

    def history(self, **params):
        response = self.client.get("/api/attempt-history/3/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post(self, path, data):
        return self.client.post(path, json.dumps(data), content_type="application/json",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value)

    def start(self, **options):
        response = self.post("/api/attempts/", {"sectionId": self.section.pk, "mode": "chapter",
            "chapterId": self.chapter.pk, "startKey": str(uuid.uuid4()), **options})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["attempt"]

    def answer(self, attempt, index, letter):
        self.assertEqual(self.post(f'/api/attempts/{attempt["id"]}/question/', {"position": index}).status_code, 200)
        self.assertEqual(self.post(f'/api/attempts/{attempt["id"]}/answers/{index}/', {"answer": letter}).status_code, 200)

    def test_history_includes_every_test_status_and_keeps_scores_distinct(self):
        old = self.record(correct=1)
        Attempt.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=4))
        chapter = self.record(mode="chapter", correct=3)
        stopped = self.record(mode="chapter", status="quit", correct=1, answered=2)
        current = self.record(status="active", correct=0, answered=0)
        report = self.history()
        self.assertEqual(report["total"], 4)
        self.assertIsNone(report["nextBefore"])
        self.assertEqual([row["id"] for row in report["attempts"]], [str(a.pk) for a in (current, stopped, chapter, old)])
        self.assertEqual([row["percent"] for row in report["attempts"]], [None, 50, 100, 33])
        self.assertEqual([row["answered"] for row in report["attempts"]], [0, 2, 3, 3])
        self.assertEqual(report["attempts"][1]["status"], "quit")
        self.assertEqual(report["attempts"][2]["chapter"]["name"], self.chapter.name)
        self.assertIsNone(report["attempts"][0]["finishedAt"])
        self.assertTrue(report["attempts"][1]["finishedAt"])
        self.assertTrue(report["attempts"][3]["startedAt"])

    def test_stable_pagination_keeps_older_tests_when_new_attempts_are_added(self):
        attempts = [self.record() for _ in range(24)]
        # Also exercise tied timestamps: the UUID makes ordering deterministic.
        Attempt.objects.filter(learner=self.learner).update(created_at=timezone.now() - timedelta(days=1))
        first = self.history()
        self.assertEqual(len(first["attempts"]), 20)
        self.assertTrue(first["nextBefore"])
        new = self.record()
        second = self.history(before=first["nextBefore"])
        self.assertEqual(len(second["attempts"]), 4)
        self.assertIsNone(second["nextBefore"])
        ids = [row["id"] for row in first["attempts"] + second["attempts"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {str(a.pk) for a in attempts})
        self.assertEqual(self.history()["attempts"][0]["id"], str(new.pk))

    def test_history_is_private_metadata_and_cursor_cannot_access_another_account(self):
        self.record()
        self.record(section=self.other_section)
        other = Client()
        other_user = sign_in(other)
        private = self.record(learner=Learner.objects.get(user=other_user))
        response = self.client.get("/api/attempt-history/3/")
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(self.client.get("/api/attempt-history/4/").json()["total"], 1)
        self.assertIn("no-store", response["Cache-Control"])
        for secret in ("Private question", '"choices"', '"correctAnswer"', '"dots"', '"fingerprint"', '"version"'):
            self.assertNotIn(secret, response.content.decode())
        self.assertEqual(Client().get("/api/attempt-history/3/").status_code, 401)
        self.assertEqual(self.client.get("/api/attempt-history/9/").status_code, 404)
        self.assertEqual(self.client.get("/api/attempt-history/3/", {"before": str(private.pk)}).status_code, 404)
        self.assertEqual(self.client.get("/api/attempt-history/3/", {"before": "bad"}).status_code, 400)
        self.assertEqual(self.post("/api/attempt-history/3/", {}).status_code, 405)

    def test_finished_stopped_and_restarted_chapters_remain_in_history(self):
        first = self.start()
        for index in range(3):
            self.answer(first, index, "B")
        second = self.start()
        for index in range(3):
            self.answer(second, index, "A")
        stopped = self.start()
        self.answer(stopped, 0, "A")
        self.start()  # Closes that incomplete chapter without deleting answers.
        report = self.history()
        self.assertEqual(report["total"], 4)
        by_id = {row["id"]: row for row in report["attempts"]}
        self.assertEqual((by_id[first["id"]]["percent"], by_id[second["id"]]["percent"]), (0, 100))
        self.assertEqual((by_id[stopped["id"]]["status"], by_id[stopped["id"]]["answered"]), ("quit", 1))
        self.assertEqual(Answer.objects.count(), 7)
        # Retired question versions remain part of their original test's score.
        Question.objects.filter(chapter=self.chapter).update(active=False)
        self.assertEqual({row["id"]: row for row in self.history()["attempts"]}[first["id"]]["percent"], 0)
        for attempt, score in ((first, 0), (second, 100)):
            result = self.client.get(f'/api/attempts/{attempt["id"]}/results/').json()["attempt"]
            self.assertEqual(result["percent"], score)
        self.assertEqual(Answer.objects.count(), 7)

    def test_old_exam_review_does_not_replace_current_resume_or_change_history(self):
        old = self.record()
        self.assertIsNone(self.client.get("/api/bootstrap/").json()["savedExam"])
        current = self.start(mode="exam", chapterId=None)
        before = self.history()
        self.assertEqual(self.client.get(f"/api/attempts/{old.pk}/results/").status_code, 200)
        self.assertEqual(self.post(f"/api/attempts/{old.pk}/question/", {"position": 0}).status_code, 200)
        self.assertEqual(self.client.get("/api/bootstrap/").json()["savedExam"]["id"], current["id"])
        self.assertEqual(self.history(), before)
        self.assertEqual(Answer.objects.count(), 3)

    def test_empty_history_is_valid(self):
        self.assertEqual(self.history(), {"classId": "3", "attempts": [], "total": 0, "nextBefore": None})
