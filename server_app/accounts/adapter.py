from allauth.account.adapter import DefaultAccountAdapter
from django.contrib import messages


class AccountAdapter(DefaultAccountAdapter):
    def confirm_email(self, request, email_address):
        # Old replacement links must not add a second login address. Initial
        # signup verification still confirms the email stored on the user.
        if email_address.email.casefold() != email_address.user.email.casefold():
            messages.error(request, "Email changes are no longer available.")
            return False
        return super().confirm_email(request, email_address)
