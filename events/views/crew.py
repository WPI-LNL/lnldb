"""The crew pages: who is on an event's crew, signing up as a stagehand, checking in and out, and a person's own calls.
The rules are in ``events/crew.py``. The check-in pages are made for a phone first, since that is what crew have on them."""
from datetime import datetime, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import prefetch_related_objects
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from data.templatetags.lnldb_tags import when
from events import checkin as checkin_rules
from events import crew, groups
from events.forms import (BulkCheckinForm, CheckoutHoursForm, CrewCheckinForm, CrewCheckoutForm, CrewFormSet,
                          PositionForm, SignupForm)
from events.models import BaseEvent, CalendarFollow, CrewAttendanceRecord, CrewSignup, EventGroup, Position
from events.states import State
from events.visibility import can_view
from events.workflow import Refused
from helpers.challenges import is_officer
from helpers.revision import set_revision_comment
from helpers.util import curry_class, row_id
from .access import refuse

#: How long step one's times wait for step two of checking out, and what stands for none kept.
KEEP_TIMES = timedelta(minutes=30)
EPOCH = '1970-01-01T00:00:00+00:00'


def _notice(request, title, why, body='', back_url=None, back_label='Check in or out'):
    """A page saying why a check-in step can't go on, with a way back: to the check-in menu unless ``back_url`` says
    otherwise. ``title`` names the step, as its own page would; ``why`` is the sentence that says so."""
    return render(request, 'crew_notice.html', {'msg': title, 'why': why, 'body': body,
                                                'back_url': back_url or reverse('events:crew-tracker'),
                                                'back_label': back_label})


def _step(request, form, title, back_url=None, back_label='Check in or out', sub=''):
    """One step of checking in or out, on the members' frame, with a link back above the title: to the check-in menu
    unless ``back_url`` says otherwise. ``sub`` goes under the title, where a long event name fits on a phone."""
    return render(request, 'crew_form.html', {'form': form, 'msg': title, 'sub': sub, 'back_label': back_label,
                                              'back_url': back_url or reverse('events:crew-tracker')})


# --- The crew -------------------------------------------------------------------------------------------------------

def _rows(request):
    """The crew rows a formset draws, with what each one shows. When saving, they are read as they are."""
    return None if request.method == 'POST' else Position.objects.prefetch_related('areas__category', 'occurrences')


@login_required
def positions(request, id):
    """Who is on an event's crew. Officers and any of the event's crew chiefs change all of it."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = refuse(request, event, 'events.assign_positions')
    if refused:
        return refused
    mk = inlineformset_factory(BaseEvent, Position, form=PositionForm, formset=CrewFormSet, fk_name='event')
    mk.form = curry_class(PositionForm, parent=event, departments=PositionForm.departments_for(event))
    prefetch_related_objects([event], 'occurrences')  # every row offers them
    formset = mk(request.POST or None, instance=event, queryset=_rows(request))
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Edited the crew', None)
        for form in formset.initial_forms:
            # A group's row given another person or tier here is the event's own now: the group's changes leave it be
            if form.instance.from_group_id and {'person', 'tier'} & set(form.changed_data):
                form.instance.from_group = None
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        rows = list(event.positions.prefetch_related('occurrences__location'))
        for sentence in crew.clashes(rows) + crew.double_leads(rows) + [crew.called_early(event, rows)]:
            if sentence:
                messages.warning(request, sentence)
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#crew')
    return render(request, 'formset_crispy_positions.html', {
        'formset': formset, 'event': event, 'msg': "Edit crew", 'back_tab': 'crew'})


@login_required
def group_positions(request, id):
    """The crew a group's events share. Each event gets a copy that it can change."""
    group = get_object_or_404(EventGroup, pk=id)
    if not request.user.has_perm('events.assign_positions') or not groups.sees_all(request.user, group):
        raise PermissionDenied
    mk = inlineformset_factory(EventGroup, Position, form=PositionForm, formset=CrewFormSet, fk_name='group')
    mk.form = curry_class(PositionForm, parent=group, departments=PositionForm.departments_for(group))
    formset = mk(request.POST or None, instance=group, queryset=_rows(request))
    if request.method == 'POST' and formset.is_valid():
        before = {position.pk: position.person for position in group.positions.select_related('person')}
        saved = []
        for position in formset.save(commit=False):
            saved.append((position, position.pk is None))
            position.save()
        formset.save_m2m()  # the parts and departments, which the copies take
        for position, new in saved:
            crew.save_group_position(position, old_person=before.get(position.pk), new=new)
        for position in formset.deleted_objects:
            crew.drop_group_position(position, old_person=before.get(position.pk))
        for sentence in crew.double_leads(list(group.positions.all())):
            messages.warning(request, sentence)
        return HttpResponseRedirect(reverse('events:group', args=[group.pk]) + '#crew')
    return render(request, 'formset_crispy_positions.html', {
        'formset': formset, 'event': group, 'group': group, 'msg': "Edit crew"})


