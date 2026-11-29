"""Exam selection and response shapes. Question text is only serialized singly."""
import random
from django.db.models import Count, Q
from django.utils import timezone
from .models import Answer, Attempt, AttemptItem, Bank, Question, QuestionHistory


def catalog_metadata():
    banks = Bank.objects.prefetch_related("sections__chapters").all()
    from .models import Chapter
    counts = dict(Chapter.objects.annotate(n=Count("questions", filter=Q(questions__active=True))).values_list("id", "n"))
    result = []
    for bank in banks:
        sections = []
        for section in bank.sections.all():
            chapters = [{"id": c.pk, "name": c.name, "count": counts[c.pk]} for c in section.chapters.all() if counts[c.pk]]
            if chapters:
                sections.append({"id": section.pk, "name": section.name, "chapters": chapters, "count": sum(c["count"] for c in chapters)})
        result.append({"id": bank.pk, "name": bank.name, "hasChapters": bank.has_chapters, "sections": sections})
    return {"classes": result}


def understanding_from_answers(answers):
    """Replay accepted answers in time order, independently for each question version.

    A first-ever correct answer qualifies immediately. Any wrong answer clears
    understanding; recovery then requires two consecutive correct occurrences.
    """
    streaks, understood = {}, set()
    for question_id, correct in answers:
        first = question_id not in streaks
        streaks[question_id] = streaks.get(question_id, 0) + 1 if correct else 0
        if correct and (first or streaks[question_id] >= 2):
            understood.add(question_id)
        elif not correct:
            understood.discard(question_id)
    return understood, set(streaks)


def understanding_progress(learner, bank):
    # Only IDs/outcomes are read here. No question wording or answer keys are
    # included in progress responses. Existing history works without a backfill.
    current_questions = list(Question.objects.filter(active=True, chapter__section__bank=bank)
                             .values_list("id", "chapter_id"))
    answers = Answer.objects.filter(item__attempt__learner=learner, item__question__active=True,
                                    item__question__chapter__section__bank=bank)
    ordered = answers.order_by("received_at", "pk").values_list("item__question_id", "correct").iterator()
    understood, tried = understanding_from_answers(ordered)
    chapter_counts = {}
    for question_id, chapter_id in current_questions:
        counts = chapter_counts.setdefault(chapter_id, {"total": 0, "understood": 0, "needsPractice": 0, "notTried": 0})
        counts["total"] += 1
        counts["understood" if question_id in understood else "needsPractice" if question_id in tried else "notTried"] += 1

    def with_percent(counts):
        total, known = counts["total"], counts["understood"]
        percent = round(100 * known / total, 1) if total else 0
        # A rounded display must not claim completion when a question remains.
        if known < total:
            percent = min(percent, 99.9)
        return {**counts, "percent": percent}

    sections = []
    for section in bank.sections.prefetch_related("chapters").all():
        chapters = [{"id": ch.pk, "name": ch.name, **with_percent(chapter_counts[ch.pk])}
                    for ch in section.chapters.all() if ch.pk in chapter_counts]
        if not chapters:
            continue
        totals = {key: sum(ch[key] for ch in chapters) for key in ("total", "understood", "needsPractice", "notTried")}
        sections.append({"id": section.pk, "name": section.name, **with_percent(totals), "chapters": chapters})
    return {"classId": bank.pk, "sections": sections}


def select_exam(chapters, questions, history, size=100, rng=None):
    """Balance chapters first; within that constraint prefer least-used/oldest content.

    Reserve every exam allocation, even if quit before viewing, so generating another
    bundle rotates through the bank. Practice counts when a question is first shown.
    Fingerprints also prevent repeated content under different source IDs.
    """
    rng = rng or random.SystemRandom()

    def priority(q):
        h = history.get(q.fingerprint)
        if not h:
            return (0, 0, 0, 0)
        # Actual display count takes precedence. Among unseen content, reservation
        # counts rotate whole bundles before reusing unvisited questions from a
        # previous bundle. A run of abandoned exams must not exhaust "unseen".
        return (h.times_shown, h.exam_uses + h.practice_views,
                h.last_shown_at.timestamp() if h.last_shown_at else 0,
                h.last_used_at.timestamp() if h.last_used_at else 0)

    pools = []
    for chapter in chapters:
        items = [q for q in questions if q.chapter_id == chapter.pk]
        rng.shuffle(items)
        items.sort(key=priority, reverse=True)
        pools.append({"items": items, "chosen": []})
    used = set()
    for _ in range(size):
        for pool in pools:
            while pool["items"] and pool["items"][-1].fingerprint in used:
                pool["items"].pop()
        available = [pool for pool in pools if pool["items"]]
        if not available:
            raise ValueError("This section does not have 100 distinct eligible questions.")
        minimum = min(len(pool["chosen"]) for pool in available)
        candidates = [pool for pool in available if len(pool["chosen"]) == minimum]
        rng.shuffle(candidates)
        pool = min(candidates, key=lambda p: priority(p["items"][-1]))
        question = pool["items"].pop()
        used.add(question.fingerprint)
        pool["chosen"].append(question)
    for pool in pools:
        rng.shuffle(pool["chosen"])
    return [q for pool in pools for q in pool["chosen"]]


