from functools import wraps
import json
import random
import uuid

from django.db import transaction
from django.http import JsonResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET
from allauth.account.decorators import verified_email_required
from allauth.account.models import EmailAddress
from accounts.learners import learner_for_login

from .models import Answer, Attempt, AttemptItem, Bank, Chapter, Learner, Question, QuestionHistory, Section
from .services import attempt_history, attempt_state, latest_exam, mark_shown, question_payload, reserve_exam, select_exam, understanding_progress
from .plans import PlanError, check_question_access, owns_section, plan_catalog, trial_for


class APIError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


def api(method):
    def decorator(view):
        @wraps(view)
        @never_cache
        def wrapped(request, *args, **kwargs):
            try:
                if request.method != method:
                    raise APIError("Method not allowed.", 405)
                if not request.user.is_authenticated:
                    raise APIError("Sign in to continue.", 401)
                if not EmailAddress.objects.filter(user=request.user, verified=True).exists():
                    raise APIError("Verify your email address to continue.", 403)
                # Never trust the old browser learner_id as proof of ownership.
                learner = Learner.objects.filter(user=request.user).first()
                if learner is None:
                    raise APIError("Open the home page to finish setting up your account.", 409)
                request.learner = learner
                if method == "POST":
                    if request.content_type != "application/json":
                        raise APIError("Send a JSON object.")
                    try:
                        request.data = json.loads(request.body)
                    except (ValueError, UnicodeDecodeError):
                        raise APIError("Invalid JSON.")
                    if not isinstance(request.data, dict):
                        raise APIError("Send a JSON object.")
                return JsonResponse(view(request, *args, **kwargs))
            except APIError as error:
                return JsonResponse({"error": error.message}, status=error.status)
            except PlanError as error:
                return JsonResponse({"error": str(error)}, status=403)
            except Http404:
                return JsonResponse({"error": "Attempt or question not found."}, status=404)
        return wrapped
    return decorator


@require_GET
@never_cache
@verified_email_required
@ensure_csrf_cookie
def index(request):
    learner_for_login(request, request.user)
    return render(request, "index.html")


def csrf_failure(request, reason=""):
    if request.path.startswith("/api/"):
        return JsonResponse({"error": "Session check failed. Reload the page and try again."}, status=403)
    return render(request, "account/session_error.html", status=403)


def owned_attempt(request, attempt_id, allow_quit=False):
    attempt = get_object_or_404(Attempt.objects.select_related("section__bank", "chapter"), pk=attempt_id, learner=request.learner)
    if attempt.status == "quit" and not allow_quit:
        raise APIError("This attempt was closed. Start a new session.", 409)
    return attempt


def lock_learner(request):
    # Also serializes starts and answers on PostgreSQL; SQLite uses IMMEDIATE transactions.
    Learner.objects.select_for_update().get(pk=request.learner.pk)


@api("GET")
def bootstrap(request):
    saved = latest_exam(request.learner)
    catalog, plan = plan_catalog(request.learner)
    return {"catalog": catalog, "plan": plan, "savedExam": attempt_state(saved) if saved else None}


@api("GET")
def progress(request, class_id):
    bank = get_object_or_404(Bank, pk=class_id)
    return understanding_progress(request.learner, bank)


@api("GET")
def history(request, class_id):
    bank = get_object_or_404(Bank, pk=class_id)
    before = None
    if "before" in request.GET:
        try:
            before_id = uuid.UUID(request.GET["before"])
        except ValueError:
            raise APIError("Choose a valid test-history page.")
        before = get_object_or_404(Attempt, pk=before_id, learner=request.learner, section__bank=bank)
    return attempt_history(request.learner, bank, before)


