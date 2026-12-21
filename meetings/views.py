"""Meetings: the list, the meeting page, new and edit (with repeats), attendance, attachments, meeting notices and
crew lists, and calendar invites to subscribers. ``docs/reference/meetings.rst`` explains the rules."""
import datetime
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.contrib.auth import get_user_model
from django.db.models import Prefetch, Q
from django.db.models.aggregates import Count
from django.views.decorators.http import require_POST
from django.views.generic.edit import DeleteView
from django.http import HttpResponseRedirect, HttpResponse
from django.http.response import Http404
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.conf import settings
from email.mime.base import MIMEBase
from email.encoders import encode_base64

from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from data.templatetags.lnldb_tags import day
from data.views import serve_file
from emails.generators import DefaultLNLEmailGenerator
from events.models import BaseEvent, with_2012
from events.visibility import visible_to
from events.cal import generate_ics, EventAttendee
from accounts.models import UserPreferences

from .forms import (AnnounceCCSendForm, AnnounceSendForm, MeetingAdditionForm,
                    MtgAttachmentEditForm, meeting_defaults)
from . import notices
from .models import CCNoticeSend, Meeting, MeetingAnnounce, MtgAttachment, _clock

logger = logging.getLogger(__name__)


def _back_to(meeting):
    """The way back from a form about a meeting: its page, by the name the page has."""
    return {'back_url': reverse('meetings:detail', args=[meeting.pk]),
            'back_label': "%s meeting, %s" % (meeting.meeting_type.name, day(meeting.datetime))}


@login_required
def download_att(request, mtg_id, att_id):
    """Download a meeting's attachment."""
    mtg = get_object_or_404(Meeting, pk=mtg_id)
    if not request.user.has_perm('meetings.view_mtg', mtg):
        raise PermissionDenied
    att = get_object_or_404(MtgAttachment, pk=att_id)
    if not att.meeting or att.meeting.pk != mtg.pk:
        raise PermissionDenied
    elif att.private and not request.user.has_perm('meetings.view_mtg_closed', mtg):
        raise PermissionDenied
    return serve_file(request, att.file, forced_name=att.file_name)


@login_required
@require_POST
def rm_att(request, mtg_id, att_id):
    """Remove an attachment from a meeting, and delete its file."""
    mtg = get_object_or_404(Meeting, pk=mtg_id)
    if not request.user.has_perm('meetings.edit_mtg', mtg):
        raise PermissionDenied
    att = get_object_or_404(MtgAttachment, pk=att_id)
    if not att.meeting or att.meeting.pk != mtg.pk:
        raise PermissionDenied
    att.delete()
    return HttpResponseRedirect(reverse('meetings:detail', args=(mtg.pk,)))


@login_required
def modify_att(request, mtg_id, att_id):
    """Edit a meeting's attachment."""
    context = {}
    mtg_perms = ('meetings.edit_mtg',)
    att_perms = []
    context['msg'] = "Update attachment"
    mtg = get_object_or_404(Meeting, pk=mtg_id)
    att = get_object_or_404(MtgAttachment, pk=att_id)
    if not (request.user.has_perms(mtg_perms, mtg) and
            request.user.has_perms(att_perms, att) and
            att.meeting and
            att.meeting.pk == mtg.pk):
        raise PermissionDenied

    if request.method == 'POST':
        form = MtgAttachmentEditForm(instance=att, data=request.POST, files=request.FILES)
        if form.is_valid():
            form.save()
            url = reverse('meetings:detail', args=(mtg_id,)) + "#attachments"
            return HttpResponseRedirect(url)
    else:
        form = MtgAttachmentEditForm(instance=att)
    context['form'] = form
    context.update(_back_to(mtg))
    return render(request, 'form_crispy.html', context)


@login_required
def viewattendance(request, mtg_id):
    """ View event details """
    context = {}
    perms = ('meetings.view_mtg_attendance',)
    try:
        m = Meeting.objects.select_related('meeting_type', 'location').prefetch_related(
            Prefetch('attendance', get_user_model().objects.order_by('first_name', 'last_name')
                     .prefetch_related('groups'))).get(pk=mtg_id)
    except Meeting.DoesNotExist:
        raise Http404(0)
    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, m)):
        raise PermissionDenied
    context['m'] = m
    # How much of the active membership came (#1006): "Active" is the group as it stands today.
    attendees = list(m.attendance.all())
    context['attendees'] = attendees
    context['active_present'] = sum(1 for a in attendees if any(g.name == 'Active' for g in a.groups.all()))
    context['active_total'] = get_user_model().objects.filter(groups__name='Active').distinct().count()
    files = m.attachments.all()
    context['files'] = files if request.user.has_perm('meetings.view_mtg_closed', m) else files.filter(private=False)

    now = m.datetime
    yest = now + datetime.timedelta(days=-1)
    morethanaweek = now + datetime.timedelta(days=7, hours=12)

    lessthantwoweeks = morethanaweek + datetime.timedelta(days=7)

    # The events tab may only name events the reader could otherwise see (#732).
    visible = with_2012(visible_to(request.user, BaseEvent.objects.filter(
        datetime_start__gte=yest, datetime_start__lte=lessthantwoweeks)).prefetch_related(
        'occurrences', 'positions__areas__category', 'positions__person', 'serviceinstance_set__service__category')
        .order_by('datetime_start', 'pk'))
    context['events'] = [event for event in visible if event.datetime_start <= morethanaweek]
    context['future'] = [event for event in visible if event.datetime_start >= morethanaweek]
    return render(request, 'meeting_view.html', context)