def reserve_exam(learner, questions, history):
    now, added, changed = timezone.now(), [], []
    for q in questions:
        h = history.get(q.fingerprint)
        if h is None:
            h = QuestionHistory(learner=learner, fingerprint=q.fingerprint)
            added.append(h)
        else:
            changed.append(h)
        h.exam_uses += 1
        h.last_used_at = now
    QuestionHistory.objects.bulk_create(added)
    QuestionHistory.objects.bulk_update(changed, ["exam_uses", "last_used_at"])


def mark_shown(item):
    if item.first_shown_at is not None:
        return
    now = timezone.now()
    item.first_shown_at = now
    item.save(update_fields=["first_shown_at"])
    h, _ = QuestionHistory.objects.get_or_create(learner=item.attempt.learner, fingerprint=item.question.fingerprint)
    h.times_shown += 1
    h.last_shown_at = now
    if item.attempt.mode == "chapter":
        h.practice_views += 1
        h.last_used_at = now
    h.save()


def item_status(item):
    answer = getattr(item, "answer", None)
    return "unanswered" if answer is None else "correct" if answer.correct else "wrong"


def attempt_state(attempt):
    items = list(attempt.items.select_related("question__chapter", "answer"))
    statuses = [item_status(item) for item in items]
    correct, answered = statuses.count("correct"), len(items) - statuses.count("unanswered")
    chapters = {}
    for item, status in zip(items, statuses):
        ch = item.question.chapter
        row = chapters.setdefault(ch.pk, {"id": ch.pk, "name": ch.name, "total": 0, "correct": 0})
        row["total"] += 1
        row["correct"] += status == "correct"
    return {
        "id": str(attempt.pk), "classId": attempt.section.bank_id,
        "section": {"id": attempt.section_id, "name": attempt.section.name},
        "chapter": {"id": attempt.chapter_id, "name": attempt.chapter.name} if attempt.chapter_id else None,
        "mode": attempt.mode, "isTrial": attempt.is_trial, "status": attempt.status, "index": attempt.cursor,
        "total": len(items), "remaining": len(items) - answered, "correct": correct,
        "percent": int(correct / answered * 100 + 0.5) if answered else 0,
        "dots": [{"position": item.position, "status": status, "chapterId": item.question.chapter_id}
                 for item, status in zip(items, statuses)],
        "chapters": list(chapters.values()),
    }


def question_payload(item):
    q = item.question
    payload = {"position": item.position, "question": q.prompt, "choices": q.choices,
               "chapter": {"id": q.chapter_id, "name": q.chapter.name}, "notice": q.notice}
    answer = getattr(item, "answer", None)
    if answer is not None:
        payload["feedback"] = {"selected": answer.selected, "correct": answer.correct, "correctAnswer": q.correct_answer}
    return payload


def latest_exam(learner):
    return (Attempt.objects.filter(learner=learner, mode="exam", status="active")
            .select_related("section", "chapter").order_by("-created_at").first())


def attempt_history(learner, bank, before=None):
    """Saved scores from every attempt, including stopped and unfinished tests.

    Use a stable cursor so starting a new test between pages does not skip or
    duplicate older records. Aggregate scores without loading question content.
    """
    attempts = Attempt.objects.filter(learner=learner, section__bank=bank)
    total = attempts.count()
    if before is not None:
        attempts = attempts.filter(Q(created_at__lt=before.created_at) |
                                   Q(created_at=before.created_at, pk__lt=before.pk))
    rows = list(attempts.select_related("section", "chapter").annotate(
        question_count=Count("items"), answered_count=Count("items__answer"),
        correct_count=Count("items__answer", filter=Q(items__answer__correct=True)),
    ).order_by("-created_at", "-pk")[:21])
    items = [{
        "id": str(attempt.pk), "mode": attempt.mode, "isTrial": attempt.is_trial, "status": attempt.status,
        "section": {"id": attempt.section_id, "name": attempt.section.name},
        "chapter": {"id": attempt.chapter_id, "name": attempt.chapter.name} if attempt.chapter_id else None,
        "startedAt": attempt.created_at.isoformat(),
        "finishedAt": attempt.finished_at.isoformat() if attempt.finished_at else None,
        "total": attempt.question_count, "answered": attempt.answered_count,
        "correct": attempt.correct_count,
        "percent": int(attempt.correct_count / attempt.answered_count * 100 + 0.5) if attempt.answered_count else None,
    } for attempt in rows[:20]]
    return {"classId": bank.pk, "attempts": items, "total": total,
            "nextBefore": str(rows[19].pk) if len(rows) > 20 else None}
