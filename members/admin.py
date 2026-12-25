"""Admin for trainings."""
from django.contrib import admin

from . import models


class TrainingTypeAdmin(admin.ModelAdmin):
    """Training types: the only part of trainings that is edited in the admin day to day."""
    list_display = 'name', 'external', 'authorizes_above_stage'


class TraineeInline(admin.StackedInline):
    model = models.Trainee
    extra = 0
    raw_id_fields = 'person', 'revoked_by'  # a list of everyone for each trainee makes the page slow
    fields = 'person', 'expiration_date', 'revoked', 'revoked_by', 'revoked_on', 'revoked_reason', 'notes'

    def get_fields(self, request, obj=None):
        """Why it was revoked and the notes, only for whoever may do either (``Trainee.tells_why``)."""
        if request.user.has_perm('members.revoke_training') or request.user.has_perm('members.edit_trainee_notes'):
            return self.fields
        return [name for name in self.fields if name not in ('revoked_reason', 'notes')]

    def get_queryset(self, request):
        # Each trainee is headed by their name and the session's
        return super().get_queryset(request).select_related('person', 'training__training_type')


class TrainingAdmin(admin.ModelAdmin):
    """Sessions, for repairs; the site's own pages are the normal way to record them. A recorded session's type changes
    only here."""
    inlines = TraineeInline,
    raw_id_fields = 'trainer',
    list_select_related = 'training_type',  # a session is named after its type
    readonly_fields = 'recorded_by', 'recorded_on'
    fields = 'recorded_by', 'recorded_on', 'training_type', 'date', 'trainer', 'expiration_date', 'notes'

    def save_model(self, request, obj, form, change):
        if obj.recorded_by_id is None:
            obj.recorded_by = request.user
        obj.save()


admin.site.register(models.TrainingType, TrainingTypeAdmin)
admin.site.register(models.Training, TrainingAdmin)
