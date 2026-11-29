"""Section entitlements, fixed free samples, and operator-maintained promo codes."""
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date
import logging
from pathlib import Path
import random
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import FreeTrial, Learner, PromoUsage, Purchase, Question, SectionAccess
from .services import catalog_metadata

SECTION_PRICE = 30
TRIAL_QUESTIONS_PER_CHAPTER = 3
logger = logging.getLogger(__name__)


class PlanError(Exception):
    pass


@dataclass(frozen=True)
class PromoOffer:
    code: str = ""
    discount_percent: int = 0

    @property
    def amount_cents(self):
        return SECTION_PRICE * (100 - self.discount_percent)


def owns_section(learner, section):
    return SectionAccess.objects.filter(learner=learner, section=section).exists()


def plan_catalog(learner):
    catalog = catalog_metadata()
    owned = set(SectionAccess.objects.filter(learner=learner).values_list("section_id", flat=True))
    trial_sections = set(FreeTrial.objects.filter(learner=learner).values_list("section_id", flat=True))
    samples = Counter(Question.objects.filter(freetrial__learner=learner).values_list("chapter_id", flat=True))
    for bank in catalog["classes"]:
        for section in bank["sections"]:
            section["access"] = "owned" if section["id"] in owned else "trial"
            section["trialCount"] = 0
            for chapter in section["chapters"]:
                sample_count = samples.get(chapter["id"], 0) if section["id"] in trial_sections else min(TRIAL_QUESTIONS_PER_CHAPTER, chapter["count"])
                chapter["availableCount"] = chapter["count"] if section["access"] == "owned" else sample_count
                section["trialCount"] += sample_count
    return catalog, {
        "ownedCount": len(owned), "price": SECTION_PRICE, "currency": "CAD",
        "trialSectionCount": sum(section["access"] == "trial" for bank in catalog["classes"] for section in bank["sections"]),
    }


@transaction.atomic
def trial_for(learner, section):
    """Save the section's fixed sample on first use; no activation is required."""
    Learner.objects.select_for_update().get(pk=learner.pk)
    previous = FreeTrial.objects.filter(learner=learner, section=section).first()
    if previous:
        return previous
    if owns_section(learner, section):
        raise PlanError("You already have full access to this section.")
    questions = []
    rng = random.SystemRandom()
    for chapter in section.chapters.prefetch_related("questions").all():
        available = [question for question in chapter.questions.all() if question.active]
        questions.extend(rng.sample(available, min(TRIAL_QUESTIONS_PER_CHAPTER, len(available))))
    if not questions:
        raise PlanError("This section does not have questions available yet.")
    trial = FreeTrial.objects.create(learner=learner, section=section)
    trial.questions.set(questions)
    return trial


def check_question_access(learner, attempt, question):
    if owns_section(learner, attempt.section_id):
        return
    if attempt.is_trial and FreeTrial.objects.filter(
        learner=learner, section=attempt.section_id, questions=question,
    ).exists():
        return
    raise PlanError("Unlock this section from its class page to access the full question bank.")


def read_promo_codes():
    """Read on every redemption, fail closed on invalid configuration, never rewrite."""
    codes = {}
    try:
        with Path(settings.STEAMBANK_PROMO_CODES_FILE).open(newline="", encoding="utf-8-sig") as handle:
            rows = csv.DictReader(handle, strict=True)
            required = ["code", "expiry", "max_uses"]
            if rows.fieldnames not in (required, required + ["discount_percent"]):
                raise ValueError("Expected code,expiry,max_uses,discount_percent headers")
            for row in rows:
                if set(row) != set(rows.fieldnames) or any(value is None for value in row.values()):
                    raise ValueError("Invalid promo row")
                code = row["code"].strip().casefold()
                expiry = row["expiry"].strip()
                if not re.fullmatch(r"[a-z0-9_-]{1,64}", code) or code in codes:
                    raise ValueError("Invalid or duplicate promo code")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expiry):
                    raise ValueError("Expiry must be YYYY-MM-DD")
                limit = int(row["max_uses"].strip())
                if limit < -1:
                    raise ValueError("max_uses must be -1 or a nonnegative integer")
                discount = int(row.get("discount_percent", "100").strip())
                if not 1 <= discount <= 100:
                    raise ValueError("discount_percent must be an integer from 1 to 100")
                codes[code] = (date.fromisoformat(expiry), limit, discount)
    except (OSError, ValueError, csv.Error, UnicodeError):
        logger.warning("Promo codes could not be loaded. Check the server's promo CSV.")
        raise PlanError("Promo codes are temporarily unavailable. Please try again later.") from None
    return codes


def promo_offer(raw_code, *, lock=False):
    code = raw_code.strip().casefold()
    if not code:
        return PromoOffer()
    configuration = read_promo_codes().get(code)
    if configuration is None:
        raise PlanError("That promo code is not valid. Check the code and try again.")
    expiry, limit, discount = configuration
    if timezone.localdate() > expiry:
        raise PlanError("That promo code has expired.")
    if lock:
        PromoUsage.objects.get_or_create(code=code)
        usage = PromoUsage.objects.select_for_update().get(pk=code)
    else:
        usage = PromoUsage.objects.filter(pk=code).first()
    used = usage.uses if usage else 0
    # Do not release merely because our clock says a checkout expired. Stripe's
    # paid/expired confirmation resolves holds, even if its webhook is delayed.
    held = Purchase.objects.filter(promo_code=code, status__in=["creating", "pending"]).count()
    if limit != -1 and used + held >= limit:
        raise PlanError("That promo code has no uses remaining. Some uses may be held by an unfinished checkout.")
    return PromoOffer(code, discount)


@transaction.atomic
def redeem_code(learner, section, raw_code):
    Learner.objects.select_for_update().get(pk=learner.pk)
    # Retrying a successful submission never consumes another use, even if the
    # code has since expired or been removed from the file.
    if owns_section(learner, section):
        return False
    if Purchase.objects.filter(learner=learner, section=section, status__in=["creating", "pending"]).exists():
        raise PlanError("Finish or cancel your open checkout for this section before redeeming another code.")
    offer = promo_offer(raw_code, lock=True)
    if offer.discount_percent != 100:
        raise PlanError("This code requires a payment. Continue to secure checkout to unlock this section.")
    usage = PromoUsage.objects.get(pk=offer.code)
    SectionAccess.objects.create(learner=learner, section=section, source="promo")
    usage.uses += 1
    usage.save(update_fields=["uses"])
    return True
