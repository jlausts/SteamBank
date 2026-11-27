import uuid

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model


def verified_user(email=None, password="Steam-test-passphrase-726!"):
    identifier = uuid.uuid4().hex
    email = email or f"learner-{identifier}@example.com"
    user = get_user_model().objects.create_user(username=identifier, email=email, password=password)
    EmailAddress.objects.create(user=user, email=email, primary=True, verified=True)
    return user


def sign_in(client, user=None):
    user = user or verified_user()
    client.force_login(user)
    client.get("/")
    return user