@login_required
def editattendance(request, mtg_id):
    """ Update event details """
    context = {}
    perms = ('meetings.edit_mtg',)
    m = get_object_or_404(Meeting.objects.prefetch_related('attendance__groups'), pk=mtg_id)
    context['msg'] = "Edit meeting"

    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, m)):
        raise PermissionDenied
    if request.method == 'POST':
        form = MeetingAdditionForm(data=request.POST, files=request.FILES, instance=m, request_user=request.user)
        if form.is_valid():
            for each in form.cleaned_data.get('attachments', []):
                MtgAttachment.objects.create(file=each, name=each.name, author=request.user, meeting=m, private=False)
            for each in form.cleaned_data.get('attachments_private', []):
                MtgAttachment.objects.create(file=each, name=each.name, author=request.user, meeting=m, private=True)
            m = form.save()
            # Attendees' calendars need to know when the meeting moved, in time or place.
            if set(form.changed_data) & {'location', 'date', 'start', 'end'} and send_invites([m], is_update=True):
                messages.warning(request, "The meeting is saved, but the updated calendar invites could not be sent.")
            if set(form.changed_data) & {'location', 'date', 'start'}:
                notices.warn_if_waiting(request, [m])
            url = reverse('meetings:detail', args=(m.id,)) + "#attendance"
            return HttpResponseRedirect(url)
    else:
        form = MeetingAdditionForm(instance=m, request_user=request.user)
    context['form'] = form
    context['meeting'] = m
    context['back_url'] = reverse('meetings:detail', args=(m.id,))
    return render(request, 'meeting_form.html', context)


@login_required
@permission_required('meetings.list_mtgs', raise_exception=True)
def listattendance(request, page=1):
    """ List all meetings: every upcoming one, then past ones ten to a page """
    context = {}
    mtgs = Meeting.objects.select_related('meeting_type', 'location').defer('agenda', 'minutes', 'minutes_private')
    past_mtgs = mtgs.filter(datetime__lte=timezone.now()).order_by('-datetime')
    context['future'] = mtgs.filter(datetime__gte=timezone.now()).order_by('datetime')

    # ?page= (the shared pager), or the older /page/N/ address.
    past = context['past'] = Paginator(past_mtgs, 10).get_page(request.GET.get('page') or page)
    # Attendance is counted for the ten meetings shown, not for every meeting there has been.
    counts = Meeting.objects.filter(pk__in=[m.pk for m in past]).annotate(
        attendees=Count('attendance', distinct=True),
        active=Count('attendance', filter=Q(attendance__groups__name='Active'), distinct=True)).in_bulk()
    for m in past:
        m.num_attendees, m.num_active = counts[m.pk].attendees, counts[m.pk].active
    return render(request, 'meeting_list.html', context)


@login_required
@permission_required('meetings.create_mtg', raise_exception=True)
def newattendance(request):
    """
    Create a meeting, or a run of them: with Repeat, one meeting per date from
    the first to "until", less any dates unticked on the page (#994). Each gets
    its own calendar invite.

    Once the meetings are saved, the page always goes on to them: an invite
    that can't be sent is a warning, not an error page that invites a second
    submit. A meeting of the same type already at one of the times (a submit
    sent twice) is refused, unless Add anyway is ticked.
    """
    context = {}
    if request.method == 'POST':
        form = MeetingAdditionForm(request.user, request.POST, request.FILES)
        if form.is_valid():
            start = form.cleaned_data['start']
            times = [timezone.make_aware(datetime.datetime.combine(day, start))
                     for day in [form.cleaned_data['date']] + form.extra_dates(request.POST)]
            clashes = list(Meeting.objects.filter(meeting_type=form.cleaned_data['meeting_type'],
                                                  datetime__in=times).order_by('datetime'))
            if clashes and not request.POST.get('add_anyway'):
                form.add_error(None, _clash_message(form.cleaned_data['meeting_type'], clashes))
                context['clashes'] = clashes
            else:
                with transaction.atomic():
                    first = form.save()
                    made = [first]
                    for when in times[1:]:
                        made.append(Meeting.objects.create(
                            meeting_type=first.meeting_type, location=first.location, agenda=first.agenda,
                            datetime=when, duration=first.duration))
                failed = send_invites(made)
                if failed:
                    messages.warning(request, invite_failure_message(made, failed))
                if len(made) > 1:
                    messages.success(request, "Added %d %s meetings, %s to %s." % (
                        len(made), first.meeting_type, _day(made[0].datetime), _day(made[-1].datetime)))
                    return HttpResponseRedirect(reverse('meetings:list'))
                return HttpResponseRedirect(reverse('meetings:detail', args=(first.id,)))
        # The dates the repeat listed and which of them were ticked, so the page can tick the same ones again.
        context['repeat_ticked'] = request.POST.getlist('also_on') if request.POST.get('dates_listed') else None
    else:
        initial = {}
        if request.GET.get('type'):
            initial['meeting_type'] = request.GET['type']
        form = MeetingAdditionForm(request.user, initial=initial)
    context['form'] = form
    context['msg'] = "New meeting"
    context['defaults'] = meeting_defaults()
    context['back_url'] = reverse('meetings:list')
    return render(request, 'meeting_form.html', context)


