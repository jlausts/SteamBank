"""Attach old browser history once; authenticated account ownership is authoritative."""
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from quiz.models import Attempt, Learner, QuestionHistory


@transaction.atomic
def learner_for_login(request, user):
    # Serialize first logins on multiple devices as well as legacy-history merges.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    learner = Learner.objects.select_for_update().filter(user=user).first()
    try:
        legacy_id = uuid.UUID(str(request.session.get("learner_id", "")))
    except ValueError:
        legacy_id = None
    legacy = Learner.objects.select_for_update().filter(pk=legacy_id, user__isnull=True).first() if legacy_id else None
    if learner is None:
        if legacy:
            legacy.user = user
            legacy.save(update_fields=["user"])
            learner = legacy
        else:
            learner = Learner.objects.create(user=user)
    elif legacy:
        merge_legacy_history(legacy, learner)
    request.session["learner_id"] = str(learner.pk)
    return learner


def merge_legacy_history(source, target):
    """Keep every answer and combine rotation counts without two active exams."""
    if target.attempts.filter(mode="exam", status="active").exists():
        source.attempts.filter(mode="exam", status="active").update(status="quit", finished_at=timezone.now())
    # Start keys are client retry identifiers; preserve attempt IDs and their answers.
    collisions = source.attempts.filter(start_key__in=target.attempts.values("start_key"))
    for attempt in collisions:
        attempt.start_key = uuid.uuid4()
        attempt.save(update_fields=["start_key"])
    Attempt.objects.filter(learner=source).update(learner=target)
    for old in QuestionHistory.objects.filter(learner=source):
        existing = QuestionHistory.objects.filter(learner=target, fingerprint=old.fingerprint).first()
        if existing is None:
            old.learner = target
            old.save(update_fields=["learner"])
            continue
        for field in ("exam_uses", "practice_views", "times_shown"):
            setattr(existing, field, getattr(existing, field) + getattr(old, field))
        for field in ("last_used_at", "last_shown_at"):
            dates = [value for value in (getattr(existing, field), getattr(old, field)) if value is not None]
            setattr(existing, field, max(dates) if dates else None)
        existing.save()
        old.delete()
    # Its attempts/answers now belong to target. Stale cookies cannot claim it again.
    source.delete()
