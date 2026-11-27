from allauth.account.models import EmailAddress
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .learners import learner_for_login


@receiver(user_logged_in, dispatch_uid="steambank_link_learner")
def link_learner_on_login(sender, request, user, **kwargs):
    if EmailAddress.objects.filter(user=user, verified=True).exists():
        learner_for_login(request, user)
