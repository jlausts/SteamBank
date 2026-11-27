from django.contrib import admin
from django.contrib.staticfiles import finders
from django.http import FileResponse, Http404
from django.urls import path
from quiz import views


def static_file(request, path):
    # Serve only registered static assets, never the repository or SQLite file.
    filename = finders.find(path)
    if not filename:
        raise Http404
    return FileResponse(open(filename, "rb"))


urlpatterns = [
    path("", views.index),
    path("static/<path:path>", static_file),
    path("admin/", admin.site.urls),
    path("api/bootstrap/", views.bootstrap),
    path("api/progress/<str:class_id>/", views.progress),
    path("api/attempts/", views.start),
    path("api/attempts/<uuid:attempt_id>/", views.state),
    path("api/attempts/<uuid:attempt_id>/question/", views.question),
    path("api/attempts/<uuid:attempt_id>/answers/<int:position>/", views.answer),
    path("api/attempts/<uuid:attempt_id>/quit/", views.quit_attempt),
    path("api/attempts/<uuid:attempt_id>/results/", views.results),
]
