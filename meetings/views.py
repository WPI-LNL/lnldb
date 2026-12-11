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
from django.db.models import Q
from django.db.models.aggregates import Count
from django.views.decorators.http import require_POST
from django.views.generic.edit import DeleteView
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect, HttpResponse
from django.http.response import Http404
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.conf import settings
from email.mime.base import MIMEBase
from email.encoders import encode_base64
from helpers.util import curry_class

from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from data.views import serve_file
from emails.generators import generate_notice_cc_email, generate_notice_email, DefaultLNLEmailGenerator
from events.forms import CCIForm
from events.models import BaseEvent, EventCCInstance
from events.cal import generate_ics, EventAttendee
from accounts.models import UserPreferences

from .forms import (AnnounceCCSendForm, AnnounceSendForm, MeetingAdditionForm,
                    MtgAttachmentEditForm, meeting_defaults)
from .models import AnnounceSend, Meeting, MtgAttachment

logger = logging.getLogger(__name__)


@login_required
def download_att(request, mtg_id, att_id):
    """
    Download a meeting attachment

    :param mtg_id: The primary key value of the meeting
    :param att_id: The primary key value of the attachment
    """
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
    """
    Remove an attachment from a meeting, and delete its file

    :param mtg_id: The primary key value of the meeting
    :param att_id: The primary key value of the attachment
    """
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
    """
    Update an attachment

    :param mtg_id: The primary key value of the meeting
    :param att_id: The primary key value of the attachment
    """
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
            url = reverse('meetings:detail', args=(mtg_id,)) + "#minutes"
            return HttpResponseRedirect(url)
    else:
        form = MtgAttachmentEditForm(instance=att)
    context['form'] = form
    return render(request, 'form_crispy.html', context)


@login_required
def viewattendance(request, mtg_id):
    """ View event details """
    context = {}
    perms = ('meetings.view_mtg_attendance',)
    try:
        m = Meeting.objects.prefetch_related('attendance').get(pk=mtg_id)
    except Meeting.DoesNotExist:
        raise Http404(0)
    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, m)):
        raise PermissionDenied
    context['m'] = m
    # How much of the active membership came (#1006): "Active" is the group as it stands today.
    attendees = list(m.attendance.order_by('first_name', 'last_name').prefetch_related('groups'))
    context['attendees'] = attendees
    context['active_present'] = sum(1 for a in attendees if any(g.name == 'Active' for g in a.groups.all()))
    context['active_total'] = get_user_model().objects.filter(groups__name='Active').distinct().count()

    now = m.datetime
    yest = now + datetime.timedelta(days=-1)
    morethanaweek = now + datetime.timedelta(days=7, hours=12)

    # The events tab may only name events the reader could otherwise see (#732).
    visible = BaseEvent.objects.all()
    if not request.user.has_perm('events.view_hidden_event'):
        visible = visible.exclude(sensitive=True)
    if not request.user.has_perm('events.view_test_event'):
        visible = visible.exclude(test_event=True)

    upcoming = visible.filter(datetime_start__gte=yest, datetime_start__lte=morethanaweek)
    context['events'] = upcoming.prefetch_related('ccinstances__crew_chief') \
        .prefetch_related('ccinstances__service')

    lessthantwoweeks = morethanaweek + datetime.timedelta(days=7)
    future = visible.filter(datetime_start__gte=morethanaweek, datetime_start__lte=lessthantwoweeks).order_by(
        'datetime_start').prefetch_related('ccinstances__crew_chief') \
        .prefetch_related('ccinstances__service')
    context['future'] = future
    return render(request, 'meeting_view.html', context)


@login_required
def updateevent(request, mtg_id, event_id):
    """
    Update crew chief assignments for an event

    :param mtg_id: The primary key value of the meeting (redirects to meeting detail page)
    :param event_id: The primary key value of the event (pre-2019 events only)
    """
    context = {}
    perms = ('meetings.edit_mtg',)
    event = get_object_or_404(BaseEvent, pk=event_id)
    if not (request.user.has_perms(perms) or request.user.has_perms(perms, event)):
        raise PermissionDenied
    context['event'] = event.event_name

    cc_formset = inlineformset_factory(BaseEvent, EventCCInstance, extra=3, exclude=[])
    cc_formset.form = curry_class(CCIForm, event=event)

    if request.method == 'POST':
        formset = cc_formset(request.POST, instance=event, prefix="main")
        if formset.is_valid():
            formset.save()
            url = reverse('meetings:detail', args=(mtg_id,)) + "#events"
            return HttpResponseRedirect(url)
    else:
        formset = cc_formset(instance=event, prefix="main")
    context['formset'] = formset
    return render(request, 'formset_crispy_helpers.html', context)


@login_required
def editattendance(request, mtg_id):
    """ Update event details """
    context = {}
    perms = ('meetings.edit_mtg',)
    m = get_object_or_404(Meeting, pk=mtg_id)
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
            if set(form.changed_data) & {'location', 'date', 'start', 'end'}:
                send_invite(m, is_update=True)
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
    mtgs = Meeting.objects         .select_related('meeting_type', 'location')         .annotate(num_attendees=Count('attendance', distinct=True),
                  num_active=Count('attendance', filter=Q(attendance__groups__name='Active'), distinct=True))
    past_mtgs = mtgs.filter(datetime__lte=timezone.now())         .order_by('-datetime')
    context['future'] = mtgs.filter(datetime__gte=timezone.now()).order_by('datetime')

    # ?page= (the shared pager), or the older /page/N/ address.
    context['past'] = Paginator(past_mtgs, 10).get_page(request.GET.get('page') or page)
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
                    messages.warning(request, _invite_failure_message(made, failed))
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
    when = date_format(timezone.localtime(clashes[0].datetime), 'g:i A')
    if len(clashes) == 1:
        return ("There's already a %s meeting at %s on %s, so it may have been added already. Leave that date "
                "out, or tick Add anyway." % (kind, when, _days(clashes)))
    return ("There are already %s meetings at %s on %s, so they may have been added already. Leave those dates "
            "out, or tick Add anyway." % (kind, when, _days(clashes)))


