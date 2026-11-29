import hashlib
import hmac
import json
import time
import uuid
from unittest.mock import patch

import stripe
from django.test import Client, override_settings

from quiz.models import Learner, PromoUsage, Purchase, SectionAccess
from quiz.payments import ensure_checkout, reserve_purchase
from quiz.plans import PlanError, promo_offer, redeem_code
from .helpers import sign_in
from .test_plans import PlanFixtures


@override_settings(STRIPE_SECRET_KEY="sk_test_fixture", STRIPE_WEBHOOK_SECRET="whsec_fixture", STEAMBANK_PUBLIC_URL="https://study.example.ca")
class PaymentTests(PlanFixtures):
    def setUp(self):
        super().setUp()
        self.csv.write_text("code,expiry,max_uses,discount_percent\nfree,2026-11-30,-1,100\nhalf,2026-11-30,1,50\n")
        client = patch("quiz.payments.stripe_client")
        self.stripe = client.start().return_value.v1.checkout.sessions
        self.addCleanup(client.stop)
        self.sessions = {}

        def create(parameters, options):
            session = stripe.checkout.Session.construct_from({
                "id": "cs_test_" + parameters["client_reference_id"], "object": "checkout.session",
                "mode": "payment", "status": "open", "payment_status": "unpaid", "currency": "cad",
                "amount_total": parameters["line_items"][0]["price_data"]["unit_amount"],
                "client_reference_id": parameters["client_reference_id"], "metadata": parameters["metadata"],
                "url": "https://checkout.stripe.com/c/pay/test-fixture",
            }, None)
            self.sessions[session.id] = session
            return session

        self.stripe.create.side_effect = create
        self.stripe.retrieve.side_effect = lambda session_id: self.sessions[session_id]

    def pay(self, code="", amount="3000"):
        return self.post_form("/plans/3A1/checkout/", {"action": "pay", "code": code, "quoted_amount": amount})

    def webhook(self, session, kind="checkout.session.completed", *, valid=True):
        session = session.to_dict() if isinstance(session, stripe.StripeObject) else session
        data = json.dumps({"id": "evt_" + uuid.uuid4().hex, "object": "event", "type": kind, "data": {"object": session}})
        stamp = str(int(time.time()))
        digest = hmac.new(b"whsec_fixture" if valid else b"wrong", f"{stamp}.{data}".encode(), hashlib.sha256).hexdigest()
        return Client(enforce_csrf_checks=True).post("/payments/stripe/webhook/", data, content_type="application/json",
            HTTP_STRIPE_SIGNATURE=f"t={stamp},v1={digest}")

    def paid_session(self, purchase):
        session = self.sessions[purchase.stripe_session_id]
        session["status"], session["payment_status"] = "complete", "paid"
        return session

    def test_full_price_checkout_uses_server_amount_and_card_wallets(self):
        response = self.pay(amount="1")
        self.assertContains(response, "total has changed")
        self.assertFalse(Purchase.objects.exists())
        response = self.pay()
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.url.startswith("https://checkout.stripe.com/"))
        purchase = Purchase.objects.get()
        params = self.stripe.create.call_args.args[0]
        self.assertEqual(params["line_items"][0]["price_data"]["unit_amount"], 3000)
        self.assertEqual(params["line_items"][0]["price_data"]["currency"], "cad")
        self.assertEqual(params["payment_method_types"], ["card"])
        self.assertEqual(params["mode"], "payment")
        self.assertEqual(params["adaptive_pricing"], {"enabled": False})
        self.assertEqual(params["success_url"], f"https://study.example.ca/plans/purchases/{purchase.pk}/")
        self.assertIn(str(purchase.pk), self.stripe.create.call_args.kwargs["options"]["idempotency_key"])
        self.assertFalse(SectionAccess.objects.exists())

    def test_half_discount_requires_payment_and_webhook_unlocks_exactly_once(self):
        preview = self.post_form("/plans/3A1/checkout/", {"code": "half", "action": "apply"})
        self.assertContains(preview, "$15.00 CAD")
        self.assertContains(preview, "50% discount applied")
        self.assertFalse(SectionAccess.objects.exists())
        self.assertFalse(Purchase.objects.exists())
        with self.assertRaisesMessage(PlanError, "requires a payment"):
            redeem_code(self.learner, self.section, "half")
        self.assertEqual(self.pay("half", "1500").status_code, 303)
        purchase = Purchase.objects.get()
        self.assertEqual((purchase.amount_cents, purchase.discount_percent), (1500, 50))
        self.assertEqual(PromoUsage.objects.get(pk="half").uses, 0)
        session = self.sessions[purchase.stripe_session_id]
        session["status"] = "complete"
        self.assertEqual(self.webhook(session).status_code, 200)  # unpaid is not access
        self.assertFalse(SectionAccess.objects.exists())
        session = self.paid_session(purchase)
        self.assertEqual(self.webhook(session).status_code, 200)
        self.assertEqual(self.webhook(session).status_code, 200)
        self.assertEqual(SectionAccess.objects.get().source, "stripe")
        self.assertEqual(PromoUsage.objects.get(pk="half").uses, 1)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "paid")
        # A delayed old event cannot undo successful fulfillment.
        session["status"], session["payment_status"] = "expired", "unpaid"
        self.assertEqual(self.webhook(session, "checkout.session.expired").status_code, 200)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "paid")

    def test_free_code_never_calls_stripe_and_missing_configuration_fails_closed(self):
        with self.settings(STRIPE_SECRET_KEY="", STRIPE_WEBHOOK_SECRET=""):
            self.assertContains(self.pay("half", "1500"), "Payments are not available yet")
            self.assertFalse(Purchase.objects.exists())
            self.assertFalse(SectionAccess.objects.exists())
            self.assertEqual(self.post_form("/plans/3A1/checkout/", {"code": "free"}).status_code, 302)
            self.assertTrue(SectionAccess.objects.exists())
        self.stripe.create.assert_not_called()

    def test_invalid_signature_amount_currency_and_order_cannot_grant_access(self):
        self.pay()
        purchase = Purchase.objects.get()
        session = self.paid_session(purchase)
        self.assertEqual(self.webhook(session, valid=False).status_code, 400)
        for changes in ({"amount_total": 1}, {"currency": "usd"}, {"id": "cs_other"}, {"metadata": {"purchase_id": "wrong"}}, {"mode": "subscription"}):
            with self.subTest(changes=changes):
                self.assertEqual(self.webhook({**session.to_dict(), **changes}).status_code, 400)
                self.assertFalse(SectionAccess.objects.exists())
        self.assertEqual(self.webhook({**session.to_dict(), "client_reference_id": str(uuid.uuid4())}).status_code, 200)
        self.assertFalse(SectionAccess.objects.exists())

    def test_returns_are_account_scoped_and_ignore_success_query_parameters(self):
        self.pay()
        purchase = Purchase.objects.get()
        path = f"/plans/purchases/{purchase.pk}/"
        self.assertContains(self.client.get(path + "?paid=true&amount=0"), "Payment hasn’t been confirmed")
        self.assertFalse(SectionAccess.objects.exists())
        other = Client()
        sign_in(other)
        self.assertEqual(other.get(path).status_code, 404)
        self.assertEqual(other.post(path + "resume/").status_code, 404)
        self.assertEqual(other.post(path + "cancel/").status_code, 404)
        self.paid_session(purchase)
        self.assertContains(self.client.get(path), "Your section is unlocked")
        self.assertEqual(SectionAccess.objects.count(), 1)

    def test_reserved_discount_cannot_oversubscribe_and_cancel_releases_it(self):
        self.pay("half", "1500")
        purchase = Purchase.objects.get()
        other = Learner.objects.get(user=sign_in(Client()))
        with self.assertRaisesMessage(PlanError, "no uses remaining"):
            reserve_purchase(other, self.section, "half", "1500")
        # Returning/back does not release a still-payable Stripe session.
        self.client.get(f"/plans/purchases/{purchase.pk}/")
        with self.assertRaises(PlanError):
            promo_offer("half")
        self.stripe.expire.side_effect = lambda session_id: {**self.sessions[session_id].to_dict(), "status": "expired"}
        response = self.post_form(f"/plans/purchases/{purchase.pk}/cancel/")
        self.assertEqual(response.status_code, 302)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "expired")
        self.assertEqual(PromoUsage.objects.get(pk="half").uses, 0)
        self.assertEqual(reserve_purchase(other, self.section, "half", "1500").amount_cents, 1500)

    def test_expired_session_event_releases_hold_without_consuming_use(self):
        self.pay("half", "1500")
        purchase = Purchase.objects.get()
        session = {**self.sessions[purchase.stripe_session_id].to_dict(), "status": "expired"}
        self.assertEqual(self.webhook(session, "checkout.session.expired").status_code, 200)
        self.assertEqual(promo_offer("half").discount_percent, 50)
        self.assertEqual(PromoUsage.objects.get(pk="half").uses, 0)

    def test_checkout_retries_reuse_reservation_and_block_second_code(self):
        self.pay("half", "1500")
        purchase = Purchase.objects.get()
        self.assertEqual(self.pay("half", "1500").status_code, 302)
        self.assertEqual(Purchase.objects.count(), 1)
        self.stripe.create.assert_called_once()
        with self.assertRaisesMessage(PlanError, "open checkout"):
            redeem_code(self.learner, self.section, "free")
        self.assertEqual(self.post_form(f"/plans/purchases/{purchase.pk}/resume/").status_code, 303)
        self.stripe.create.assert_called_once()

    def test_network_failure_keeps_idempotency_key_and_validated_price_snapshot(self):
        purchase = reserve_purchase(self.learner, self.section, "half", "1500")
        create = self.stripe.create.side_effect
        self.stripe.create.side_effect = stripe.APIConnectionError("test interruption")
        with self.assertRaises(PlanError):
            ensure_checkout(purchase)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "creating")
        self.csv.write_text("code,expiry,max_uses,discount_percent\nhalf,2020-01-01,0,10\n")
        self.stripe.create.side_effect = create
        ensure_checkout(purchase)
        calls = self.stripe.create.call_args_list
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[1].args[0]["line_items"][0]["price_data"]["unit_amount"], 1500)

    def test_signed_completion_can_recover_a_lost_creation_response(self):
        purchase = reserve_purchase(self.learner, self.section, "half", "1500")
        session = {"id": "cs_lost", "object": "checkout.session", "mode": "payment", "currency": "cad",
            "amount_total": 1500, "client_reference_id": str(purchase.pk), "metadata": {"purchase_id": str(purchase.pk)},
            "status": "complete", "payment_status": "paid"}
        self.assertEqual(self.webhook(session).status_code, 200)
        purchase.refresh_from_db()
        self.assertEqual((purchase.status, purchase.stripe_session_id), ("paid", "cs_lost"))
        self.assertEqual(PromoUsage.objects.get(pk="half").uses, 1)

    def test_rejected_retry_after_lost_response_keeps_the_promo_hold(self):
        purchase = reserve_purchase(self.learner, self.section, "half", "1500")
        self.stripe.create.side_effect = stripe.APIConnectionError("response lost")
        with self.assertRaises(PlanError):
            ensure_checkout(purchase)
        self.stripe.create.side_effect = stripe.AuthenticationError("credentials changed")
        with self.assertRaises(PlanError):
            ensure_checkout(purchase)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "creating")
        with self.assertRaises(PlanError):
            promo_offer("half")

    def test_definitively_rejected_first_creation_releases_the_promo_hold(self):
        purchase = reserve_purchase(self.learner, self.section, "half", "1500")
        self.stripe.create.side_effect = stripe.AuthenticationError("invalid test credentials")
        with self.assertRaises(PlanError):
            ensure_checkout(purchase)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "expired")
        self.assertEqual(promo_offer("half").discount_percent, 50)

    def test_confirmed_payment_after_account_deletion_does_not_recreate_account(self):
        self.pay("half", "1500")
        purchase = Purchase.objects.get()
        session = self.paid_session(purchase)
        self.learner.delete()
        self.assertEqual(self.webhook(session).status_code, 200)
        purchase.refresh_from_db()
        self.assertIsNone(purchase.learner_id)
        self.assertEqual(purchase.status, "paid")
        self.assertFalse(SectionAccess.objects.exists())
        self.assertEqual(PromoUsage.objects.get(pk="half").uses, 1)

    def test_discount_column_validation_and_quote_changes(self):
        self.assertContains(self.pay("half", "3000"), "total has changed")
        self.assertFalse(Purchase.objects.exists())
        for discount in ("101", "0", "-1", "50.5", "oops"):
            self.csv.write_text(f"code,expiry,max_uses,discount_percent\nhalf,2026-11-30,-1,{discount}\n")
            with self.assertRaises(PlanError):
                promo_offer("half")
