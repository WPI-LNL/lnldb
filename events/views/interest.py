"""Crew wanted: the crew chief calls out now, members asking for a wanted crew row, and exec choosing. The rules are in
``events/interest.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_POST

from accounts.perms import open_profiles
from events import calls, crew, interest
from events.forms import ChooseForm
from events.models import BaseEvent, Position, PositionInterest
from events.tell import link_to, tell
from events.visibility import can_view
from helpers.revision import set_revision_comment


@login_required
@permission_required('events.view_events', raise_exception=True)
def open_positions(request):
    """*Crew wanted*: the crew chief calls out now, then everything else wanted on the confirmed events someone can see,
    which they ask for here."""
    return render(request, 'open_positions.html', {
        'calls': calls.current(request.user), 'events': interest.openings(request.user),
        'sees': request.user.has_perm('events.see_crew_interest'), 'answers': crew.may_be_chief(request.user)})


@login_required
@permission_required('events.view_events', raise_exception=True)
@require_POST
def ask(request, position_id=None, event_id=None):
    """Say you are interested in a wanted row, change your note, or take it back (``withdraw``). ``event_id`` asks to be
    crew chief of an event that is missing one, for the ``department`` posted."""
    if position_id is not None:
        position = get_object_or_404(Position, pk=position_id, event__isnull=False)
        event = position.event
    else:
        position, event = None, get_object_or_404(BaseEvent, pk=event_id)
    if not can_view(request.user, event):
        raise PermissionDenied
    if 'withdraw' in request.POST:
        PositionInterest.objects.filter(position=position, person=request.user).delete()
        messages.info(request, "Taken back.")
        return HttpResponseRedirect(reverse('events:open-positions') + '#event-%d' % event.pk)
    department = interest.department_from(request.POST.get('department')) if position is None else None
    departments = [area.category_id for area in position.areas.all()] if position else [department.pk] if department else []
    call = interest.call_asking(interest.calls_for([event])[event.pk], departments)
    if call and (position is None or position.is_chief):
        messages.error(request, "Crew chiefs for %s are asked in %s. %s" % (
            event, call, "Answer there." if call.state == call.OPEN else "It opens for answers soon."))
        return HttpResponseRedirect(reverse('events:call-answer', args=[call.pk]))
    if position is None:
        # Someone may have asked a moment ago, which made the row
        wanted = event.positions.filter(tier=Position.CHIEF, person__isnull=True)
        position = (wanted.filter(areas__category=department) if department else wanted).first()
        if position is None and not interest.wants_chief(event, department):
            messages.error(request, "%s isn't looking for a crew chief." % event)
            return HttpResponseRedirect(reverse('events:open-positions'))
        position = position or interest.missing_chief(event, department)
    if not interest.is_open(position):
        messages.error(request, "That position has just been filled.")
    else:
        PositionInterest.objects.update_or_create(position=position, person=request.user,
                                                  defaults={'note': request.POST.get('note', '')[:255]})
        messages.success(request, "Thanks! Exec can see you're interested in %s for %s." % (
            interest.describe(position), event))
    return HttpResponseRedirect(reverse('events:open-positions') + '#event-%d' % event.pk)


@login_required
@permission_required('events.see_crew_interest', raise_exception=True)
def choose(request, position_id):
    """Who asked for a wanted row, with what helps to choose, and giving it to one of them."""
    # One answer at a time, so two people choosing at once can't both be told theirs has it
    rows = Position.objects.select_for_update() if request.method == 'POST' else Position.objects
    position = get_object_or_404(rows, pk=position_id, event__isnull=False)
    if not can_view(request.user, position.event):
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
