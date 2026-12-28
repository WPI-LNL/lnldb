"""Crew wanted (once Open positions): members asking for a wanted crew row, and exec choosing. The rules are in ``events/interest.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_POST

from accounts.perms import open_profiles
from events import interest
from events.forms import ChooseForm
from events.models import BaseEvent, Position, PositionInterest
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
    from events import calls
    from events.views.list import _remember_projection, _remembered_projection
    away = _remembered_projection(request)
    if away:
        return away
    return _remember_projection(request, render(request, 'open_positions.html', {
        'calls': calls.current(request.user), 'events': interest.openings(request.user, request.GET.get('projection')),
        'sees': request.user.has_perm('events.see_crew_interest')}))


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
        messages.info(request, "Taken back.")
        return HttpResponseRedirect(reverse('events:open-positions') + '#event-%d' % event.pk)
    call = interest.calls_for([event]).get(event.pk)
    if call and position.is_chief:
        messages.error(request, "Crew chiefs for %s are asked in %s. Answer there." % (event, call))
        return HttpResponseRedirect(reverse('events:call-answer', args=[call.pk]))
    if not interest.is_open(position):
        messages.error(request, "That position has just been filled.")
    else:
        PositionInterest.objects.update_or_create(position=position, person=request.user,
                                                  defaults={'note': request.POST.get('note', '')[:255]})
        messages.success(request, "Thanks! Exec can see you're interested in %s for %s." % (
            interest.describe(position), event))
    return HttpResponseRedirect(reverse('events:open-positions') + '#event-%d' % event.pk)


@login_required
@require_POST
def post_chief(request, event_id):
    """Post a crew chief an event is missing on Crew wanted, for the ``department`` sent (``interest.may_post``), and go
    back to the page it came from (``next``). Takes ``events.assign_positions`` on the event."""
    event = get_object_or_404(BaseEvent, pk=event_id)
    if not can_view(request.user, event) or not request.user.has_perm('events.assign_positions', event):
        raise PermissionDenied
    department = interest.department_from(request.POST.get('department'))
    if interest.may_post(event, department):
        set_revision_comment('Edited the crew: posted a crew chief', None)
        position = interest.missing_chief(event, department)
        event.save()  # saving the event gives the change a revision in its history
        messages.success(request, "Posted %s for %s on Crew wanted." % (interest.describe(position), event))
    else:
        messages.error(request, "%s has no crew chief to post there: it has one, is in a call, or is over." % event)
    return HttpResponseRedirect(own_page(request, request.POST.get('next'), event.get_absolute_url() + '#crew'))


@login_required
@permission_required('events.see_crew_interest', raise_exception=True)
def choose(request, position_id):
    """Who asked for a wanted row, with what helps to choose, and giving it to one of them."""
    position = get_object_or_404(Position, pk=position_id, event__isnull=False)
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
