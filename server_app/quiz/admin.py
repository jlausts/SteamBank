from django.contrib import admin
from .models import Answer, Attempt, Learner, QuestionHistory


class HistoryAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Answer)
class AnswerAdmin(HistoryAdmin):
    list_display = ["id", "learner", "section", "chapter", "selected", "correct", "received_at"]
    list_filter = ["correct", "item__attempt__mode", "item__attempt__section"]
    search_fields = ["item__question__source_id", "item__attempt__learner__id"]
    list_select_related = ["item__attempt__learner", "item__attempt__section", "item__question__chapter"]

    def learner(self, obj):
        return obj.item.attempt.learner_id

    def section(self, obj):
        return obj.item.attempt.section_id

    def chapter(self, obj):
        return obj.item.question.chapter.name


@admin.register(Attempt)
class AttemptAdmin(HistoryAdmin):
    list_display = ["id", "learner_id", "section", "mode", "status", "created_at"]
    list_filter = ["mode", "status", "section"]


admin.site.register(Learner, HistoryAdmin)
admin.site.register(QuestionHistory, HistoryAdmin)