def _invite_failure_message(made, failed):
    saved = "The meeting is saved, so don't add it again." if len(made) == 1 else \
        "All %d meetings are saved, so don't add them again." % len(made)
    return "The calendar invites for %s could not be sent. %s" % (_days(failed), saved)


class DeleteMeeting(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Delete a meeting """
    model = Meeting
    template_name = "form_delete_cbv.html"
    msg = "Delete Meeting"
    perms = 'meetings.edit_mtg'
    pk_url_kwarg = "mtg_id"

    def get_success_url(self):
        return reverse("meetings:list")

    def form_valid(self, form):
        # DeleteView confirms through a form, so the cancellation goes out here, just
        # before the meeting is deleted (#1010: delete() is no longer called).
        send_invite(self.object, is_cancellation=True)
        return super(DeleteMeeting, self).form_valid(form)


@login_required
def mknotice(request, mtg_id):
    """ Send a meeting notice """
    context = {}
    perms = ('meetings.send_mtg_notice',)
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, meeting)):
        raise PermissionDenied
    if request.method == 'POST':
        form = AnnounceSendForm(meeting, request.POST)
        if form.is_valid():
            notice = form.save()
            email = generate_notice_email(notice)

            # Attach a calendar file, so the notice can be added to a calendar in one click.
            invite_filename = 'meeting.ics'
            invite = MIMEBase('text', "calendar", method="PUBLISH", name=invite_filename)
            invite.set_payload(generate_ics([meeting], None))
            encode_base64(invite)
            invite.add_header('Content-Description', 'Add to Calendar')
            invite.add_header('Content-Class', "urn:content-classes:calendarmessage")
            invite.add_header('Filename', invite_filename)
            invite.add_header('Path', invite_filename)
            email.attach(invite)

            res = email.send()
            if res == 1:
                success = True
            else:
                success = False
            AnnounceSend.objects.create(announce=notice, sent_success=success)
            url = reverse('meetings:detail', args=(meeting.id,)) + "#emails"
            return HttpResponseRedirect(url)
    else:
        form = AnnounceSendForm(meeting)
    context['form'] = form
    context['msg'] = "New meeting notice"
    return render(request, 'form_crispy.html', context)


@login_required
def mkccnotice(request, mtg_id):
    """ Send a CC meeting notice """
    context = {}
    perms = ('meetings.send_mtg_notice',)
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, meeting)):
        raise PermissionDenied

    if request.method == 'POST':
        form = AnnounceCCSendForm(meeting, request.POST)
        if form.is_valid():
            notice = form.save()
            email = generate_notice_cc_email(notice)
            res = email.send()
            if res == 1:
                notice.sent_success = True
            else:
                notice.sent_success = False

            notice.save()

            url = reverse('meetings:detail', args=(meeting.id,)) + "#emails"
            return HttpResponseRedirect(url)
    else:
        form = AnnounceCCSendForm(meeting)
    context['form'] = form
    context['msg'] = "CC meeting notice"
    return render(request, 'form_crispy.html', context)


@login_required
def download_invite(request, mtg_id):
    """ Generate and download an ics file """
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    invite = generate_ics([meeting], None)

    response = HttpResponse(invite, content_type="text/calendar")
    response['Content-Disposition'] = "attachment; filename=invite.ics"
    return response


def send_invites(meetings):
    """
    Send each new meeting's invites, all over one mail connection, and return
    the meetings whose invites could not be sent. A failure is logged and the
    rest still go: by now the meetings are saved, and a mail problem must not
    turn into an error page.
    """
    from django.core.mail import get_connection

    connection = get_connection()
    failed = []
    for meeting in meetings:
        try:
            connection.open()        # does nothing while it is open; reopens after a failure
            send_invite(meeting, connection=connection)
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
    Send the calendar invite for a meeting (separate from a meeting notice) to
    everyone subscribed to invites for its type.

    Each subscriber gets their own message whose invite names only them (#598:
    one invite listing every subscriber and everyone in the attendance as
    attendees made Outlook show the whole list, so replies went to all). All
    messages go over one connection. With nobody subscribed, nothing is sent
    (#1001: it used to try to email nobody and fail).

    :param meeting: The meeting to include in the invite
    :param is_update: Set to True if the meeting details have just been updated
    :param is_cancellation: Set to True if the meeting has been cancelled
    :param connection: a mail connection to send over, so a run of meetings shares one (send_invites)
    :returns: how many invites were sent
    """
    from django.core.mail import get_connection

    subscribers = [record.user for record in
                   UserPreferences.objects.filter(meeting_invite_subscriptions__in=[meeting.meeting_type],
                                                  meeting_invites=True).select_related('user').distinct()
                   if record.user.email]
    if not subscribers:
        return 0
    attending = set(meeting.attendance.values_list('pk', flat=True))

    body = ("You're receiving this message because you signed up to receive calendar invites for certain LNL "
            "meetings. To opt out, visit https://lnl.wpi.edu" + reverse("accounts:preferences"))
    if meeting.agenda:
        body = "# Agenda\n" + meeting.agenda + "\n\n" + body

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
                                         template_basename="emails/email_basic", body=body, attachments=[invite])
        messages_out.append(email.email)
    return (connection or get_connection()).send_messages(messages_out) or 0
