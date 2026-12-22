"""Admin for trainings."""
from django.contrib import admin

from . import models


class TrainingTypeAdmin(admin.ModelAdmin):
    """Training types: the only part of trainings that is edited in the admin day to day."""
    list_display = 'name', 'external', 'authorizes_above_stage'


class TraineeInline(admin.StackedInline):
    model = models.Trainee
    extra = 0
    fields = 'person', 'expiration_date', 'revoked', 'revoked_by', 'revoked_on', 'revoked_reason', 'notes'


class TrainingAdmin(admin.ModelAdmin):
    """Sessions, for repairs; the site's own pages are the normal way to record them."""
    inlines = TraineeInline,
    readonly_fields = 'recorded_by', 'recorded_on'
    fields = 'recorded_by', 'recorded_on', 'training_type', 'date', 'trainer', 'expiration_date', 'notes'

    def get_readonly_fields(self, request, obj=None):
        if obj:  # a session's type can't change once recorded
            return self.readonly_fields + ('training_type',)
        return self.readonly_fields

    def save_model(self, request, obj, form, change):
        if obj.recorded_by_id is None:
            obj.recorded_by = request.user
        obj.save()


admin.site.register(models.TrainingType, TrainingTypeAdmin)
admin.site.register(models.Training, TrainingAdmin)
