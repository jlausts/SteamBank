from django.contrib import admin
from django.contrib.staticfiles import finders
from django.http import FileResponse, Http404
from django.urls import include, path
from allauth.account.decorators import secure_admin_login
from accounts import views as account_views
from quiz import views
from quiz import plan_views


def static_file(request, path):
    # Serve only registered static assets, never the repository or SQLite file.
    filename = finders.find(path)
    if not filename:
        raise Http404
    return FileResponse(open(filename, "rb"))


admin.site.login = secure_admin_login(admin.site.login)

urlpatterns = [
    path("", views.index),
    path("plans/<str:section_id>/checkout/", plan_views.checkout, name="section_checkout"),
    path("plans/purchases/<uuid:purchase_id>/", plan_views.purchase_status, name="purchase_status"),
    path("plans/purchases/<uuid:purchase_id>/resume/", plan_views.resume_payment, name="resume_payment"),
    path("plans/purchases/<uuid:purchase_id>/cancel/", plan_views.cancel_payment, name="cancel_payment"),
    path("payments/stripe/webhook/", plan_views.stripe_webhook, name="stripe_webhook"),
    path("accounts/", account_views.account_settings, name="account_settings"),
    # Keep old bookmarks working without exposing allauth's email-editing actions.
    path("accounts/email/", account_views.account_settings, name="account_email"),
    path("accounts/delete/", account_views.delete_account, name="account_delete"),
    path("accounts/", include("allauth.urls")),
    path("static/<path:path>", static_file),
    path("admin/", admin.site.urls),
    path("api/bootstrap/", views.bootstrap),
    path("api/progress/<str:class_id>/", views.progress),
    path("api/attempt-history/<str:class_id>/", views.history),
    path("api/attempts/", views.start),
    path("api/attempts/<uuid:attempt_id>/", views.state),
    path("api/attempts/<uuid:attempt_id>/question/", views.question),
    path("api/attempts/<uuid:attempt_id>/answers/<int:position>/", views.answer),
    path("api/attempts/<uuid:attempt_id>/quit/", views.quit_attempt),
    path("api/attempts/<uuid:attempt_id>/results/", views.results),
]