@api("POST")
@transaction.atomic
def start(request):
    lock_learner(request)
    data = request.data
    try:
        key = uuid.UUID(str(data.get("startKey", "")))
    except ValueError:
        raise APIError("A valid start key is required.")
    section_id, mode, chapter_id = data.get("sectionId"), data.get("mode"), data.get("chapterId")
    if not isinstance(section_id, str) or mode not in ("exam", "chapter") or (chapter_id is not None and not isinstance(chapter_id, str)):
        raise APIError("Choose a section and session type.")
    section = get_object_or_404(Section.objects.select_related("bank"), pk=section_id)
    full_access = owns_section(request.learner, section)
    trial = trial_for(request.learner, section) if not full_access else None
    previous = Attempt.objects.filter(learner=request.learner, start_key=key).first()
    if previous:
        if (previous.section_id, previous.mode, previous.chapter_id) != (section_id, mode, chapter_id):
            raise APIError("That start key belongs to a different session.", 409)
        if previous.status == "quit":
            raise APIError("That attempt was already closed. Reload to start another.", 409)
        if not full_access and not previous.is_trial:
            raise APIError("Unlock this section to resume the full session.", 403)
        return {"attempt": attempt_state(previous)}
    chapter = None
    if mode == "exam":
        if chapter_id is not None:
            raise APIError("An exam covers the whole section.")
        current = Attempt.objects.filter(learner=request.learner, mode="exam", status="active").first()
        if current and data.get("replaceId") != str(current.pk):
            raise APIError("An exam is already in progress. Reload to resume or quit it.", 409)
        if current:
            current.status, current.finished_at = "quit", timezone.now()
            current.save(update_fields=["status", "finished_at"])
        history = {h.fingerprint: h for h in QuestionHistory.objects.filter(learner=request.learner)}
        if full_access:
            questions = list(Question.objects.filter(active=True, exam_eligible=True, chapter__section=section))
            try:
                questions = select_exam(list(section.chapters.all()), questions, history)
            except ValueError as error:
                raise APIError(str(error))
        else:
            questions = list(trial.questions.order_by("chapter__position", "position", "pk"))
        reserve_exam(request.learner, questions, history)
    else:
        if not section.bank.has_chapters:
            raise APIError("This bank has no chapter practice.")
        chapter = get_object_or_404(Chapter, pk=chapter_id, section=section)
        questions = list(Question.objects.filter(active=True, chapter=chapter) if full_access else trial.questions.filter(chapter=chapter))
        if not questions:
            raise APIError("This chapter has no questions.")
        random.SystemRandom().shuffle(questions)
        # Restarting chapter practice closes its former attempt but never its history.
        Attempt.objects.filter(learner=request.learner, mode="chapter", status="active").update(status="quit", finished_at=timezone.now())
    attempt = Attempt.objects.create(learner=request.learner, section=section, chapter=chapter, mode=mode, start_key=key, is_trial=not full_access)
    AttemptItem.objects.bulk_create([AttemptItem(attempt=attempt, question=q, position=i) for i, q in enumerate(questions)])
    return {"attempt": attempt_state(attempt)}


@api("GET")
def state(request, attempt_id):
    return {"attempt": attempt_state(owned_attempt(request, attempt_id))}


@api("POST")
@transaction.atomic
def question(request, attempt_id):
    lock_learner(request)
    attempt = owned_attempt(request, attempt_id)
    position = request.data.get("position")
    if type(position) is not int or position < 0:
        raise APIError("Choose a valid question position.")
    item = get_object_or_404(attempt.items.select_related("question__chapter", "answer"), position=position)
    check_question_access(request.learner, attempt, item.question)
    mark_shown(item)
    attempt.cursor = position
    attempt.save(update_fields=["cursor"])
    return {"question": question_payload(item), "attempt": attempt_state(attempt)}


@api("POST")
@transaction.atomic
def answer(request, attempt_id, position):
    lock_learner(request)
    attempt = owned_attempt(request, attempt_id)
    item = get_object_or_404(attempt.items.select_related("question__chapter", "answer"), position=position)
    check_question_access(request.learner, attempt, item.question)
    selected = request.data.get("answer")
    if selected not in [c["letter"] for c in item.question.choices]:
        raise APIError("Choose one of the displayed answers.")
    existing = getattr(item, "answer", None)
    if existing is not None:
        if selected != existing.selected:
            raise APIError("Your first answer is final.", 409)
    else:
        if attempt.status != "active" or item.first_shown_at is None:
            raise APIError("Open this question before answering it.", 409)
        Answer.objects.create(item=item, selected=selected, correct=selected == item.question.correct_answer)
        if not attempt.items.filter(answer__isnull=True).exists():
            attempt.status, attempt.finished_at = "complete", timezone.now()
            attempt.save(update_fields=["status", "finished_at"])
    # Re-read to avoid a cached missing reverse OneToOne relation on duplicate retries.
    item = AttemptItem.objects.select_related("question__chapter", "answer").get(pk=item.pk)
    return {"question": question_payload(item), "attempt": attempt_state(attempt)}


@api("POST")
@transaction.atomic
def quit_attempt(request, attempt_id):
    lock_learner(request)
    attempt = owned_attempt(request, attempt_id, allow_quit=True)
    if attempt.status == "complete":
        raise APIError("This exam is complete; its results are available.", 409)
    if attempt.status != "quit":
        attempt.status, attempt.finished_at = "quit", timezone.now()
        attempt.save(update_fields=["status", "finished_at"])
    return {"closed": True}


@api("GET")
def results(request, attempt_id):
    attempt = owned_attempt(request, attempt_id)
    if attempt.status != "complete":
        raise APIError("Finish the questions to see your results.", 409)
    # Only summary/dot metadata. Review fetches one graded question at a time.
    return {"attempt": attempt_state(attempt)}
