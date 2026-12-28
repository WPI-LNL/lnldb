"""Meetings: the list, the meeting page, new and edit (with repeats), attendance, attachments, meeting notices and
crew lists, and calendar invites to subscribers. ``docs/reference/meetings.rst`` explains the rules."""
import datetime
import logging
from smtplib import SMTPDataError, SMTPRecipientsRefused

from django.contrib import messages
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.core.mail import get_connection
from django.core.paginator import Paginator
from django.contrib.auth import get_user_model
from django.db.models import DateTimeField, ExpressionWrapper, F, Prefetch, Q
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

from helpers.challenges import Role, has_role, still_here, with_role
from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from data.templatetags.lnldb_tags import day, what_to_fix
from data.views import serve_file
from emails.generators import DefaultLNLEmailGenerator
from events.crew import open_chiefs
from events.models import BaseEvent, get_host, with_2012
from events.visibility import visible_to
from events.cal import generate_ics, EventAttendee
from accounts.models import UserPreferences
from accounts.perms import open_profiles

from .forms import (REPEAT_LIMIT, AnnounceCCSendForm, AnnounceSendForm, MeetingAdditionForm,
                    MtgAttachmentEditForm, meeting_defaults)
from . import notices
from .models import CCNoticeSend, Meeting, MeetingAnnounce, MtgAttachment, clock, day_words, notice_events

logger = logging.getLogger(__name__)


def _back_to(meeting):
    """The way back from a form about a meeting: its page, by the name the page has."""
    return {'back_url': reverse('meetings:detail', args=[meeting.pk]),
            'back_label': "%s meeting, %s" % (meeting.meeting_type.name, day(meeting.datetime))}


def _parts(form):
    """The meeting form's sections for the list at its left, and what its red summary says of those with something wrong."""
    sections = form.sections()
    return {'sections': sections, **what_to_fix(sections)}


@login_required
def download_att(request, mtg_id, att_id):
    """Download a meeting's attachment."""
    mtg = get_object_or_404(Meeting, pk=mtg_id)
    if not request.user.has_perm('meetings.view_mtg', mtg):
        raise PermissionDenied
    att = get_object_or_404(MtgAttachment, pk=att_id)
    if att.meeting_id != mtg.pk:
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
    if att.meeting_id != mtg.pk:
        raise PermissionDenied
    if att.private and not request.user.has_perm('meetings.view_mtg_closed', mtg):
        raise PermissionDenied
    att.delete()
    return HttpResponseRedirect(reverse('meetings:detail', args=(mtg.pk,)))


@login_required
def modify_att(request, mtg_id, att_id):
    """Edit a meeting's attachment."""
    mtg = get_object_or_404(Meeting, pk=mtg_id)
    att = get_object_or_404(MtgAttachment, pk=att_id)
    if not (request.user.has_perm('meetings.edit_mtg', mtg) and att.meeting_id == mtg.pk):
        raise PermissionDenied
    if att.private and not request.user.has_perm('meetings.view_mtg_closed', mtg):
        raise PermissionDenied

    changed_since = None
    if request.method == 'POST':
        form = MtgAttachmentEditForm(instance=att, data=request.POST, files=request.FILES).sent_by(request)
        if form.is_valid() and form.held_back():
            sent, form = form, MtgAttachmentEditForm(instance=MtgAttachment.objects.get(pk=att.pk))
            changed_since = form.put_back(sent)
            if request.FILES:
                messages.warning(request, "The file isn't replaced yet. Choose it again before you save.")
        elif form.is_valid():
            form.save()
            url = reverse('meetings:detail', args=(mtg_id,)) + "#attachments"
            return HttpResponseRedirect(url)
    else:
        form = MtgAttachmentEditForm(instance=att)
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Edit file", 'changed_since': changed_since,
                                                **_back_to(mtg)}, status=409 if changed_since else 200)