# --- Signing up -----------------------------------------------------------------------------------------------------

@login_required
def sign_up(request, id):
    """Signing up as a stagehand: tells the crew chiefs who to expect. Not binding, and anyone can still turn up without
    it."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not crew.can_sign_up(request.user, event):
        raise PermissionDenied
    # A public event takes anyone who can sign in, and its page only those who may open it
    opens = can_view(request.user, event)
    back = reverse('events:detail', args=[event.pk]) + '#crew' if opens else reverse('my:calls')
    mine = CrewSignup.objects.filter(event=event, person=request.user).first()
    if request.method == 'POST' and 'cancel' in request.POST:
        CrewSignup.objects.filter(event=event, person=request.user).delete()
        CalendarFollow.objects.filter(event=event, person=request.user).delete()  # the job cancels the entries
        return HttpResponseRedirect(back)
    following = CalendarFollow.objects.filter(event=event, person=request.user)
    form = SignupForm(request.POST or None, instance=mine or CrewSignup(event=event, person=request.user),
                      initial={'calendar': following.exists() if mine else True})
    if not opens:  # the invite job sends only to those who can see the event (invites.followed)
        del form.fields['calendar']
    if request.method == 'POST' and form.is_valid():
        form.save()
        if opens and form.cleaned_data['calendar']:
            CalendarFollow.objects.get_or_create(event=event, person=request.user)
        elif opens:
            following.delete()
        messages.success(request, "See you there! The crew chiefs can see you're coming.")
        for moment in form.outside_the_event():
            what = "the occurrences you picked" if form.instance.occurrences.exists() else "the event (%s)" % event.datetime_nice
            messages.warning(request, "%s is outside %s. Check the time if that isn't what you meant." % (when(moment), what))
        return HttpResponseRedirect(back)
    return render(request, 'event_signup.html', {
        'event': event, 'form': form, 'mine': mine, 'back_url': back, 'opens': opens})


@login_required
@require_POST
def follow(request, id):
    """Add to my calendar, or Remove from my calendar with ``remove``: the invite job (``events/invites.py``) sends the
    event's entries, or cancels them, on its next run."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    if 'remove' in request.POST:
        CalendarFollow.objects.filter(event=event, person=request.user).delete()
        messages.success(request, "Taken out of your calendar. The cancellation comes by email in a few minutes.")
    else:
        CalendarFollow.objects.get_or_create(event=event, person=request.user)
        messages.success(request, "The invite comes by email in a few minutes%s, and stays up to date if the event "
                                  "changes." % ('' if event.state == State.CONFIRMED
                                                else ', once the event is confirmed'))
    return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))


@login_required
def my_calls(request):
    """Where a person is expected, soonest first: their crew rows and what they signed up for as a stagehand."""
    unfinished = CrewAttendanceRecord.objects.filter(user=request.user, forgot=True, checkout__isnull=True) \
        .select_related('event')
    calls = crew.calls_of(request.user, timezone.now() - timedelta(hours=12))
    prefetch_related_objects([call.event for call in calls], 'kind')
    member = request.user.has_perm('events.view_events')
    for call in calls:  # one stays listed for a while after it ends, when it can't be changed any more
        call.can_change = call.signed_up and crew.can_sign_up(request.user, call.event)
        # Asked once for them all: a public event takes sign-ups from people who can't open its page
        call.opens = not call.signed_up or member
    return render(request, 'mycalls.html', {'calls': calls, 'unfinished': unfinished, **_checked_in(request.user)})


