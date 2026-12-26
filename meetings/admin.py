"""Admin for meetings, their types, each term's weekly meetings, notices and mailing lists."""
from django.contrib import admin

from helpers.admin import KeepsMixin, OldRecordAdmin, VersionAdmin

from . import models


class MAAdmin(OldRecordAdmin, VersionAdmin):
    """Meeting notices, to read: they are written and sent on the meeting's page."""
    list_display = ('added', 'uuid', 'email_to')
    list_select_related = ('email_to',)


class MeetingTypeAdmin(KeepsMixin, admin.ModelAdmin):
    """Kinds of meeting. One with a public name is shown on the club's website and in the welcome email; one on the
    public calendar has its meetings there."""
    list_display = ('name', 'public_name', 'public_order', 'public_calendar', 'notice_required', 'archived')
    list_editable = ('public_order', 'public_calendar', 'notice_required')
    instead = "Tick Archived instead, and it is no longer offered. If the membership settings name it, choose another there first."


class TermMeetingAdmin(VersionAdmin):
    """Each term's weekly meetings. The Secretary sets these on the Secretary page."""
    list_display = ('term', 'meeting_type', 'day', 'start', 'end', 'location')
    list_select_related = ('term', 'meeting_type', 'location')
    list_filter = ('meeting_type', 'term__year', 'term__term')


class CCAdmin(OldRecordAdmin):
    """Crew list notices, to read."""
    list_display = ('uuid',)


class MeetingAdmin(admin.ModelAdmin):
    """Meetings. Closed minutes are left out for whoever may not see them."""
    raw_id_fields = ('attendance',)  # a list of every account makes the page slow

    def has_delete_permission(self, request, obj=None):
        """One with closed minutes or closed files is deleted only by someone who may see them, as on its page."""
        return super().has_delete_permission(request, obj) and (
            obj is None or not obj.has_closed or request.user.has_perm('meetings.view_mtg_closed'))

    def get_exclude(self, request, obj=None):
        return () if request.user.has_perm('meetings.view_mtg_closed') else ('minutes_private',)

    def lookup_allowed(self, lookup, value, request):
        """Nor can they narrow the list by closed minutes."""
        return (not lookup.startswith('minutes_private') or request.user.has_perm('meetings.view_mtg_closed')) \
            and super().lookup_allowed(lookup, value, request)


class MtgAttachmentAdmin(admin.ModelAdmin):
    """Meetings' files. Closed ones are left out for whoever may not see them."""

    def get_queryset(self, request):
        files = super().get_queryset(request)
        return files if request.user.has_perm('meetings.view_mtg_closed') else files.filter(private=False)

    def save_model(self, request, obj, form, change):
        """A file added here is by whoever adds it."""
        if not change:
            obj.author = request.user
        super().save_model(request, obj, form, change)


admin.site.register(models.Meeting, MeetingAdmin)
admin.site.register(models.MeetingType, MeetingTypeAdmin)
admin.site.register(models.TermMeeting, TermMeetingAdmin)
admin.site.register(models.MeetingAnnounce, MAAdmin)


@admin.register(models.TargetEmailList)
class TargetEmailListAdmin(admin.ModelAdmin):
    """The mailing lists notices go to. The one ticked Default is where new ones start, and
    ticking another moves it there."""
    list_display = ('name', 'email', 'is_default')
    list_editable = ('is_default',)


admin.site.register(models.AnnounceSend, OldRecordAdmin)
admin.site.register(models.CCNoticeSend, CCAdmin)
admin.site.register(models.MtgAttachment, MtgAttachmentAdmin)
