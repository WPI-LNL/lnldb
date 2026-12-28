"""Crew wanted: the crew chief calls out now, members asking for a wanted crew row, and exec or the event's crew chief
choosing. The rules are in
``events/interest.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.perms import open_profiles
from events import calls, crew, interest
from events.checkin import last_end
from events.forms import ChooseForm, PostPositionForm, PostStagehandsForm
from events.models import BaseEvent, Position, PositionInterest
from events.states import State
from events.tell import link_to, tell
from events.visibility import can_view
from helpers.revision import set_revision_comment
from helpers.util import own_page


@login_required
@permission_required('events.view_events', raise_exception=True)
def open_positions(request):
    """*Crew wanted*: the crew chief calls out now, then the rows posted on the confirmed events someone can see, which
    they ask for here, for Event Production, Projection or both (the partition switch, remembered as the event list
    remembers it)."""
    from events.views.list import remember_projection, remembered_projection
    away = remembered_projection(request)
    if away:
        return away
    events = interest.openings(request.user, request.GET.get('projection'))
    return remember_projection(request, render(request, 'open_positions.html', {
        'calls': calls.current(request.user), 'events': events,
        'positions': sum(len(item['openings']) for item in events),
        'stagehands': interest.stagehands_wanted(request.user, request.GET.get('projection')),
        'sees': request.user.has_perm('events.see_crew_interest'), 'answers': crew.may_be_chief(request.user)}))


@login_required
@permission_required('events.view_events', raise_exception=True)
@require_POST
def ask(request, position_id):
    """Say you are interested in a wanted row, change your note, or take it back (``withdraw``)."""
    position = get_object_or_404(Position, pk=position_id, event__isnull=False)
    event = position.event
    if not can_view(request.user, event):
        raise PermissionDenied
    if 'withdraw' in request.POST:
        PositionInterest.objects.filter(position=position, person=request.user).delete()
        messages.info(request, "You're not interested in %s for %s anymore." % (interest.describe(position), event))
        return HttpResponseRedirect(reverse('events:open-positions') + '#event-%d' % event.pk)
    call = position.is_chief and interest.call_asking(
        interest.calls_for([event])[event.pk], [area.category_id for area in position.areas.all()])
    if call:
        messages.error(request, "Crew chiefs for %s are asked in %s. %s" % (
            event, call, "Answer there." if call.state == call.OPEN else "It opens for answers soon."))
        return HttpResponseRedirect(reverse('events:call-answer', args=[call.pk]))
    if not interest.is_open(position):
        messages.error(request, "That position has just been filled.")
    else:
        PositionInterest.objects.update_or_create(position=position, person=request.user,
                                                  defaults={'note': request.POST.get('note', '')[:255]})
        messages.success(request, "You're interested in %s for %s. Whoever picks the crew can see it." % (
            interest.describe(position), event))
    return HttpResponseRedirect(reverse('events:open-positions') + '#event-%d' % event.pk)


@login_required
@require_POST
def post_chief(request, event_id):
    """Post a crew chief an event is missing on Crew wanted, for the ``department`` sent (``interest.may_post``), and go
    back to the page it came from (``next``). Takes ``events.assign_positions`` on the event."""
    event = _for_posting(request, event_id)
    department = interest.department_from(request.POST.get('department'))
    if interest.may_post(event, department):
        set_revision_comment('Edited the crew: posted a crew chief', None)
        position = interest.missing_chief(event, department)
        event.save()  # saving the event gives the change a revision in its history
        messages.success(request, "Posted %s for %s on Crew wanted." % (interest.describe(position), event))
    else:
        messages.error(request, "%s has no crew chief to post there: it has one, is in a call, or is over." % event)
    return HttpResponseRedirect(own_page(request, request.POST.get('next'), event.get_absolute_url() + '#crew'))


def _for_posting(request, event_id):
    """The event a posting page is about, once it is sure this person may see it and change its crew."""
    event = get_object_or_404(BaseEvent, pk=event_id)
    if not can_view(request.user, event) or not request.user.has_perm('events.assign_positions', event):
        raise PermissionDenied
    return event


@login_required
def post_position(request, event_id):
    """Post crew positions on Crew wanted from the event (P6): rows with nobody in them, which members ask for there."""
    event = _for_posting(request, event_id)
    if event.state != State.CONFIRMED or not event.kind.needs_crew or last_end(event) < timezone.now():
        messages.error(request, "Only a confirmed event still to come can post crew positions.")
        return HttpResponseRedirect(event.get_absolute_url() + '#crew')
    form = PostPositionForm(event, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Edited the crew: posted on Crew wanted', None)
        n = form.save(event)
        event.save()  # saving the event gives the change a revision in its history
        messages.success(request, "Posted %d position%s on Crew wanted." % (n, '' if n == 1 else 's'))
        return HttpResponseRedirect(event.get_absolute_url() + '#crew')
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Post a position", 'back_url': event.get_absolute_url() + '#crew',
        'back_label': event.event_name,
        'intro': "Members see it on Crew wanted and say they are interested. You pick who gets it on the event's crew."})


@login_required
def post_stagehands(request, event_id):
    """Post the event for stagehands on Crew wanted, or take it down (P7). Anyone can sign up on any event either way."""
    event = _for_posting(request, event_id)
    if event.closed or not event.kind.checkin_allowed:
        messages.error(request, "%s takes no stagehands." % event if not event.closed else "%s is closed." % event)
        return HttpResponseRedirect(event.get_absolute_url() + '#crew')
    if event.state != State.CONFIRMED and not event.wants_stagehands:  # one posted already can still be taken down
        messages.error(request, "Only a confirmed event can post for stagehands, like its crew positions.")
        return HttpResponseRedirect(event.get_absolute_url() + '#crew')
    # Unticking the box can send nothing else, which is still a form
    form = PostStagehandsForm(request.POST if request.method == 'POST' else None, instance=event)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Edited the crew: stagehands on Crew wanted', None)
        form.save()
        messages.success(request, "Posted for stagehands on Crew wanted." if event.wants_stagehands
                         else "Taken off Crew wanted.")
        return HttpResponseRedirect(event.get_absolute_url() + '#crew')
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Edit stagehands post" if event.wants_stagehands else "Post for stagehands",
        'back_url': event.get_absolute_url() + '#crew',
        'back_label': event.event_name,
        'intro': "Anyone can sign up as a stagehand on any event. Posting lists it under Stagehands wanted, for when you "
                 "want more."})


@login_required
def choose(request, position_id):
    """Who asked for a wanted row, with what helps to choose, and giving it to one of them. For exec and AVPs, and the
    event's own crew chiefs (``interest.sees_interest``)."""
    # One answer at a time, so two people choosing at once can't both be told theirs has it
    rows = Position.objects.select_for_update() if request.method == 'POST' else Position.objects
    position = get_object_or_404(rows, pk=position_id, event__isnull=False)
    if not can_view(request.user, position.event) or not interest.sees_interest(request.user, position.event):
        raise PermissionDenied
    assigns = request.user.has_perm('events.assign_positions', position.event)
    people = interest.candidates(position, request.user)
    form = ChooseForm(request.POST or None, people=people)
    if request.method == 'POST':
        if not assigns:
            raise PermissionDenied
        if not interest.is_open(position):
            messages.error(request, "That position has just been filled.")
            return HttpResponseRedirect(reverse('events:open-positions'))
        if form.is_valid():
            person = form.cleaned_data['person']
            job, event = interest.describe(position), position.event
            set_revision_comment('%s is %s' % (person, job), None)
            on_it = event.positions.filter(person=person).exists()
            interest.assign(position, person)
            event.save()  # saving the event gives the change a revision in its history
            if on_it and not event.is_test:
                # The notice of a crew row (events/signals.py) skips someone who is on the event's crew already
                tell([person], '%s for %s' % (job, event), "You are %s for %s.\n\n%s" % (job, event, link_to(event)))
            messages.success(request, "%s is %s for %s%s." % (
                person, job, event, "" if event.is_test else ", and has been told"))
            return HttpResponseRedirect(reverse('events:open-positions'))
    return render(request, 'position_candidates.html', {
        'position': position, 'job': interest.describe(position), 'event': position.event, 'people': people, 'form': form,
        'opens': open_profiles(request.user, [person['person'] for person in people]),
        'assigns': assigns and interest.is_open(position)})