@login_required
def viewattendance(request, mtg_id):
    """ A meeting's page: who came, its agenda and minutes, files, notices and the events around it """
    context = {}
    perms = ('meetings.view_mtg_attendance',)
    try:
        m = Meeting.objects.select_related('meeting_type', 'location').prefetch_related(
            Prefetch('attendance', get_user_model().objects.order_by('first_name', 'last_name')
                     .prefetch_related('groups'))).get(pk=mtg_id)
    except Meeting.DoesNotExist:
        raise Http404 from None
    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, m)):
        raise PermissionDenied
    context['m'] = m
    # How much of the active membership came (#1006): "Active" is the group as it stands today,
    # less anyone deactivated since.
    attendees = list(m.attendance.all())
    context['attendees'] = attendees
    context['opens'] = open_profiles(request.user, attendees)  # whose name is a link: someone new isn't a member yet
    context['active_present'] = sum(1 for a in attendees if a.is_active and has_role(a, Role.ACTIVE))
    context['active_total'] = get_user_model().objects.filter(still_here(), with_role(Role.ACTIVE)).count()
    context['over'] = m.endtime < timezone.now()  # deleting it then tells no one
    context['may_delete'] = _may_delete(request.user, m)
    context['may_open'] = request.user.has_perm('meetings.view_mtg', m)  # what the files and the .ics link need
    files = m.attachments.all()
    context['files'] = files if request.user.has_perm('meetings.view_mtg_closed', m) else files.filter(private=False)

    # The Emails tab: each notice with its last send and the names of its events, which is all the tab prints of them
    notices = list(m.meetingannounce_set.select_related('email_to').prefetch_related('announcesend_set'))
    crew_lists = list(m.meetingccnotices.select_related('email_to'))
    for rows, path in ((notices, 'meetingannouncements'), (crew_lists, 'meetingccnoticeevents')):
        names = {}
        for row, name in notice_events(BaseEvent.objects.filter(**{path + '__in': rows})).values_list(path, 'event_name'):
            names.setdefault(row, []).append(name)
        for row in rows:
            row.event_names = names.get(row.pk, [])
    for notice in notices:
        notice.last_send = max(notice.announcesend_set.all(), key=lambda send: send.pk, default=None)
    context['notices'], context['crew_lists'] = notices, crew_lists
    # Deleting it then goes by its own page, which says that the notice went out
    context['notice_out'] = not context['over'] and any(
        send.sent_success for notice in notices for send in notice.announcesend_set.all())

    # From the day before the meeting to just past the next weekly one, then the week after that.
    next_meeting = m.datetime + datetime.timedelta(days=7, hours=12)
    # The events tab may only name events the reader could otherwise see (#732).
    visible = with_2012(visible_to(request.user, BaseEvent.objects.filter(
        datetime_start__gte=m.datetime - datetime.timedelta(days=1),
        datetime_start__lte=next_meeting + datetime.timedelta(days=7))).prefetch_related(
        'occurrences', 'positions__areas__category', 'positions__person', 'serviceinstance_set__service__category')
        .order_by('datetime_start', 'pk'))
    context['events'] = [event for event in visible if event.datetime_start <= next_meeting]
    context['future'] = [event for event in visible if event.datetime_start > next_meeting]
    context['opens'] |= open_chiefs(request.user, visible)
    return render(request, 'meeting_view.html', context)