def _checked_in(user):
    """Their open check-in, and whether they may open its event's page: anyone can check in to a public event."""
    record = crew.current_check_in(user)
    return {'checked_in': record, 'event_opens': bool(record and record.event) and can_view(user, record.event)}


# --- Checking in and out --------------------------------------------------------------------------------------------

@login_required
@require_GET
def crew_tracker(request):
    """ The check-in menu: in, out, and the ID card page for checking in many people. """
    return render(request, 'crew_checkin.html', _checked_in(request.user))


@login_required
def checkin(request):
    """ Check in to an event that is on now """
    if crew.current_check_in(request.user):
        return HttpResponseRedirect(reverse("events:crew-tracker"))  # it names the event, and has Check out
    events = crew.events_for(request.user)
    if not events:
        return _notice(request, "Check in", "No events are open for check-in.", _next_check_in(request.user))
    form = CrewCheckinForm(request.POST or None, events=events, title="Check in", picked=request.GET.get('event'))
    if request.method == 'POST' and form.is_valid():
        event = next(event for event in events if str(event.pk) == form.cleaned_data['event'])
        try:
            crew.check_in(request.user, event)
        except Refused as refusal:
            return _notice(request, "Check in", str(refusal))
        messages.success(request, "Welcome, %s. You're checked in." % (
            request.user.nickname or request.user.first_name), extra_tags="success")
        return HttpResponseRedirect(reverse("events:crew-tracker"))
    return _step(request, form, "Check in")


def _opens_words(event):
    """When check-in opens for an event, and with what: "Sun, Jun 9 · 1:00 PM, when its Setup starts"."""
    part = checkin_rules.opened_by(event)
    return when(checkin_rules.opens_at(event)) + (", when its %s starts" % part.name if part else "")


def _next_check_in(user):
    """Where someone with nothing open to check in to can, next, in the coming week: a sentence, or ''."""
    event, _ = checkin_rules.next_open(crew.coming_to_check_in(user))
    if event is None:
        return ("Check-in opens when an event starts, or its first part, such as its setup. Nothing you can check in "
                "to starts in the next week.")
    return "The next you can check in to is %s. Check-in opens %s." % (event, _opens_words(event))


def _keep_times(request, record, key, page):
    """The answer to step one of checking out: keep when they came and left in the session for step two, or say what is
    wrong with the times. Time before check-in opened isn't counted."""
    form = CrewCheckoutForm(request.POST)
    if not form.is_valid():
        return page(form)
    opens, closes = checkin_rules.opens_at(record.event), checkin_rules.closes_at(record.event)
    came, left = form.cleaned_data['checkin'], form.cleaned_data['checkout']
    if came < opens and left <= opens:
        form.add_error('checkout', "That's before check-in opened, %s. Time before then isn't counted: for work "
                                   "before it, ask a crew chief to add your hours." % _opens_words(record.event))
        return page(form)
    if left > closes:  # someone checking out days later says when they left, which is what this asks them to check
        messages.warning(request, "You put that you left %s. Check-in closed %s, %s after the event ended. If that's "
                                  "not when you left, change the times." % (
                                      when(left), when(closes), _hours_words(checkin_rules.grace())))
    if came < opens:
        messages.warning(request, "Check-in opened %s, so your time counts from then, not from when you put. For "
                                  "work before that, ask a crew chief to add your hours." % _opens_words(record.event))
    came = max(came, opens)
    request.session[key] = [moment.isoformat() for moment in (came, left, timezone.now())]
    return HttpResponseRedirect(request.path)


