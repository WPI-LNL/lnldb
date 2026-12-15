"""The crew pages: who is on an event's crew, signing up as a stagehand, checking in and out, and a person's own calls. The rules are in
``events/crew.py``. The check-in pages are made for a phone first, since that is what crew have on them."""
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from data.templatetags.lnldb_tags import when
from events import checkin as checkin_rules
from events import crew
from events.forms import (AttachmentForm, BulkCheckinForm, CheckoutHoursForm, CrewCheckinForm,
                          CrewCheckoutForm, CrewFormSet, PositionForm, RequestsForm, SignupForm)
from events.models import BaseEvent, CrewAttendanceRecord, CrewSignup, EventAttachment, EventGroup, Position
from events.workflow import Refused
from helpers.challenges import is_officer
from helpers.revision import set_revision_comment
from helpers.util import curry_class
from .files import uploaded

#: How long step one's times wait for step two of checking out, and what stands for none kept.
KEEP_TIMES = timedelta(minutes=30)
EPOCH = '1970-01-01T00:00:00+00:00'


def _notice(request, title, body=''):
    """A page saying why a check-in step can't go on, with a way back to the check-in menu."""
    return render(request, 'crew_notice.html', {'msg': title, 'body': body,
                                                'back_url': reverse('events:crew-tracker'),
                                                'back_label': 'Back to check in or out'})


def _step(request, form, title, back_url=None, back_label='Check in or out', sub=''):
    """One step of checking in or out, on the members' frame, with a link back above the title: to the check-in menu
    unless ``back_url`` says otherwise. ``sub`` goes under the title, where a long event name fits on a phone."""
    return render(request, 'crew_form.html', {'form': form, 'msg': title, 'sub': sub, 'back_label': back_label,
                                              'back_url': back_url or reverse('events:crew-tracker')})


# --- The crew -------------------------------------------------------------------------------------------------------

@login_required
def positions(request, id):
    """Who is on an event's crew. Officers and any of the event's crew chiefs change all of it."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.assign_positions', event):
        raise PermissionDenied
    if event.closed:
        messages.error(request, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    mk = inlineformset_factory(BaseEvent, Position, form=PositionForm, formset=CrewFormSet, extra=2, fk_name='event')
    mk.form = curry_class(PositionForm, parent=event)
    formset = mk(request.POST or None, instance=event)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Edited the crew', None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        rows = list(event.positions.prefetch_related('occurrences__location'))
        for sentence in crew.clashes(rows) + crew.double_leads(rows):
            messages.warning(request, sentence)
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#crew')
    return render(request, 'formset_crispy_positions.html', {'formset': formset, 'event': event, 'msg': "Crew"})


@login_required
def group_positions(request, id):
    """The crew a group's events share. Each event gets a copy that it can change."""
    group = get_object_or_404(EventGroup, pk=id)
    if not request.user.has_perm('events.assign_positions'):
        raise PermissionDenied
    mk = inlineformset_factory(EventGroup, Position, form=PositionForm, formset=CrewFormSet, extra=2, fk_name='group')
    mk.form = curry_class(PositionForm, parent=group)
    formset = mk(request.POST or None, instance=group)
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
        return HttpResponseRedirect(reverse('events:group', args=[group.pk]))
    return render(request, 'formset_crispy_positions.html', {
        'formset': formset, 'event': group, 'group': group, 'msg': "Crew for the whole group"})


