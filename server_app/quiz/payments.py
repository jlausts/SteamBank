"""Stripe-hosted one-time checkout. Only confirmed payments grant access."""
import logging
import uuid

import stripe
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import Learner, PromoUsage, Purchase, SectionAccess
from .plans import PlanError, owns_section, promo_offer

logger = logging.getLogger(__name__)
OPEN_STATUSES = ["creating", "pending"]


def payments_ready():
    return bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET)


def stripe_client():
    if not payments_ready():
        raise PlanError("Payments are not available yet. Please try again later, or use a code that covers the full price.")
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY, max_network_retries=1,
        http_client=stripe.RequestsClient(timeout=10))


def open_purchase(learner, section):
    return Purchase.objects.filter(learner=learner, section=section, status__in=OPEN_STATUSES).first()


@transaction.atomic
def reserve_purchase(learner, section, code, quoted_amount):
    if not payments_ready():
        raise PlanError("Payments are not available yet. Please try again later, or use a code that covers the full price.")
    Learner.objects.select_for_update().get(pk=learner.pk)
    if owns_section(learner, section):
        raise PlanError("You already have access to this section.")
    previous = open_purchase(learner, section)
    if previous:
        return previous
    offer = promo_offer(code, lock=True)
    if offer.amount_cents == 0:
        raise PlanError("Apply this code to unlock your section for free.")
    if str(offer.amount_cents) != str(quoted_amount):
        raise PlanError("The total has changed. Review the updated price before continuing.")
    purchase = Purchase.objects.create(learner=learner, section=section, amount_cents=offer.amount_cents,
        promo_code=offer.code, discount_percent=offer.discount_percent)
    return_url = settings.STEAMBANK_PUBLIC_URL + reverse("purchase_status", args=[purchase.pk])
    description = "Full section access. One-time purchase."
    if offer.discount_percent:
        description += f" {offer.discount_percent}% promo discount applied to the regular $30 CAD price."
    purchase.checkout_parameters = {
        "mode": "payment", "payment_method_types": ["card"],
        "adaptive_pricing": {"enabled": False},
        "line_items": [{"price_data": {"currency": "cad", "unit_amount": offer.amount_cents,
            "product_data": {"name": f"SteamBank · {section.bank.name} · {section.name}", "description": description}}, "quantity": 1}],
        "client_reference_id": str(purchase.pk), "metadata": {"purchase_id": str(purchase.pk)},
        "success_url": return_url, "cancel_url": return_url,
        "expires_at": int(timezone.now().timestamp()) + 3600,
    }
    purchase.save(update_fields=["checkout_parameters"])
    return purchase


def ensure_checkout(purchase):
    """Network calls happen outside write transactions; retries reuse the order."""
    purchase.refresh_from_db()
    if purchase.status not in OPEN_STATUSES:
        return purchase
    if purchase.stripe_session_id:
        return sync_purchase(purchase)
    # Record dispatch before the network call. After a lost response, even a later
    # credentials/validation error cannot prove the original session was absent.
    first_creation = Purchase.objects.filter(pk=purchase.pk, status="creating", stripe_session_id__isnull=True,
        creation_attempted=False).update(creation_attempted=True) == 1
    try:
        session = stripe_client().v1.checkout.sessions.create(purchase.checkout_parameters,
            options={"idempotency_key": f"steambank-section-{purchase.pk}"})
    except (stripe.InvalidRequestError, stripe.AuthenticationError, stripe.PermissionError):
        # Only a definitive rejection of the first dispatch can release a hold.
        # Retries may refer to an earlier session with a lost creation response.
        if first_creation:
            Purchase.objects.filter(pk=purchase.pk, status="creating", stripe_session_id__isnull=True).update(status="expired")
        logger.warning("Stripe rejected checkout creation; check payment configuration.")
        raise PlanError("Checkout could not be opened. Please try again later.") from None
    except stripe.StripeError:
        # A timeout may follow successful remote creation. Keep the reservation
        # and idempotency key; never create another chargeable session on retry.
        logger.warning("Stripe checkout creation was interrupted; the purchase can be retried.")
        raise PlanError("We could not confirm checkout. Please retry your existing checkout.") from None
    with transaction.atomic():
        current = Purchase.objects.select_for_update().get(pk=purchase.pk)
        if current.stripe_session_id and current.stripe_session_id != session.id:
            raise PlanError("Checkout could not be confirmed. Please try again later.")
        current.stripe_session_id = session.id
        current.checkout_url = session.url or ""
        if current.status == "creating":
            current.status = "pending"
        current.save(update_fields=["stripe_session_id", "checkout_url", "status"])
    return current


@transaction.atomic
def apply_stripe_session(session):
    """Only call with Stripe API responses or signature-verified webhook data."""
    if isinstance(session, stripe.StripeObject):
        session = session.to_dict()
    reference = session.get("client_reference_id")
    try:
        purchase_id = uuid.UUID(str(reference))
    except (ValueError, TypeError):
        return None  # An unrelated payment in the same Stripe account.
    purchase = Purchase.objects.filter(pk=purchase_id).first()
    if purchase is None:
        return None
    if purchase.learner_id:
        Learner.objects.select_for_update().filter(pk=purchase.learner_id).first()
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    if ((session.get("metadata") or {}).get("purchase_id") != str(purchase.pk)
            or not session.get("id") or session.get("mode") != "payment"
            or session.get("currency") != "cad" or session.get("amount_total") != purchase.amount_cents
            or (purchase.stripe_session_id and session["id"] != purchase.stripe_session_id)):
        logger.error("Stripe checkout did not match the recorded purchase %s.", purchase.pk)
        raise PlanError("The payment details could not be confirmed. Please contact support.")
    if purchase.status == "paid":
        return purchase  # Duplicate events and return-page requests are harmless.
    purchase.stripe_session_id = session["id"]
    if session.get("status") == "complete" and session.get("payment_status") == "paid":
        if purchase.promo_code:
            PromoUsage.objects.get_or_create(code=purchase.promo_code)
            usage = PromoUsage.objects.select_for_update().get(pk=purchase.promo_code)
            usage.uses += 1
            usage.save(update_fields=["uses"])
        if purchase.learner_id:
            SectionAccess.objects.get_or_create(learner_id=purchase.learner_id, section_id=purchase.section_id,
                defaults={"source": "stripe"})
        purchase.status = "paid"
        purchase.paid_at = timezone.now()
    elif session.get("status") == "expired":
        purchase.status = "expired"
    purchase.save(update_fields=["status", "stripe_session_id", "paid_at"])
    return purchase


def sync_purchase(purchase):
    if purchase.status not in OPEN_STATUSES or not purchase.stripe_session_id:
        return purchase
    try:
        session = stripe_client().v1.checkout.sessions.retrieve(purchase.stripe_session_id)
    except stripe.StripeError:
        raise PlanError("We could not check your payment yet. Please refresh in a moment.") from None
    return apply_stripe_session(session)


def cancel_purchase(purchase):
    purchase = ensure_checkout(purchase)
    if purchase.status not in OPEN_STATUSES:
        return purchase
    try:
        session = stripe_client().v1.checkout.sessions.expire(purchase.stripe_session_id)
    except stripe.InvalidRequestError:
        # It may have been paid while cancellation was in flight.
        return sync_purchase(purchase)
    except stripe.StripeError:
        raise PlanError("We could not cancel checkout yet. Please try again.") from None
    return apply_stripe_session(session)