@login_required
def editattendance(request, mtg_id):
    """ Edit a meeting: its details, attendance, minutes and files. Whoever subscribed is sent a moved meeting's update """
    context = {}
    perms = ('meetings.edit_mtg',)
    m = get_object_or_404(Meeting.objects.select_related('meeting_type').prefetch_related('attendance__groups'), pk=mtg_id)
    context['msg'] = "Edit meeting"

    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, m)):
        raise PermissionDenied
    if request.method == 'POST':
        was_over = m.endtime < timezone.now()
        form = MeetingAdditionForm(data=request.POST, files=request.FILES, instance=m,
                                   request_user=request.user).sent_by(request)
        if form.is_valid() and form.held_back():
            m = Meeting.objects.select_related('meeting_type').get(pk=m.pk)  # as saved, without what was typed
            sent, form = form, MeetingAdditionForm(instance=m, request_user=request.user)
            context['changed_since'] = form.put_back(sent)
            if sent.cleaned_data.get('attachments') or sent.cleaned_data.get('attachments_private'):
                messages.warning(request, "The files aren't added yet. Choose them again before you save.")
        elif form.is_valid():
            for each in form.cleaned_data.get('attachments', []):
                MtgAttachment.objects.create(file=each, name=each.name, author=request.user, meeting=m, private=False)
            for each in form.cleaned_data.get('attachments_private', []):
                MtgAttachment.objects.create(file=each, name=each.name, author=request.user, meeting=m, private=True)
            was = Meeting.objects.select_related('meeting_type', 'location').get(pk=m.pk)
            m = form.save()
            retyped = 'meeting_type' in form.changed_data
            # Attendees' calendars need to know when the meeting moved, in time or place, unless it was and is over.
            moved = set(form.changed_data) & {'location', 'date', 'start', 'end'} and \
                not (was_over and m.endtime < timezone.now())
            if retyped and form.cleaned_data.get('tell_types'):
                if _send_retyped(was, m):
                    messages.warning(request, "The meeting is saved, but some of the emails about its new type could not "
                                              "be sent.")
            elif moved and (_send_retyped(was, m, invite=False) if retyped else send_invites([m], is_update=True)):
                messages.warning(request, "The meeting is saved, but the updated calendar invites could not be sent.")
            if set(form.changed_data) & {'location', 'date', 'start'}:
                notices.warn_after_moving(request, [m])
            url = reverse('meetings:detail', args=(m.id,)) + "#attendance"
            return HttpResponseRedirect(url)
    else:
        form = MeetingAdditionForm(instance=m, request_user=request.user)
    context['form'] = form
    context['meeting'] = m
    context['back_url'] = reverse('meetings:detail', args=(m.id,))
    context.update(_parts(form))
    return render(request, 'meeting_form.html', context, status=409 if context.get('changed_since') else 200)


@login_required
def notes(request, mtg_id):
    """The agenda and minutes as the meeting's page draws them, for its script to fetch again every few seconds while it
    is open, so the minutes the Secretary is typing show up (``static/js/meeting-notes.js``). Closed minutes only for those
    who may read them; the same people as the page."""
    from django.http import JsonResponse
    from django.template.loader import render_to_string

    meeting = get_object_or_404(Meeting, pk=mtg_id)
    if not (request.user.has_perm('meetings.view_mtg_attendance') or
            request.user.has_perm('meetings.view_mtg_attendance', meeting)):
        raise PermissionDenied
    shown = {'agenda': False, 'minutes': True}
    if request.user.has_perm('meetings.view_mtg_closed', meeting):
        shown['minutes_private'] = True
    return JsonResponse({name: render_to_string('partials/_meeting_note.html', {
        'text': getattr(meeting, name), 'slack': slack}) for name, slack in shown.items()})


#: The boxes of Edit meeting that save themselves as they are typed (``static/js/minutes_autosave.js``).
TYPED_AS_IT_GOES = ('agenda', 'minutes', 'minutes_private')