def _hours_words(span):
    """A span of whole hours as people say it: "1 hour", "5 hours"."""
    hours = int(span.total_seconds() // 3600)
    return '%d hour%s' % (hours, '' if hours == 1 else 's')


def _hours_form(request, record, came, left):
    """Step two's form: how the time between two moments splits. More than a day (``crew.LONG_STAY``) is filed only with
    a tick that says it is right."""
    posted = request.POST if request.method == 'POST' else None
    total = checkin_rules.hours_between(came, left)
    categories, _ = crew.categories_for(record)
    form = CheckoutHoursForm(posted, categories=categories, total_hrs=total, retime=True,
                             split=crew.suggested_split(record, total))
    if total > crew.LONG_STAY:
        form.fields['long_stay'] = forms.BooleanField(
            label="Yes, %s is right" % form.total_words,
            help_text="That's more than a day. If it's a mistake, change the times.")
        form.helper.layout.insert(len(form.categories) + 1, 'long_stay')
    return form


def _check_out(request, record, by=None):
    """The two steps of checking out: when you came and left (``_keep_times``), then how the time splits
    (``_hours_form``). ``by`` is a crew chief or officer answering for someone else.

    What was posted says which step it answers: only step one sends the times. They are kept in the session for step two,
    and forgotten after ``KEEP_TIMES``, so a check-out someone walked away from starts again."""
    key = 'checkout_%d' % record.pk

    def page(form):
        if by is not None:
            # The way back already names the event
            return _step(request, form, "Check %s out" % record.user,
                         reverse("events:detail", args=[record.event_id]) + '#crew', str(record.event))
        return _step(request, form, "Check out", sub=record.event)

    if request.method == 'POST' and 'checkout_0' in request.POST:
        return _keep_times(request, record, key, page)
    if request.method == 'GET' and 'again' in request.GET:
        request.session.pop(key, None)
    came, left, kept = (datetime.fromisoformat(moment) for moment in request.session.get(key, [EPOCH] * 3))
    if timezone.now() - kept > KEEP_TIMES:
        left = min(checkin_rules.last_end(record.event), timezone.now()) if record.forgot else timezone.now()
        return page(CrewCheckoutForm(initial={'checkin': record.checkin, 'checkout': left}))
    form = _hours_form(request, record, came, left)
    if not form.is_bound or not form.is_valid():
        return page(form)
    record.checkin = came
    crew.finish(record, left, form.split(), by=by)
    del request.session[key]
    messages.success(request, "You're checked out." if by is None else
                     "%s is checked out." % record.user, extra_tags="success")
    if by is not None:
        return HttpResponseRedirect(reverse("events:detail", args=[record.event_id]) + '#crew')
    return HttpResponseRedirect(reverse("events:crew-tracker"))


@login_required
def checkout(request):
    """ Check out of the event you are checked in to """
    record = crew.current_check_in(request.user)
    if record is None:
        return HttpResponseRedirect(reverse("events:crew-tracker"))  # it says so, and has Check in
    if record.event is None:  # deleted while they were checked in: there is nothing to file hours on
        crew.finish(record, timezone.now(), {})
        return _notice(request, "Check out", "That event no longer exists.", "You're checked out, with no hours.")
    return _check_out(request, record)


@login_required
def fix_checkout(request, record_id):
    """ Say when someone left who never checked out: the person themselves, one of the event's crew chiefs, or an
    officer. """
    record = get_object_or_404(CrewAttendanceRecord, pk=record_id, checkout__isnull=True, event__isnull=False)
    if not crew.may_fix(request.user, record):
        raise PermissionDenied
    return _check_out(request, record, by=None if record.user_id == request.user.pk else request.user)


@login_required
def share_hours(request, id):
    """ Say again what your hours on an event went on. The total is for a crew chief to change. """
    event = get_object_or_404(BaseEvent, pk=id)
    now = crew.split_of(request.user, event)
    if not now:
        return _notice(request, "Your hours", "You have no hours on this event.", back_url=reverse('my:events') + '#worked',
                       back_label="My events")
    form = CheckoutHoursForm(request.POST or None, categories=crew.categories_to_share(request.user, event),
                             total_hrs=sum(now.values()), split=now)
    if request.method == 'POST' and form.is_valid():
        try:
            crew.share_out(event, request.user, form.split())
        except Refused as refusal:  # a crew chief changed them while this page was open
            return _notice(request, "Your hours", str(refusal), back_url=reverse('my:events') + '#worked',
                           back_label="My events")
        messages.success(request, "Thanks, that's changed.")
        return HttpResponseRedirect(reverse('my:events') + '#worked')
    return _step(request, form, "Your hours", reverse('my:events') + '#worked', "My events", sub=event)


@login_required
@require_POST
def remove_checkin(request, record_id):
    """ Take away a check-in that shouldn't be there. Hours already filed are corrected on the hours page. """
    record = get_object_or_404(CrewAttendanceRecord, pk=record_id, event__isnull=False)
    if not request.user.has_perm('events.edit_event_hours', record.event) or not can_view(request.user, record.event):
        raise PermissionDenied
    record.delete()
    messages.info(request, "Removed %s's check-in." % record.user)
    return HttpResponseRedirect(reverse('events:detail', args=[record.event_id]) + '#crew')


@login_required
def bulk_checkin(request):
    """ Scan or swipe ID cards to check people in and out at the door, for an event with check-in open now. Officers can
    open it for any, and crew chiefs for their own. """
    events = checkin_rules.open_events()
    if not is_officer(request.user):
        events = events.filter(pk__in=crew.chiefs_of(request.user).values('event'))
    if request.GET.get('id'):
        event = events.filter(pk=row_id(request.GET['id'])).first()
        if event is None:
            return _notice(request, "Bulk check-in", "Check-in isn't open for that event.", "Either it isn't on now, or it isn't yours.")
        result, name, by = None, "", 'id'
        if request.method == 'POST':
            swiped = BulkCheckinForm(request.POST, result=None, user_name=None, event=event.event_name)
            # By name when someone was picked, or a name typed, and no ID came with it (picking someone empties the
            # name box). The number as the form read it, not as it was typed: anything that isn't a number is no ID.
            typed = {name: request.POST.get(name, '').strip() for name in ('id', 'person', 'person_text')}
            by = 'person' if not typed['id'] and (typed['person'] or typed['person_text']) else 'id'
            person = None
            if swiped.is_valid() and (by == 'person' or swiped.cleaned_data['id'] is not None):
                person = swiped.cleaned_data['person'] if by == 'person' else \
                    get_user_model().objects.filter(student_id=swiped.cleaned_data['id']).first()
            if person is None:
                result = 'no-one' if by == 'person' else 'fail'
            else:
                result, name = _swipe(request, event, person)
        form = BulkCheckinForm(result=result, user_name=name, event=event.event_name, by=by)
        return _step(request, form, "Bulk check-in", reverse("events:crew-bulk"), "Pick another event", sub=event)
    if not events.exists():
        return _notice(request, "Bulk check-in", "No events are open for check-in.",
                       "It opens for officers, and for an event's crew chiefs, while the event is on. To check yourself "
                       "in or out, go back.")
    form = CrewCheckinForm(request.POST or None, events=events, title="Bulk check-in")
    if request.method == 'POST' and form.is_valid():
        return HttpResponseRedirect(reverse("events:crew-bulk") + "?id=" + form.cleaned_data['event'])
    return _step(request, form, "Bulk check-in")


def _swipe(request, event, person):
    """One person at the door: checks them out if they are in, or in if they aren't. Returns what to say and who to
    greet."""
    record = crew.current_check_in(person)
    if record is not None and record.event_id != event.pk:
        return "checkin-fail", ""
    if record is not None:
        if not crew.swipe_out(record):
            messages.warning(request, "%s was checked in for more than a day, so they are asked when they left. "
                                      "They get their hours once they answer." % person)
        return "checkout-success", ""
    try:
        crew.check_in(person, event)
    except Refused:
        return "not-involved", ""
    return "checkin-success", person.nickname or person.first_name
