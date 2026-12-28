"""Admin for meetings, their types, each term's weekly meetings and mailing lists, and the log of notices. A meeting has
no versions to go back to: its page is on the site, and one would keep a copy of closed minutes."""
from django.contrib import admin

from helpers.admin import KEPT_FILES, KeepsMixin, OldRecordAdmin, VersionAdmin

from . import models


class MAAdmin(OldRecordAdmin):
    """Meeting notices, to read only: one is written, sent and canceled on its meeting's page. One added here would look
    sent and never go."""
    list_display = ('subject', 'meeting', 'email_to', 'added', 'send_at')
    list_filter = ('email_to', 'added')
    list_select_related = ('email_to', 'meeting__meeting_type')
    search_fields = ('subject', 'message', 'meeting__meeting_type__name')
    fields = ('subject', 'message', 'meeting', 'events', 'email_to', 'added', 'send_at')


class AnnounceSendAdmin(OldRecordAdmin):
    """Each time a meeting notice was sent, and whether it went."""
    list_display = ('sent_at', 'announce', 'meeting', 'sent_success')
    list_filter = ('sent_success', 'sent_at')
    list_select_related = ('announce__meeting__meeting_type',)
    search_fields = ('announce__subject',)
    fields = ('announce', 'meeting', 'sent_at', 'sent_success')

    @admin.display(description='Meeting')
    def meeting(self, send):
        return send.announce.meeting


class MeetingTypeAdmin(KeepsMixin, VersionAdmin):
    """Kinds of meeting. One with a public name is shown on the club's website and in the welcome email; one on the
    public calendar has its meetings there."""
    list_display = ('name', 'public_name', 'public_order', 'public_calendar', 'notice_hours', 'is_gbm', 'archived')
    list_editable = ('public_order', 'public_calendar', 'notice_hours', 'archived')
    instead = "Tick Archived instead, and it is no longer offered. If the membership settings name it, choose another " \
              "there first."
    list_filter = ('archived',)
    search_fields = ('name', 'public_name')


class TermMeetingAdmin(VersionAdmin):
    """Each term's weekly meetings. The Secretary sets these on the Secretary page."""
    list_display = ('term', 'meeting_type', 'day', 'start', 'end', 'location')
    list_filter = ('meeting_type', 'term__year', 'term__term')
    list_select_related = ('term', 'meeting_type', 'location')
    search_fields = ('meeting_type__name', 'location__name')


class CCAdmin(OldRecordAdmin):
    """Crew list notices, to read only, as meeting notices are."""
    list_display = ('meeting', 'email_to', 'sent_at', 'sent_success', 'send_at')
    list_filter = ('sent_success', 'email_to', 'sent_at')
    list_select_related = ('email_to', 'meeting__meeting_type')
    search_fields = ('addtl_message', 'meeting__meeting_type__name')
    fields = ('meeting', 'events', 'addtl_message', 'email_to', 'sent_at', 'sent_success', 'send_at')


class MeetingAdmin(admin.ModelAdmin):
    """Meetings. Closed minutes are left out for whoever may not see them."""
    list_display = ('datetime', 'meeting_type', 'location', 'duration')
    list_filter = ('meeting_type', 'datetime')
    # shortcut: a typed day is matched in UTC, so an evening meeting may be a day late; the date filter is exact
    search_fields = ('meeting_type__name', 'location__name', 'datetime')
    autocomplete_fields = raw_id_fields = ('attendance',)
    save_on_top = True
    fieldsets = (
        (None, {'fields': ('meeting_type', 'datetime', 'duration', 'location')}),
        ('Agenda and minutes', {'fields': ('agenda', 'minutes', 'minutes_private')}),
        ('Who came', {'fields': ('attendance',)}),
    )

    def get_queryset(self, request):
        # Named by its type, here and in the lists other forms pick one from
        return super().get_queryset(request).select_related('meeting_type', 'location')

    def get_autocomplete_fields(self, request):
        """Typing a name asks the list of people, which a committee leader may not see: they type numbers."""
        return self.autocomplete_fields if request.user.has_perm('accounts.view_user') else ()

    def get_deleted_objects(self, objs, request):
        # Its notices and their log go with a meeting, as on its own page, though none is deleted alone here.
        deleted, counts, needed, protected = super().get_deleted_objects(objs, request)
        logs = {model._meta.verbose_name for model in (models.MeetingAnnounce, models.AnnounceSend, models.CCNoticeSend)}
        return deleted, counts, {name for name in needed if name not in logs}, protected

    def has_delete_permission(self, request, obj=None):
        """One with closed minutes or closed files is deleted only by someone who may see them, as on its page."""
        return super().has_delete_permission(request, obj) and (
            obj is None or not obj.has_closed or request.user.has_perm('meetings.view_mtg_closed'))

    def get_fieldsets(self, request, obj=None):
        closed = request.user.has_perm('meetings.view_mtg_closed')
        return [(name, {**options, 'fields': [field for field in options['fields'] if closed or field != 'minutes_private']})
                for name, options in self.fieldsets]

    def lookup_allowed(self, lookup, value, request):
        """Nor can they narrow the list by closed minutes."""
        return (not lookup.startswith('minutes_private') or request.user.has_perm('meetings.view_mtg_closed')) \
            and super().lookup_allowed(lookup, value, request)


class MtgAttachmentAdmin(admin.ModelAdmin):
    """Meetings' files. Closed ones are left out for whoever may not see them."""
    formfield_overrides = KEPT_FILES
    list_display = ('name', 'meeting', 'private', 'author', 'created')
    list_filter = ('private', 'created')
    list_select_related = ('meeting__meeting_type', 'author')
    search_fields = ('name', 'original_name', 'meeting__meeting_type__name', 'author__first_name', 'author__last_name')
    autocomplete_fields = ('meeting',)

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
class TargetEmailListAdmin(VersionAdmin):
    """The mailing lists notices go to. The one ticked Default is where new ones start, and
    ticking another moves it there."""
    list_display = ('name', 'email', 'is_default')
    list_editable = ('is_default',)
    search_fields = ('name', 'email')


admin.site.register(models.AnnounceSend, AnnounceSendAdmin)
admin.site.register(models.CCNoticeSend, CCAdmin)
admin.site.register(models.MtgAttachment, MtgAttachmentAdmin)
