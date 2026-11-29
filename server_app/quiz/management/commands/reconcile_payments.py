from django.core.management.base import BaseCommand, CommandError

from quiz.models import Purchase
from quiz.payments import OPEN_STATUSES, ensure_checkout, payments_ready, sync_purchase
from quiz.plans import PlanError


class Command(BaseCommand):
    help = "Recheck unfinished Stripe checkouts after an outage; confirm payments or release expired promo holds."

    def handle(self, *args, **options):
        if not payments_ready():
            raise CommandError("Configure STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET first.")
        for purchase in Purchase.objects.filter(status__in=OPEN_STATUSES).iterator():
            try:
                # Retrying an uncertain creation uses its original idempotency key
                # and parameters; it never authorizes or submits a payment.
                result = sync_purchase(purchase) if purchase.stripe_session_id else ensure_checkout(purchase)
                self.stdout.write(f"{purchase.pk}: {result.status}")
            except PlanError as error:
                self.stderr.write(f"{purchase.pk}: {error}")