def _day(dt):
    local = timezone.localtime(dt)
    return '%s %d' % (local.strftime('%b'), local.day)


def _days(meetings):
    """ "Jan 5", "Jan 5 and Jan 12", "Jan 5, Jan 12 and Jan 19". """
    days = [_day(m.datetime) for m in meetings]
    return days[0] if len(days) == 1 else '%s and %s' % (', '.join(days[:-1]), days[-1])


def _clash_message(kind, clashes):
    when = date_format(timezone.localtime(clashes[0].datetime), 'TIME_FORMAT')
    if len(clashes) == 1:
        return ("There's already a %s meeting at %s on %s, so it may have been added already. Leave that date "
                "out, or tick Add anyway." % (kind, when, _days(clashes)))
    return ("There are already %s meetings at %s on %s, so they may have been added already. Leave those dates "
            "out, or tick Add anyway." % (kind, when, _days(clashes)))


def invite_failure_message(made, failed):
    saved = "The meeting is saved, so don't add it again." if len(made) == 1 else \
        "All %d meetings are saved, so don't add them again." % len(made)
    return "The calendar invites for %s could not be sent. %s" % (_days(failed), saved)


class DeleteMeeting(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Delete a meeting """
    model = Meeting
    template_name = "form_delete_cbv.html"
    msg = "Delete this meeting?"
    perms = 'meetings.edit_mtg'
    pk_url_kwarg = "mtg_id"

    def get_success_url(self):
        return reverse("meetings:list")

    def get_context_data(self, **kwargs):
        context = super(DeleteMeeting, self).get_context_data(**kwargs)
        # Named as its own page is ("General meeting, Sun, Dec 7, 2026"), not by Meeting.__str__'s ISO date.
        context['label'] = _back_to(self.object)['back_label']
        return context

    def form_valid(self, form):
        # DeleteView confirms through a form, so the cancellation goes out here, just
        # before the meeting is deleted (#1010: delete() is no longer called).
        if send_invites([self.object], is_cancellation=True):
            messages.warning(self.request, 'The meeting is deleted, but the cancellations could not be sent. Tell '
                                           'whoever had it in their calendar.')
        return super(DeleteMeeting, self).form_valid(form)


def _may_send_notices(request, meeting):
    perms = ('meetings.send_mtg_notice',)
    if not (request.user.has_perms(perms) or request.user.has_perms(perms, meeting)):
        raise PermissionDenied


def _notice_page(request, mtg_id, notice_id, model, form_class, send, title):
    """Write a notice and send it now or schedule it; or, with ``notice_id``, change or send one still waiting."""
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    _may_send_notices(request, meeting)
    notice = get_object_or_404(model, pk=notice_id, meeting=meeting, send_at__isnull=False) if notice_id else None
    if request.method == 'POST':
        form = form_class(meeting, request.POST, instance=notice)
        if form.is_valid():
            notice = form.save()
            when = notice.send_at or timezone.now()
            if notice.send_at:
                local = timezone.localtime(when)
                messages.success(request, "Scheduled for %s at %s." % (date_format(local, 'l, F j'), _clock(local)))
            else:
                send(notice)
            if notices.is_late(meeting, when):
                messages.warning(request, "This goes out less than 24 hours before the meeting. The bylaws ask for "
                                          "a meeting notice at least 24 hours before.")
            return HttpResponseRedirect(reverse('meetings:detail', args=(meeting.id,)) + "#emails")
    else:
        form = form_class(meeting, instance=notice)
    return render(request, 'form_crispy.html', dict(_back_to(meeting), form=form,
                                                    msg=title if not notice else 'Scheduled ' + title.lower()))


@login_required
def mknotice(request, mtg_id, notice_id=None):
    """Write a meeting notice, or change one that is scheduled."""
    return _notice_page(request, mtg_id, notice_id, MeetingAnnounce, AnnounceSendForm, notices.send_notice,
                        "Meeting notice")


@login_required
def mkccnotice(request, mtg_id, notice_id=None):
    """Write a crew list, or change one that is scheduled."""
    return _notice_page(request, mtg_id, notice_id, CCNoticeSend, AnnounceCCSendForm, notices.send_crew_list,
                        "Crew list")


@login_required
@require_POST
def cancel_notice(request, mtg_id, kind, notice_id):
    """Cancel a scheduled meeting notice or crew list before it goes."""
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    _may_send_notices(request, meeting)
    model = MeetingAnnounce if kind == 'notice' else CCNoticeSend
    get_object_or_404(model, pk=notice_id, meeting=meeting, send_at__isnull=False).delete()
    messages.success(request, "Canceled. It won't be sent.")
    return HttpResponseRedirect(reverse('meetings:detail', args=(meeting.id,)) + "#emails")


@login_required
def download_invite(request, mtg_id):
    """The meeting as a calendar file, for whoever may open the meeting's page."""
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    if not request.user.has_perm('meetings.view_mtg', meeting):
        raise PermissionDenied
    invite = generate_ics([meeting], None)

    response = HttpResponse(invite, content_type="text/calendar")
    response['Content-Disposition'] = "attachment; filename=invite.ics"
    return response


def send_invites(meetings, is_update=False, is_cancellation=False):
    """
    Send each new meeting's invites, or with ``is_update`` each moved meeting's
    update, or with ``is_cancellation`` each deleted one's cancellation, all
    over one mail connection, and return the meetings whose invites
    could not be sent. A failure is logged and the rest still go: by now the
    meetings are saved, and a mail problem must not turn into an error page.
    """
    from django.core.mail import get_connection

    connection = get_connection()
    failed = []
    for meeting in meetings:
        try:
            connection.open()        # does nothing while it is open; reopens after a failure
            send_invite(meeting, is_update=is_update, is_cancellation=is_cancellation, connection=connection)
        except Exception:
            logger.exception("Calendar invites for meeting %s could not be sent", meeting.pk)
            failed.append(meeting)
            _close_quietly(connection)
    _close_quietly(connection)
    return failed


def _close_quietly(connection):
    try:
        connection.close()
    except Exception:
        logger.exception("Closing the mail connection failed")


def send_invite(meeting, is_update=False, is_cancellation=False, connection=None):
    """
    Send the calendar invite for a meeting (separate from a meeting notice) to everyone subscribed to invites for its
    type, and return how many were sent.

    Each subscriber gets their own message whose invite names only them (#598: one invite listing every subscriber and
    everyone in the attendance as attendees made Outlook show the whole list, so replies went to all). All messages go
    over one connection: ``connection`` when given, so a run of meetings shares one (``send_invites``). With nobody
    subscribed, nothing is sent (#1001: it used to try to email nobody and fail). ``is_update`` and ``is_cancellation``
    send an update or a cancellation instead.
    """
    from django.core.mail import get_connection

    wanted = Q(meeting_invites_all=True) | Q(meeting_invite_subscriptions=meeting.meeting_type, meeting_invites=True)
    subscribers = [record.user for record in UserPreferences.objects.filter(wanted).select_related('user').distinct()
                   if record.user.email]
    if not subscribers:
        return 0
    attending = set(meeting.attendance.values_list('pk', flat=True))

    body = ("You get this because you asked for invites to these LNL meetings. To stop them, change your "
            "preferences at https://lnl.wpi.edu" + reverse("accounts:preferences"))
    if meeting.agenda:
        body = "Agenda\n" + meeting.agenda + "\n\n" + body

    subject = meeting.name
    if is_update:
        subject = "Updated: " + meeting.name
    if is_cancellation:
        subject = "Canceled: " + meeting.name

    messages_out = []
    for user in subscribers:
        invite = MIMEBase('text', "calendar", method="REQUEST", name='meeting.ics')
        invite.set_payload(generate_ics([meeting], [EventAttendee(meeting, user, user.pk in attending)], True,
                                        is_cancellation))
        encode_base64(invite)
        invite.add_header('Content-Description', 'Add to Calendar')
        invite.add_header('Content-Class', "urn:content-classes:calendarmessage")
        invite.add_header('Filename', 'meeting.ics')
        invite.add_header('Path', 'meeting.ics')
        email = DefaultLNLEmailGenerator(subject, to_emails=[user.email], from_email=settings.EMAIL_FROM_NOREPLY,
                                         body=body, attachments=[invite])
        messages_out.append(email.email)
    return (connection or get_connection()).send_messages(messages_out) or 0
