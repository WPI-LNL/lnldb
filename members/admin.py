"""Admin for trainings."""
from django.contrib import admin

from helpers.admin import VersionAdmin, cannot_open

from . import models


class TrainingTypeAdmin(VersionAdmin):
    """Training types: the only part of trainings that is edited in the admin day to day."""
    list_display = 'name', 'description', 'external', 'authorizes_above_stage'
    list_filter = 'external', 'authorizes_above_stage'
    search_fields = 'name', 'description'


def _reads_why(request):
    return request.user.has_perm('members.revoke_training') or request.user.has_perm('members.edit_trainee_notes')


class TraineeInline(admin.StackedInline):
    model = models.Trainee
    extra = 0
    autocomplete_fields = 'person', 'revoked_by'
    fields = 'person', 'expiration_date', 'revoked', 'revoked_by', 'revoked_on', 'revoked_reason', 'notes'

    def get_fields(self, request, obj=None):
        """Why it was revoked and the notes, only for whoever may do either (``Trainee.tells_why``)."""
        if _reads_why(request):
            return self.fields
        return [name for name in self.fields if name not in ('revoked_reason', 'notes')]

    def get_queryset(self, request):
        # Each trainee is headed by their name and the session's
        return super().get_queryset(request).select_related('person', 'revoked_by', 'training__training_type')


class TrainingAdmin(VersionAdmin):
    """Sessions, for repairs; the site's own pages are the normal way to record them. A recorded session's type changes
    only here."""
    copies = False
    inlines = TraineeInline,
    goes_back_with = 'trainees',
    list_display = 'training_type', 'date', 'trainer', 'people', 'expiration_date', 'recorded_by'
    list_filter = 'training_type', 'date'
    list_select_related = 'training_type', 'trainer', 'recorded_by'
    search_fields = ('training_type__name', 'trainer__first_name', 'trainer__last_name', 'trainees__person__first_name',
                     'trainees__person__last_name')
    autocomplete_fields = 'trainer',
    save_on_top = True
    readonly_fields = 'recorded_by', 'recorded_on'
    fields = 'recorded_by', 'recorded_on', 'training_type', 'date', 'trainer', 'expiration_date', 'notes'

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('trainees')

    @admin.display(description='People')
    def people(self, training):
        return len(training.trainees.all())

    def go_back(self, request, version):
        """The people go back with their session, so only someone who may read why and the notes puts one back."""
        if not _reads_why(request):
            raise cannot_open("It would change notes you may not read.")
        super().go_back(request, version)

    def save_model(self, request, obj, form, change):
        if obj.recorded_by_id is None:
            obj.recorded_by = request.user
        obj.save()


admin.site.register(models.TrainingType, TrainingTypeAdmin)
admin.site.register(models.Training, TrainingAdmin)
