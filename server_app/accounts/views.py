from allauth.core import ratelimit
from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods

from quiz.models import Answer, Attempt, AttemptItem, Learner, QuestionHistory, SectionAccess
from .forms import DeleteAccountForm


@login_required
@require_GET
def account_settings(request):
    return render(request, "account/settings.html", {"section_count": SectionAccess.objects.filter(learner__user=request.user).count()})


@sensitive_post_parameters("password")
@login_required
@require_http_methods(["GET", "POST"])
def delete_account(request):
    if request.method == "POST":
        limited = ratelimit.consume_or_429(request, action="reauthenticate", user=request.user)
        if limited:
            return limited
        # Lock the user while checking their current password and deleting their
        # records. Any error rolls back the entire deletion, including answers.
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
            if user is None:
                logout(request)
                return redirect("account_login")
            form = DeleteAccountForm(request.POST, user=user)
            if form.is_valid():
                # These relations normally PROTECT study history. Only explicit
                # account deletion removes it, in dependency order.
                Answer.objects.filter(item__attempt__learner__user=user).delete()
                AttemptItem.objects.filter(attempt__learner__user=user).delete()
                Attempt.objects.filter(learner__user=user).delete()
                QuestionHistory.objects.filter(learner__user=user).delete()
                Learner.objects.filter(user=user).delete()
                user.delete()
        if not form.errors:
            logout(request)
            messages.success(request, "Your account and saved progress have been deleted.")
            return redirect("account_login")
    else:
        form = DeleteAccountForm(user=request.user)
    return render(request, "account/delete.html", {"form": form})