@login_required
@require_POST
def autosave(request, mtg_id):
    """Save one of the agenda and minutes boxes of an open Edit page, a few seconds after the last key, so the Secretary
    can take minutes here during the meeting. Refused, saving nothing, when someone else changed that box since the page
    was opened or last saved it. It leaves no history: pressing Save does, as it would without this.

    The page remembers what it saved, not the session, so two pages open at once don't take each other's saves for
    someone else's: the answer is the box's new mark, which the page puts in its hidden ``opened`` box
    (``data.since_opened``), so Save afterwards doesn't hold back over it either. ``tried`` is the last text the page sent,
    which counts as its own when the answer to that send was lost."""
    import json
    from django.http import JsonResponse
    from data.since_opened import mark

    meeting = get_object_or_404(Meeting, pk=mtg_id)
    if not (request.user.has_perm('meetings.edit_mtg') or request.user.has_perm('meetings.edit_mtg', meeting)):
        raise PermissionDenied
    name, text = request.POST.get('field'), request.POST.get('text', '')
    form = MeetingAdditionForm(instance=meeting, request_user=request.user)
    if name not in TYPED_AS_IT_GOES or name not in form.fields or form.fields[name].disabled:
        raise PermissionDenied
    try:
        opened = json.loads(request.POST.get('opened') or '{}')
    except ValueError:
        opened = {}
    if not isinstance(opened, dict) or name not in opened:
        return JsonResponse({'error': "This page can't save as you type. Press Save."}, status=400)
    tried = request.POST.get('tried')
    with transaction.atomic():
        now = mark(Meeting.objects.select_for_update().values_list(name, flat=True).get(pk=meeting.pk))
        if now != opened[name] and (tried is None or now != mark(tried)):
            return JsonResponse({'error': "Someone else changed %s since you opened this page, so what you type here "
                                          "isn't saved. Copy it, then open the page again." % form[name].label.lower()},
                                status=409)
        Meeting.objects.filter(pk=meeting.pk).update(**{name: text})  # update(): a version every few seconds is no history
    return JsonResponse({'saved': True, 'mark': mark(text)})


@login_required
@permission_required('meetings.list_mtgs', raise_exception=True)
def listattendance(request, page=1):
    """ List all meetings: every one under way or to come, then past ones ten to a page """
    context = {}
    now = timezone.now()
    mtgs = Meeting.objects.annotate(ends=ExpressionWrapper(F('datetime') + F('duration'), DateTimeField())).select_related(
        'meeting_type', 'location').defer('agenda', 'minutes', 'minutes_private')
    past_mtgs = mtgs.filter(ends__lte=now).order_by('-datetime')
    context['future'] = mtgs.filter(ends__gt=now).order_by('datetime')

    # ?page= (the shared pager), or the older /page/N/ address.
    past = context['past'] = Paginator(past_mtgs, 10).get_page(request.GET.get('page') or page)
    # Attendance is counted for the ten meetings shown, not for every meeting there has been. Only the two numbers
    # come back, not each meeting's whole row with its minutes a second time.
    counts = {row['pk']: row for row in Meeting.objects.filter(pk__in=[m.pk for m in past]).order_by().values('pk')
              .annotate(attendees=Count('attendance', distinct=True),
                        active=Count('attendance', distinct=True, filter=still_here('attendance__')
                                     & with_role(Role.ACTIVE, path='attendance__')))}
    for m in past:
        m.num_attendees, m.num_active = counts[m.pk]['attendees'], counts[m.pk]['active']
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
                made = _add_meetings(form, times[1:])
                failed = send_invites(made)
                if failed:
                    messages.warning(request, invite_failure_message(made, failed))
                if len(made) > 1:
                    messages.success(request, "Added %d %s meetings, %s to %s." % (
                        len(made), made[0].meeting_type, _day(made[0].datetime), _day(made[-1].datetime)))
                    return HttpResponseRedirect(reverse('meetings:list'))
                return HttpResponseRedirect(reverse('meetings:detail', args=(made[0].id,)))
        # The dates the repeat listed and which of them were ticked, so the page can tick the same ones again.
        context['repeat_ticked'] = request.POST.getlist('also_on') if request.POST.get('dates_listed') else None
    else:
        kind = request.GET.get('type')
        form = MeetingAdditionForm(request.user, initial={'meeting_type': kind} if kind else {})
    context['form'] = form
    context['msg'] = "Add meeting"
    context['defaults'] = meeting_defaults()
    context['repeat_most'] = REPEAT_LIMIT - 1  # the dates the page's script lists after the first
    context['back_url'] = reverse('meetings:list')
    context.update(_parts(form))
    return render(request, 'meeting_form.html', context)


