"""Duplicating an event, or a whole group, to another date. The rules are in ``events/copying.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render

from events import copying, groups
from events.forms import CopyForm
from events.models import BaseEvent, Event2019, EventGroup
from events.views.access import check_can_view
from helpers.revision import set_revision_comment


@login_required
def duplicate_event(request, id):
    """Copy a 2019 event to another date, once or as a series, picking what comes along (``events/copying.py``)."""
    if not request.user.has_perm('events.add_raw_event'):
        raise PermissionDenied
    original = get_object_or_404(BaseEvent, pk=id)
    if not isinstance(original, Event2019):
        raise Http404("Cannot duplicate this event")
    check_can_view(request.user, original)
    form = CopyForm(request.POST or None, about=original, user=request.user, first=copying.first_day(original))
    if request.method == 'POST' and form.is_valid():
        data, what = form.cleaned_data, form.what()
        what.ip = request.META.get('REMOTE_ADDR')
        set_revision_comment('Copied from %s' % original, None)
        days = copying.series(form.days, data['repeat'], data['count']) if data['repeat'] else [form.days]
        group = original.group if data.get('in_group') else None
        # One event replaces a canceled one, so in a series that is the first.
        copies = [copying.copy_event(original, day, what, request.user, name=data['name'], location=data['location'],
                                     group=group, rescheduled=data.get('rescheduled', False) and day == days[0])
                  for day in days]
        copying.tell(what.people)
        _say_copied(request, copies, what)
        if groups.survey_gone(group):
            messages.warning(request, groups.survey_gone(group))
        return HttpResponseRedirect(copies[0].get_absolute_url())
    return render(request, 'event_copy.html', {'form': form, 'event': original, 'about': original})


def _say_copied(request, copies, what):
    """What was made, what stays hidden without anyone having said so, and any booked service with no price on today's
    list."""
    if len(copies) == 1:
        messages.success(request, "Copied. Check it over: it's a new event with its own status.")
    else:
        messages.success(request, "Made %d events, from %s to %s." % (
            len(copies), copies[0].datetime_nice, copies[-1].datetime_nice))
    hidden = [copy for copy in copies if copy.visibility_by_hand]
    if hidden and what.visibility == copying.AS_IT_WAS:
        messages.info(request, "An officer had hidden the original, so %s hidden the same way: %s." % (
            'the copy is' if len(copies) == 1 else 'the copies are' if len(hidden) == len(copies) else
            ', '.join(copy.event_name for copy in hidden) + (' is' if len(hidden) == 1 else ' are'),
            ', '.join(sorted({copy.get_visibility_display().lower() for copy in hidden}))))
    unpriced = copying.not_on_the_list(copies[0])
    if unpriced:
        messages.warning(request, "Today's price list has no price for %s, so it's at its old base price." %
                         ', '.join(sorted(set(unpriced))))


@login_required
def duplicate_group(request, id):
    """Copy a group and all its events to other dates."""
    if not (request.user.has_perm('events.add_raw_event') and request.user.has_perm('events.edit_event_groups')):
        raise PermissionDenied
    original = get_object_or_404(EventGroup, pk=id)
    if not groups.sees_all(request.user, original):
        messages.error(request, "Some of this group's events are hidden from you, so someone who can see them all has to copy it.")
        return HttpResponseRedirect(original.get_absolute_url())
    events = copying.events_to_copy(original)
    if not events:
        messages.error(request, "No events to copy.")
        return HttpResponseRedirect(original.get_absolute_url())
    form = CopyForm(request.POST or None, about=original, user=request.user, first=copying.first_day(original))
    if request.method == 'POST' and form.is_valid():
        what = form.what()
        what.ip = request.META.get('REMOTE_ADDR')
        set_revision_comment('Copied from %s' % original, None)
        copy, made = copying.copy_group(original, form.days, what, request.user, form.cleaned_data['name'])
        copying.tell(what.people)
        _say_copied(request, made, what)
        return HttpResponseRedirect(copy.get_absolute_url())
    return render(request, 'event_copy.html', {'form': form, 'group': original, 'about': original, 'events': events})
