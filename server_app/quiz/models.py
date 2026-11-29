import uuid
from django.conf import settings
from django.db import models


class Learner(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Null remains valid for legacy browser history, attached on the next verified login.
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class Bank(models.Model):
    id = models.CharField(primary_key=True, max_length=8)
    name = models.CharField(max_length=100)
    has_chapters = models.BooleanField(default=True)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]


class Section(models.Model):
    id = models.CharField(primary_key=True, max_length=20)
    bank = models.ForeignKey(Bank, on_delete=models.PROTECT, related_name="sections")
    name = models.CharField(max_length=200)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]


class Chapter(models.Model):
    id = models.CharField(primary_key=True, max_length=40)
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="chapters")
    name = models.CharField(max_length=300)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]


class SectionAccess(models.Model):
    learner = models.ForeignKey(Learner, on_delete=models.CASCADE, related_name="section_access")
    section = models.ForeignKey(Section, on_delete=models.PROTECT)
    source = models.CharField(max_length=16, default="manual", choices=[("manual", "Manual"), ("promo", "Promo code"), ("stripe", "Stripe payment"), ("legacy", "Existing account")])
    granted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "section"], name="one_section_access")]


class PromoUsage(models.Model):
    """Lifetime usage stays here when the CSV changes or an account is deleted."""
    code = models.CharField(primary_key=True, max_length=64)
    uses = models.PositiveIntegerField(default=0)


class Purchase(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Keep payment reconciliation and promo reservations after account deletion;
    # no email, card details or other user profile data is stored in this record.
    learner = models.ForeignKey(Learner, null=True, on_delete=models.SET_NULL, related_name="purchases")
    section = models.ForeignKey(Section, on_delete=models.PROTECT)
    amount_cents = models.PositiveIntegerField()
    promo_code = models.CharField(max_length=64, blank=True, db_index=True)
    discount_percent = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=10, default="creating", choices=[
        ("creating", "Creating checkout"), ("pending", "Awaiting payment"), ("paid", "Paid"), ("expired", "Expired or cancelled"),
    ])
    stripe_session_id = models.CharField(max_length=255, null=True, blank=True, unique=True)
    checkout_url = models.TextField(blank=True)
    creation_attempted = models.BooleanField(default=False)
    # Stable parameters let a lost Stripe response be retried with the same key.
    checkout_parameters = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "section"],
            condition=models.Q(status__in=["creating", "pending"]), name="one_open_section_checkout")]


class Question(models.Model):
    """An immutable content version. Reimport retires versions instead of deleting them."""
    source_id = models.CharField(max_length=160, db_index=True)
    version = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=24, db_index=True)
    chapter = models.ForeignKey(Chapter, on_delete=models.PROTECT, related_name="questions")
    prompt = models.TextField()
    choices = models.JSONField()
    correct_answer = models.CharField(max_length=1)
    notice = models.TextField(blank=True)
    exam_eligible = models.BooleanField(default=True)
    active = models.BooleanField(default=True, db_index=True)
    position = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source_id", "version"], name="question_version_unique")]


class FreeTrial(models.Model):
    learner = models.ForeignKey(Learner, on_delete=models.CASCADE, related_name="free_trials")
    section = models.ForeignKey(Section, on_delete=models.PROTECT)
    # Pin immutable versions once. Retries, new sessions and imports cannot rotate
    # the trial into access to the rest of the question bank.
    questions = models.ManyToManyField(Question)
    started_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "section"], name="one_trial_per_learner_section")]


class Attempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    learner = models.ForeignKey(Learner, on_delete=models.PROTECT, related_name="attempts")
    section = models.ForeignKey(Section, on_delete=models.PROTECT)
    chapter = models.ForeignKey(Chapter, null=True, blank=True, on_delete=models.PROTECT)
    mode = models.CharField(max_length=10, choices=[("exam", "Exam"), ("chapter", "Chapter")])
    is_trial = models.BooleanField(default=False)
    status = models.CharField(max_length=10, default="active", choices=[("active", "Active"), ("complete", "Complete"), ("quit", "Quit")])
    start_key = models.UUIDField()
    cursor = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["learner", "start_key"], name="attempt_start_once"),
            models.UniqueConstraint(fields=["learner"], condition=models.Q(mode="exam", status="active"), name="one_active_exam"),
        ]


class AttemptItem(models.Model):
    attempt = models.ForeignKey(Attempt, on_delete=models.PROTECT, related_name="items")
    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()
    first_shown_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["attempt", "position"], name="one_item_per_position")]


class Answer(models.Model):
    """One accepted, server-graded answer per occurrence, retained even after Quit."""
    item = models.OneToOneField(AttemptItem, on_delete=models.PROTECT, related_name="answer")
    selected = models.CharField(max_length=1)
    correct = models.BooleanField()
    received_at = models.DateTimeField(auto_now_add=True)


class QuestionHistory(models.Model):
    learner = models.ForeignKey(Learner, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=24)
    exam_uses = models.PositiveIntegerField(default=0)
    practice_views = models.PositiveIntegerField(default=0)
    times_shown = models.PositiveIntegerField(default=0)
    last_used_at = models.DateTimeField(null=True)
    last_shown_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "fingerprint"], name="learner_content_history")]
