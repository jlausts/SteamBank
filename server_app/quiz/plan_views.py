from urllib.parse import urlencode
from decimal import Decimal

import stripe
from allauth.account.decorators import verified_email_required
from allauth.core import ratelimit
from django import forms
from django.conf import settings
from django.contrib import messages
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.learners import learner_for_login
from .models import Purchase, Question, Section
from .plans import PlanError, PromoOffer, owns_section, promo_offer, redeem_code
from .payments import apply_stripe_session, cancel_purchase, ensure_checkout, open_purchase, payments_ready, reserve_purchase, sync_purchase


class PromoCodeForm(forms.Form):
    code = forms.CharField(label="Promo code (optional)", max_length=64, strip=True, required=False, widget=forms.TextInput(attrs={
        "autocomplete": "off", "autocapitalize": "none", "spellcheck": "false", "placeholder": "Enter your code",
    }))


def available_section(section_id):
    return get_object_or_404(Section.objects.select_related("bank").filter(chapters__questions__active=True).distinct(), pk=section_id)


def study_url(section):
    return "/?" + urlencode({"section": section.pk})


@require_http_methods(["GET", "POST"])
@never_cache
@verified_email_required
def checkout(request, section_id):
    learner = learner_for_login(request, request.user)
    section = available_section(section_id)
    owned = owns_section(learner, section)
    pending = open_purchase(learner, section)
    if pending and not owned:
        return redirect("purchase_status", purchase_id=pending.pk)
    form = PromoCodeForm(request.POST if request.method == "POST" else None)
    offer = PromoOffer()
    if request.method == "POST" and form.is_valid():
        limited = ratelimit.consume_or_429(request, action="plan_checkout", user=request.user)
        if limited:
            return limited
        try:
            if owned:
                return redirect("section_checkout", section_id=section.pk)
            code = form.cleaned_data["code"]
            action = request.POST.get("action", "apply")
            if action not in ("apply", "pay"):
                raise PlanError("Choose Apply code or Continue to payment.")
            if action == "apply" and not code:
                raise PlanError("Enter a promo code to apply it.")
            offer = promo_offer(code)
            if offer.discount_percent == 100:
                redeem_code(learner, section, code)
                messages.success(request, f"{section.name} is unlocked. You have full access; no payment was charged.")
                return redirect("section_checkout", section_id=section.pk)
            if action == "pay":
                purchase = reserve_purchase(learner, section, code, request.POST.get("quoted_amount"))
                try:
                    purchase = ensure_checkout(purchase)
                except PlanError as error:
                    messages.error(request, str(error))
                    return redirect("purchase_status", purchase_id=purchase.pk)
                if purchase.status == "pending" and purchase.checkout_url:
                    response = redirect(purchase.checkout_url)
                    response.status_code = 303
                    return response
                return redirect("purchase_status", purchase_id=purchase.pk)
        except PlanError as error:
            form.add_error("code", str(error))
    counts = Question.objects.filter(active=True, chapter__section=section).aggregate(
        question_count=Count("pk"), chapter_count=Count("chapter_id", distinct=True))
    if not section.bank.has_chapters:
        counts["chapter_count"] = 0
    section_name = section.name.removeprefix(section.pk).lstrip(" :–—-,")
    return render(request, "plans/checkout.html", {
        **counts,
        "section": section, "section_title": f"{section.pk}, {section_name}" if section_name else section.pk,
        "form": form, "owned": owned, "study_url": study_url(section),
        "offer": offer, "total": Decimal(offer.amount_cents) / 100,
        "payments_ready": payments_ready(),
    })


def owned_purchase(request, purchase_id):
    return get_object_or_404(Purchase.objects.select_related("section__bank", "learner"), pk=purchase_id, learner__user=request.user)


@require_GET
@never_cache
@verified_email_required
def purchase_status(request, purchase_id):
    purchase = owned_purchase(request, purchase_id)
    limited = ratelimit.consume_or_429(request, action="payment_status", user=request.user)
    if limited:
        return limited
    try:
        purchase = sync_purchase(purchase)
    except PlanError as error:
        messages.error(request, str(error))
    return render(request, "plans/payment_status.html", {
        "purchase": purchase, "section": purchase.section, "total": Decimal(purchase.amount_cents) / 100,
        "study_url": study_url(purchase.section),
    })


@require_POST
@never_cache
@verified_email_required
def resume_payment(request, purchase_id):
    purchase = owned_purchase(request, purchase_id)
    limited = ratelimit.consume_or_429(request, action="plan_checkout", user=request.user)
    if limited:
        return limited
    try:
        purchase = ensure_checkout(purchase)
        if purchase.status == "pending" and purchase.checkout_url:
            response = redirect(purchase.checkout_url)
            response.status_code = 303
            return response
    except PlanError as error:
        messages.error(request, str(error))
    return redirect("purchase_status", purchase_id=purchase.pk)


@require_POST
@never_cache
@verified_email_required
def cancel_payment(request, purchase_id):
    purchase = owned_purchase(request, purchase_id)
    limited = ratelimit.consume_or_429(request, action="plan_checkout", user=request.user)
    if limited:
        return limited
    try:
        purchase = cancel_purchase(purchase)
    except PlanError as error:
        messages.error(request, str(error))
    return redirect("purchase_status", purchase_id=purchase.pk)


@csrf_exempt
@require_POST
@never_cache
def stripe_webhook(request):
    if not settings.STRIPE_WEBHOOK_SECRET:
        return HttpResponse(status=503)
    payload = request.read(256 * 1024 + 1)
    if len(payload) > 256 * 1024:
        return HttpResponse(status=413)
    try:
        event = stripe.Webhook.construct_event(payload, request.headers.get("Stripe-Signature", ""), settings.STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponse(status=400)
    if event["type"] in ("checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.expired"):
        try:
            apply_stripe_session(event["data"]["object"])
        except PlanError:
            return HttpResponse(status=400)
    return HttpResponse(status=200)