@login_required
def my_area(request, id):
    """The files and notes for the category of the position someone holds on an event, and nothing else of it."""
    event = get_object_or_404(BaseEvent, pk=id)
    areas = list(crew.areas_of(request.user, event))
    if not areas:
        raise PermissionDenied
    if event.closed:
        messages.error(request, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    services = event.serviceinstance_set.filter(service__category__in=areas).select_related('service')
    notes = RequestsForm(request.POST or None, services=services)
    mk = inlineformset_factory(BaseEvent, EventAttachment, extra=1, exclude=[])
    mk.form = curry_class(AttachmentForm, event=event, categories=areas)
    mine = EventAttachment.objects.filter(for_service__category__in=areas).distinct()
    files = mk(request.POST or None, request.FILES or None, instance=event, queryset=mine)
    if request.method == 'POST' and notes.is_valid() and files.is_valid():
        set_revision_comment('Edited the notes and files for %s' % ', '.join(str(area) for area in areas), None)
        notes.save()
        uploaded(files, request.user)
        event.save()  # saving the event gives the change a revision in its history
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    return render(request, 'event_area.html', {'event': event, 'areas': areas, 'notes': notes, 'files': files})


# --- Signing up -----------------------------------------------------------------------------------------------------

@login_required
def sign_up(request, id):
    """Signing up as a stagehand: tells the crew chiefs who to expect. Not binding, and anyone can still turn up without
    it."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not crew.can_sign_up(request.user, event):
        raise PermissionDenied
    mine = CrewSignup.objects.filter(event=event, person=request.user).first()
    if request.method == 'POST' and 'cancel' in request.POST:
        CrewSignup.objects.filter(event=event, person=request.user).delete()
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#crew')
    form = SignupForm(request.POST or None, instance=mine or CrewSignup(event=event, person=request.user))
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "See you there! The crew chiefs can see you're coming.")
        for moment in form.outside_the_event():
            messages.warning(request, "%s is outside the event (%s). Check the time if that isn't what you meant."
                             % (when(moment), event.datetime_nice))
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#crew')
    return render(request, 'event_signup.html', {'event': event, 'form': form, 'mine': mine})


@login_required
def my_calls(request):
    """Where a person is expected, soonest first: their crew rows and what they signed up for as a stagehand."""
    unfinished = CrewAttendanceRecord.objects.filter(user=request.user, forgot=True, checkout__isnull=True) \
        .select_related('event')
    return render(request, 'mycalls.html', {'calls': crew.calls_of(request.user, timezone.now() - timedelta(hours=12)),
                                            'unfinished': unfinished,
                                            'checked_in': crew.current_check_in(request.user)})


# --- Checking in and out --------------------------------------------------------------------------------------------

@login_required
@require_GET
def crew_tracker(request):
    """ The check-in menu: in, out, and the ID card page for officers and leads. """
    return render(request, 'crew_checkin.html', {'record': crew.current_check_in(request.user)})


@login_required
def checkin(request):
    """ Check in to an event that is on now """
    if crew.current_check_in(request.user):
        return _notice(request, "You are already checked into an event")
    events = crew.events_for(request.user)
    if not events:
        return _notice(request, "There are currently no events available for checkin")
    form = CrewCheckinForm(request.POST or None, events=events, title="Check in")
    if request.method == 'POST' and form.is_valid():
        event = next(event for event in events if str(event.pk) == form.cleaned_data['event'])
        try:
            crew.check_in(request.user, event)
        except Refused as refusal:
            return _notice(request, str(refusal))
        messages.success(request, "Welcome, %s. You have checked in successfully!" % (
            request.user.nickname or request.user.first_name), extra_tags="success")
        return HttpResponseRedirect(reverse("events:crew-tracker"))
    return _step(request, form, "Check in")


def _check_out(request, record, by=None):
    """The two steps of checking out: when you came and left, then how the time splits. ``by`` is a lead answering for
    someone else.

    What was posted says which step it answers: only step one sends the times. They are kept in the session for step two,
    and forgotten after ``KEEP_TIMES``, so a check-out someone walked away from starts again."""
    key = 'checkout_%d' % record.pk

    def page(form):
        if by is not None:
            return _step(request, form, "Check %s out" % record.user,
                         reverse("events:detail", args=[record.event_id]) + '#crew', str(record.event), sub=record.event)
        return _step(request, form, "Check out", sub=record.event)

    if request.method == 'POST' and 'checkout_0' in request.POST:
        form = CrewCheckoutForm(request.POST)
        if not form.is_valid():
            return page(form)
        came = max(form.cleaned_data['checkin'], checkin_rules.opens_at(record.event))
        request.session[key] = [moment.isoformat() for moment in (came, form.cleaned_data['checkout'], timezone.now())]
        return HttpResponseRedirect(request.path)
    if request.method == 'GET' and 'again' in request.GET:
        request.session.pop(key, None)
    came, left, kept = (datetime.fromisoformat(moment) for moment in request.session.get(key, [EPOCH] * 3))
    if timezone.now() - kept > KEEP_TIMES:
        left = checkin_rules.last_end(record.event) if record.forgot else timezone.now()
        form = CrewCheckoutForm(initial={'checkin': record.checkin, 'checkout': left})
        return page(form)
    posted = request.POST if request.method == 'POST' else None
    total = checkin_rules.hours_between(came, left)
    categories, _ = crew.categories_for(record)
    form = CheckoutHoursForm(posted, categories=categories, total_hrs=total, retime=True,
                             split=crew.suggested_split(record, total))
    if posted is None or not form.is_valid():
        return page(form)
    record.checkin = came
    crew.finish(record, left, form.split(), by=by)
    del request.session[key]
    messages.success(request, "You have successfully checked out!" if by is None else
                     "%s is checked out." % record.user, extra_tags="success")
    if by is not None:
        return HttpResponseRedirect(reverse("events:detail", args=[record.event_id]) + '#crew')
    return HttpResponseRedirect(reverse("events:crew-tracker"))


@login_required
def checkout(request):
    """ Check out of the event you are checked in to """
    record = crew.current_check_in(request.user)
    if record is None:
        return _notice(request, "Whoops! It appears you haven't checked in yet.")
    return _check_out(request, record)


@login_required
def fix_checkout(request, record_id):
    """ Say when someone left who never checked out: the person themselves, one of the event's leads, or an officer """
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
        return _notice(request, "You have no hours on this event")
    form = CheckoutHoursForm(request.POST or None, categories=crew.categories_to_share(request.user, event),
                             total_hrs=sum(now.values()), split=now)
    if request.method == 'POST' and form.is_valid():
        try:
            crew.share_out(event, request.user, form.split())
        except Refused as refusal:  # a crew chief changed them while this page was open
            return _notice(request, str(refusal))
        messages.success(request, "Thanks, that's changed.")
        return HttpResponseRedirect(reverse('my:events') + '#worked')
    return _step(request, form, "Your hours", reverse('my:events') + '#worked', "My events", sub=event)


@login_required
@require_POST
def remove_checkin(request, record_id):
    """ Take away a check-in that shouldn't be there. Hours already filed are corrected on the hours page. """
    record = get_object_or_404(CrewAttendanceRecord, pk=record_id, event__isnull=False)
    if not request.user.has_perm('events.edit_event_hours', record.event):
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
        event = events.filter(pk=request.GET['id']).first() if request.GET['id'].isdigit() else None
        if event is None:
            return _notice(request, "Check-in isn't open for that event", "Either it isn't on now, or it isn't yours.")
        result, name = None, ""
        if request.method == 'POST' and BulkCheckinForm(request.POST, result=None, user_name=None,
                                                        event=event.event_name).is_valid():
            result, name = _swipe(event, request.POST['id'])
        form = BulkCheckinForm(result=result, user_name=name, event=event.event_name)
        return _step(request, form, "Bulk check-in", reverse("events:crew-bulk"), "Pick another event", sub=event)
    if not events.exists():
        return _notice(request, "Hmm. We couldn't find any eligible events.",
                       "If you are not a crew chief, please use the standard checkin / checkout tools.")
    form = CrewCheckinForm(request.POST or None, events=events, title="Bulk check-in")
    if request.method == 'POST' and form.is_valid():
        return HttpResponseRedirect(reverse("events:crew-bulk") + "?id=" + form.cleaned_data['event'])
    return _step(request, form, "Bulk check-in")


def _swipe(event, student_id):
    """One card: checks its owner out if they are in, or in if they aren't. Returns what to say and who to greet."""
    person = get_user_model().objects.filter(student_id=student_id).first()
    if person is None:
        return "fail", ""
    record = crew.current_check_in(person)
    if record is not None and record.event_id != event.pk:
        return "checkin-fail", ""
    if record is not None:
        crew.swipe_out(record)
        return "checkout-success", ""
    try:
        crew.check_in(person, event)
    except Refused:
        return "not-involved", ""
    return "checkin-success", person.nickname or person.first_name