@transaction.atomic
def _add_meetings(form, repeats):
    """Save the form's meeting and one like it at each of the ``repeats`` times, all or none, and return them in order."""
    first = form.save()
    return [first] + [Meeting.objects.create(meeting_type=first.meeting_type, location=first.location,
                                             agenda=first.agenda, datetime=when, duration=first.duration)
                      for when in repeats]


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
    """What to say when meetings are saved but some of their calendar invites failed, so nobody adds them again."""
    saved = "The meeting is saved, so don't add it again." if len(made) == 1 else \
        "All %d meetings are saved, so don't add them again." % len(made)
    return "The calendar invites for %s could not be sent. %s" % (_days(failed), saved)


def _may_delete(user, meeting):
    """Whether someone who may edit the meeting may delete it too. One with closed minutes or closed files also takes
    ``meetings.view_mtg_closed``."""
    return not meeting.has_closed or user.has_perm('meetings.view_mtg_closed', meeting)


class DeleteMeeting(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Delete a meeting """
    # Only by posting its form, which sends the cancellation.
    http_method_names = ['get', 'post', 'head', 'options']
    model = Meeting
    template_name = "form_delete_cbv.html"
    msg = "Delete this meeting?"
    perms = 'meetings.edit_mtg'
    pk_url_kwarg = "mtg_id"

    def get_object(self, queryset=None):
        meeting = super().get_object(queryset)
        if not _may_delete(self.request.user, meeting):
            raise PermissionDenied
        return meeting

    def get_success_url(self):
        return reverse("meetings:list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Named as its own page is ("General meeting, Mon, Dec 7, 2026"), not by Meeting.__str__'s ISO date.
        context['label'] = _back_to(self.object)['back_label']
        context['warnings'] = notices.already_out(
            self.request.user, [self.object], "Deleting the meeting doesn't tell them.", 'Write a new one first')
        return context

    def form_valid(self, form):
        # DeleteView confirms through a form and never calls delete(), so the cancellation goes out here, just before
        # the meeting is deleted (#1010).
        if send_invites([self.object], is_cancellation=True):
            messages.warning(self.request, 'The meeting is deleted, but the cancellations could not be sent. Tell '
                                           'whoever had it in their calendar.')
        return super().form_valid(form)


def _may_send_notices(request, meeting):
    perms = ('meetings.send_mtg_notice',)
    if not (request.user.has_perms(perms) or request.user.has_perms(perms, meeting)):
        raise PermissionDenied


def _send_now(request, notice, send, when):
    """Send a notice from its page. If it can't be sent it goes on the waiting list, so the job tries again, or is
    recorded as not sent for a notice whose meeting has started, since the job sends none that late."""
    try:
        sent = send(notice)
    except Exception:
        logger.exception("A notice for meeting %s could not be sent", notice.meeting_id)
        if notices.last_try(notice, when) > when:
            type(notice).objects.filter(pk=notice.pk).update(send_at=when)
            messages.warning(request, "The mail server could not be reached. This will be tried again every 15 "
                                      "minutes %s." % ("for a day" if isinstance(notice, CCNoticeSend) else
                                                       "until the meeting starts"))
            return
        notices.record_not_sent(notice)
        sent = False
    if not sent:
        messages.warning(request, "This could not be sent. Write it again to try again.")


def _notice_page(request, mtg_id, notice_id, model, form_class, send, title):
    """Write a notice and send it now or schedule it; or, with ``notice_id``, change or send one still waiting."""
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    _may_send_notices(request, meeting)
    notice = get_object_or_404(model, pk=notice_id, meeting=meeting, send_at__isnull=False) if notice_id else None
    changed_since = None
    if request.method == 'POST':
        form = form_class(meeting, request.POST, instance=notice).sent_by(request)
        if form.is_valid() and notice and form.held_back():
            sent, form = form, form_class(meeting, instance=get_object_or_404(model, pk=notice.pk, send_at__isnull=False))
            changed_since = form.put_back(sent)
        elif form.is_valid():
            # A waiting notice is taken here, as the job takes one, and kept until this request ends: whichever of the
            # two comes second finds it gone, so it goes once.
            if notice and not model.objects.filter(pk=notice.pk, send_at__isnull=False).update(send_at=F('send_at')):
                raise Http404
            notice = form.save()
            when = notice.send_at or timezone.now()
            if notice.send_at:
                local = timezone.localtime(when)
                messages.success(request, "Scheduled for %s at %s." % (day_words(local), clock(local)))
            else:
                _send_now(request, notice, send, when)
            if model is MeetingAnnounce and notices.is_late(meeting, when):  # the bylaws ask it of the notice only
                hours = meeting.meeting_type.notice_words
                messages.warning(request, "This goes out less than %s before the meeting. The bylaws ask for "
                                          "a meeting notice at least %s before." % (hours, hours))
            return HttpResponseRedirect(reverse('meetings:detail', args=(meeting.id,)) + "#emails")
    else:
        form = form_class(meeting, instance=notice)
    return render(request, 'form_crispy.html', dict(
        _back_to(meeting), form=form, msg=('Edit ' if notice else 'Write ') + title, changed_since=changed_since),
        status=409 if changed_since else 200)


@login_required
def mknotice(request, mtg_id, notice_id=None):
    """Write a meeting notice, or change one that is scheduled."""
    return _notice_page(request, mtg_id, notice_id, MeetingAnnounce, AnnounceSendForm, notices.send_notice,
                        "meeting notice")


@login_required
def mkccnotice(request, mtg_id, notice_id=None):
    """Write a crew list, or change one that is scheduled."""
    return _notice_page(request, mtg_id, notice_id, CCNoticeSend, AnnounceCCSendForm, notices.send_crew_list,
                        "crew list")


@login_required
@require_POST
def cancel_notice(request, mtg_id, kind, notice_id):
    """Cancel a scheduled meeting notice or crew list before it goes."""
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    _may_send_notices(request, meeting)
    model = MeetingAnnounce if kind == 'notice' else CCNoticeSend
    notice = get_object_or_404(model, pk=notice_id, meeting=meeting, send_at__isnull=False)
    # Taken first, as its page takes it: one the job has just taken is on its way, and is not canceled.
    if not model.objects.filter(pk=notice.pk, send_at__isnull=False).update(send_at=F('send_at')):
        raise Http404
    notice.delete()
    messages.success(request, "Canceled. It won't be sent.")
    return HttpResponseRedirect(reverse('meetings:detail', args=(meeting.id,)) + "#emails")


@login_required
def download_invite(request, mtg_id):
    """The meeting as a calendar file, for whoever has ``meetings.view_mtg``."""
    meeting = get_object_or_404(Meeting, pk=mtg_id)
    if not request.user.has_perm('meetings.view_mtg', meeting):
        raise PermissionDenied
    invite = generate_ics([meeting], None)

    response = HttpResponse(invite, content_type="text/calendar")
    response['Content-Disposition'] = "attachment; filename=invite.ics"
    return response


def _send_retyped(was, meeting, invite=True):
    """Tell both types' subscribers that a meeting changed type: an invite to those who only get the new type's, an
    update to those who get both, and a cancellation, by its old name, to those who only got the old one's. ``was`` is
    the meeting before the change. Without ``invite``, for one that also moved, only those who had the old type's hear: an
    update, or a cancellation for whoever may not be told of the new type. Returns whether anything could not be sent."""
    old = invite_subscribers(was)
    new = invite_subscribers(meeting) if invite else [
        row for row in old if row[1] or meeting.meeting_type.public_calendar]
    had, has = {user.pk for user, _ in old}, {user.pk for user, _ in new}
    sends = ((meeting, {}, [row for row in new if row[0].pk not in had]),
             (meeting, {'is_update': True}, [row for row in new if row[0].pk in had]),
             (was, {'is_cancellation': True}, [row for row in old if row[0].pk not in has]))
    return any([send_invites([which], subscribers={which.meeting_type_id: who}, **how) for which, how, who in sends])


def send_invites(meetings, is_update=False, is_cancellation=False, subscribers=None):
    """
    Send each new meeting's invites, or with ``is_update`` each moved meeting's
    update, or with ``is_cancellation`` each deleted one's cancellation, all
    over one mail connection, and return the meetings whose invites
    could not be sent. A failure is logged and the rest still go: by now the
    meetings are saved, and a mail problem must not turn into an error page.
    A new or deleted meeting that is already over sends nothing. ``subscribers``
    is who gets them by kind of meeting, for a caller that picks (``_send_retyped``).
    """
    if not is_update:
        meetings = [meeting for meeting in meetings if meeting.endtime >= timezone.now()]
    connection = get_connection()
    failed = []
    subscribers = dict(subscribers or {})  # by kind of meeting: who gets them is the same for every meeting of a kind
    for meeting in meetings:
        try:
            connection.open()        # does nothing while it is open; reopens after a failure
            kind = meeting.meeting_type_id
            if kind not in subscribers:
                subscribers[kind] = invite_subscribers(meeting)
            send_invite(meeting, is_update=is_update, is_cancellation=is_cancellation, connection=connection,
                        subscribers=subscribers[kind])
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


def invite_subscribers(meeting):
    """Who gets the invites of a meeting of this kind, each with whether they may see meetings
    (``meetings.view_mtg``, which has no rule about one meeting). A deactivated account gets none, and someone who may
    not see meetings gets them only for kinds on the public calendar."""
    wanted = Q(meeting_invites_all=True) | Q(meeting_invite_subscriptions=meeting.meeting_type)
    records = [record for record in UserPreferences.objects.filter(wanted, still_here('user__'))
               .select_related('user').distinct() if record.user.email]
    # Who may see meetings, asked once for all of them: what has_perm answers for each, a query or two a person
    members = set(ModelBackend().with_perm('meetings.view_mtg').filter(
        pk__in=[record.user_id for record in records]).values_list('pk', flat=True))
    subscribers = [(record.user, record.user_id in members) for record in records]
    if not meeting.meeting_type.public_calendar:
        subscribers = [(user, member) for user, member in subscribers if member]
    return subscribers


def send_invite(meeting, is_update=False, is_cancellation=False, connection=None, subscribers=None):
    """
    Send the calendar invite for a meeting (separate from a meeting notice) to everyone subscribed to invites for its
    type, and return how many were sent. A deactivated account gets none. Someone who may not see meetings
    (``meetings.view_mtg``) gets them only for kinds on the public calendar, without the agenda.

    Each subscriber gets their own message whose invite names only them: Outlook shows everyone an invite names, and
    replies go to all of them (#598). All messages go over one connection: ``connection`` when given, so a run of
    meetings shares one (``send_invites``). With nobody subscribed, nothing is sent (#1001). ``is_update`` and
    ``is_cancellation`` send an update or a cancellation instead. An address the mail server refuses is logged and
    left out; the rest still go. ``subscribers`` is ``invite_subscribers`` of the meeting's kind, from a caller that
    sends several meetings of one kind.
    """
    if subscribers is None:
        subscribers = invite_subscribers(meeting)
    if not subscribers:
        return 0
    attending = set(meeting.attendance.values_list('pk', flat=True))

    body = ("You get this because you asked for invites to these LNL meetings. To stop them, change your "
            "preferences at " + get_host() + reverse("accounts:preferences"))
    agenda = "Agenda\n" + meeting.agenda + "\n\n" if meeting.agenda else ""

    subject = meeting.name
    if is_update:
        subject = "Updated: " + meeting.name
    if is_cancellation:
        subject = "Canceled: " + meeting.name

    connection = connection or get_connection()
    sent = 0
    for user, member in subscribers:
        invite = notices.calendar_part(generate_ics(
            [meeting], [EventAttendee(meeting, user, user.pk in attending)], True, is_cancellation),
            'CANCEL' if is_cancellation else 'REQUEST')
        email = DefaultLNLEmailGenerator(subject, to_emails=[user.email], from_email=settings.EMAIL_FROM_NOREPLY,
                                         body=agenda + body if member else body, attachments=[invite])
        try:
            sent += connection.send_messages([email.email]) or 0
        except (SMTPRecipientsRefused, SMTPDataError, ValueError):  # ValueError: an address that can't be written
            logger.exception("The mail server refused the invite to user %s", user.pk)
    return sent
