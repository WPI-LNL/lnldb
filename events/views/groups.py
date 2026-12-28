"""The pages for Programs and Groups (``events/groups.py`` has the rules). Anyone who can see one of their events can open
them, and so can whoever changes them; each sees only the events they can see. Changing them takes
``events.edit_event_groups``, and reviewing a Group for billing takes ``events.review_event``, as reviewing an event
does."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, Q, prefetch_related_objects
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.perms import open_profiles
from events import crew, documents, groups, reports, surveys
from events.checkin import last_end
from events.forms import EventGroupForm, ProgramForm, PullItemForm, StepForm
from events.models import BaseEvent, Event2019, EventGroup, EventOccurrence, Program
from events.workflow import Refused
from events.states import NOT_OFF, SETTLED, State
from events.tell import link_to, tell_exec
from events.visibility import can_view, visible_to
from helpers.revision import set_revision_comment
from helpers.util import row_ids

#: The most events the page that adds existing ones to a group lists. Its search finds the rest.
MOST = 30


@login_required
@permission_required('events.view_events', raise_exception=True)
def program_list(request):
    """Every program, and the groups that stand alone, each with the dates its events run over and where they stand."""
    programs = groups.own_or_visible(request.user, Program.objects.all())
    alone = groups.own_or_visible(request.user, EventGroup.objects.filter(program__isnull=True))
    events = groups.visible_of(request.user, BaseEvent.objects.filter(Q(program__in=programs) | Q(group__in=alone)))

    def row(item, under):
        under_it = [event for event in events if getattr(event, under) == item.pk]
        starts = [event.datetime_start for event in under_it]
        return item, min(starts, default=None), max(starts, default=None), groups.summary(under_it)
    show = [(title, [row(item, under) for item in items])
            for title, items, under in (('Programs', programs, 'program_id'), ('Groups on their own', alone, 'group_id'))]
    return render(request, 'event_programs.html', {'sections': show})


def _open(request, model, pk):
    """The Program or Group, for someone who may open its page (``groups.can_open``). Refuses (403) everyone else."""
    item = get_object_or_404(model, pk=pk)
    if not groups.can_open(request.user, item):
        raise PermissionDenied
    return item


@login_required
def program(request, id):
    """One program: its groups and the events straight under it."""
    item = _open(request, Program, id)
    events = groups.visible_events_of(request.user, item)
    by_group = [(group, [event for event in events if event.group_id == group.pk]) for group in item.groups.all()]
    edits = request.user.has_perm('events.edit_event_groups')
    return render(request, 'event_program.html', {
        'program': item, 'summary': groups.summary(events), 'edits': edits,
        'groups': [(group, shown, groups.summary(shown)) for group, shown in by_group if shown or edits],
        'events': [event for event in events if event.group_id is None]})


@login_required
def group(request, id):
    """One group: what its events share, where each stands, and reviewing and billing them together. Each function
    below gathers what one part of the page draws."""
    item = _open(request, EventGroup, id)
    events = groups.visible_events_of(request.user, item)
    prefetch_related_objects(events, Prefetch('occurrences', EventOccurrence.objects.select_related('location')))
    user = request.user
    sees_all = groups.sees_all(user, item, events)
    context = {
        'group': item, 'events': events, 'summary': groups.summary(events), 'timeline': groups.history(item, events),
        'schedule_days': groups.schedule(events), 'sensitive': user.has_perm('events.event_view_sensitive'),
        'edits': user.has_perm('events.edit_event_groups') and not item.is_billed,
        'copies': user.has_perm('events.edit_event_groups') and user.has_perm('events.add_raw_event') and events,
        **_group_files(user, item, events), **_group_crew(user, item, sees_all),
        **_group_billing(user, item, events, sees_all), **_group_survey(user, item)}
    context['opens'] = open_profiles(user, [
        *(each.person for each in (*context['positions'], *context['owing'])),
        *(each.sent_by for each in context['documents']), *(row['by'] for row in context['timeline']),
        *(each.uploaded_by for each in (*context['files'], *context['own_files']))])
    return render(request, 'event_group.html', context)


def _group_files(user, item, events):
    """The group's own files and pull list, and its events' files and pull lists."""
    files, pull_lines = groups.resources(events)
    own_files = list(item.attachments.select_related('uploaded_by'))
    keeps_pull = groups.keeps_pull_list(user, item)
    return {'own_files': own_files, 'files': files, 'file_count': len(own_files) + len(files), 'pull_lines': pull_lines,
            'edits_files': groups.edits_files(user, item), 'pull_group': item,
            'pull_places': crew.pull_list_by_place(item), 'can_pull': keeps_pull,
            'pull_form': PullItemForm.for_adding(item) if keeps_pull else None}


def _group_crew(user, item, sees_all):
    """The group's own crew, its crew chief reports and who still owes one."""
    chief = reports.is_chief(user, item)
    return {
        'positions': item.positions.select_related('person').prefetch_related('areas__category'),
        'assigns': user.has_perm('events.assign_positions') and sees_all,
        'sees_reports': user.has_perm('events.view_event_reports'),
        'reports': item.ccreport_set.filter(draft=False).select_related('crew_chief') if sees_all else
            item.ccreport_set.filter(draft=False, crew_chief=user).select_related('crew_chief'),
        'owing': [duty for duty in reports.missing(over=False, event__group=item) if duty.group],
        'my_report_url': reports.write_url(group=item) if chief else None,
        'my_report_in': chief and item.ccreport_set.filter(crew_chief=user, draft=False).exists()}


def _group_billing(user, item, events, sees_all):
    """The quotes sent, what the events cost, and reviewing and billing them, for those who see billing."""
    from finance.calculators import costs_of
    sees_money = user.has_perm('events.view_event_billing')
    sent = documents.history(item) if sees_money else []
    return {
        'documents': sent,
        'stale_quote': documents.stale_quote(item, sent, events if sees_all else None) if sees_money else None,
        'sends': user.has_perm('events.send_event_documents') and sees_all and documents.can_quote(item, events),
        'costs': costs_of(events) if sees_money else [], 'several': True,
        'sees_money': sees_money, 'total': groups.total(events) if sees_money else None,
        'can_review': user.has_perm('events.review_event') and not item.reviewed_on and events,
        'review_due': bool(events) and all(
            last_end(event) < timezone.now() or event.state in SETTLED for event in events),
        'bill_url': groups.bill_address(item) if user.has_perm('events.bill_event') else None}


def _group_survey(user, item):
    """The group's one survey and what it came to, for those who may see it."""
    if item.one_survey and surveys.may_see_group_results(user, item):
        return {'sees_survey': True, 'survey': surveys.group_results(item), 'group_survey_plan': surveys.group_plan(item)}
    return {'sees_survey': False}


def _edit(request, form, title, item, back, thing):
    """The one page both forms use. ``thing`` names what is being saved, for the red summary. One being changed can
    be deleted from its foot, which only takes what was under it out."""
    if item and request.method == 'POST':
        item = type(item).objects.get(pk=item.pk)  # as saved, without what was typed
    return render(request, 'event_group_form.html', {
        'form': form, 'title': title, 'item': item, 'thing': thing, 'back_label': item,
        'delete_url': reverse(back + '-delete', args=[item.pk]) if item else None,
        'delete_what': thing.split()[-1],
        'back_url': reverse(back, args=[item.pk]) if item else reverse('events:programs')})


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
def edit_program(request, id=None):
    """Make or change a program."""
    item = get_object_or_404(Program, pk=id) if id else None
    form = ProgramForm(request.POST or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        item = form.save()
        return HttpResponseRedirect(reverse('events:program', args=[item.pk]))
    return _edit(request, form, "Edit program" if id else "Add program", item, 'events:program', "The program")


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
def edit_group(request, id=None):
    """Make or change a group. Its events take a new payer at once, and a new place if the box says so, so changing one
    takes seeing them all."""
    item = get_object_or_404(EventGroup, pk=id) if id else None
    if item is not None and not groups.sees_all(request.user, item):
        messages.error(request, "Some of this group's events are hidden from you, so someone who can see them all has to change it.")
        return HttpResponseRedirect(reverse('events:group', args=[item.pk]))
    if item is not None and item.is_billed:
        messages.error(request, "This group has its bill, so it can't be changed.")
        return HttpResponseRedirect(reverse('events:group', args=[item.pk]))
    old_location = item.location_id if item else None
    # Only a new group starts in the program asked for: one being changed keeps its own
    form = EventGroupForm(request.POST or None, instance=item,
                          initial=None if item else {'program': request.GET.get('program')})
    if request.method == 'POST' and form.is_valid():
        item = form.save()
        if id:
            set_revision_comment('Changed with the group "%s"' % item, None)
            moved = form.cleaned_data.get('move_events') and 'location' in form.changed_data
            left = groups.apply(item, request.user, old_location=old_location if moved else None)
            if moved:
                tell_exec('Group moved: %s' % item, '%s moved the events in "%s" to %s.\n\n%s' % (
                    request.user.get_full_name(), item, item.location, link_to(item)))
            if 'one_survey' in form.changed_data:
                _warn_of_survey(request, item)
            if left:
                messages.info(request, "%d event%s already closed or called off, so %s as %s." % (
                    left, ' is' if left == 1 else 's are', 'it stays' if left == 1 else 'they stay',
                    'it was' if left == 1 else 'they were'))
        return HttpResponseRedirect(reverse('events:group', args=[item.pk]))
    return _edit(request, form, "Edit group" if id else "Add group", item, 'events:group', "The group")


def _warn_of_survey(request, item):
    """Say what changes when *One survey for the whole group* is ticked or unticked after surveys have gone (G8)."""
    if item.one_survey:
        sent = [event.event_name for event in Event2019.objects.filter(group=item, survey_sent=True)]
        if sent:
            messages.warning(request, "%s already had %s own survey, and keep%s it. The rest are asked with the group, and "
                             "a requester already asked about one of them isn't asked again." % (
                                 ', '.join(sent), 'its' if len(sent) == 1 else 'their', 's' if len(sent) == 1 else ''))
    elif item.survey_sent:
        messages.warning(request, "The group's survey has already gone, so its events won't be sent one of their own.")


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
def add_to_group(request, id):
    """Put existing events in a group: any the person can see."""
    item = get_object_or_404(EventGroup, pk=id)
    seen = visible_to(request.user, BaseEvent.objects.all())
    soon = seen.filter(NOT_OFF, group__isnull=True).exclude(state=State.CLOSED).exclude(
        billings__isnull=False).exclude(multibillings__isnull=False).select_related('location').order_by('-datetime_start')
    asked = request.GET.get('q', '').strip()
    found = list((soon.filter(event_name__icontains=asked) if asked else soon)[:MOST + 1])
    if request.method == 'POST':
        added, had_review = 0, item.reviewed_on is not None
        for event in seen.filter(pk__in=row_ids(request.POST.getlist('events'))):
            try:
                set_revision_comment('Added to the group "%s"' % item, None)
                groups.join(event, item, request.user)
                added += 1
            except Refused as refusal:
                messages.error(request, str(refusal))
        if added:
            messages.info(request, "Added %d event%s." % (added, '' if added == 1 else 's'))
            if had_review:
                messages.warning(request, "The group had been reviewed. Review it again, with what was added.")
            if groups.survey_gone(item):
                messages.warning(request, groups.survey_gone(item))
        return HttpResponseRedirect(reverse('events:group', args=[item.pk]))
    return render(request, 'event_group_add.html', {'group': item, 'events': found[:MOST], 'asked': asked,
                                                    'cut_off': len(found) > MOST})


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
@require_POST
def leave_group(request, id):
    """Take an event out of its group. It keeps its place and payer, and stays LNL's own if the group's were."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    item = event.group
    if item is None:
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    try:
        set_revision_comment('Taken out of the group "%s"' % item, None)
        groups.join(event, None, request.user)
        messages.info(request, "Took %s out. It keeps its place%s." % (
            event.event_name, ", and is still marked LNL's own, so nobody is billed. Change that on its page if someone pays"
            if event.lnl_own else " and payer"))
    except Refused as refusal:
        messages.error(request, str(refusal))
    return HttpResponseRedirect(reverse('events:group', args=[item.pk]))


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
@require_POST
def delete_group(request, id):
    """Delete a group, taking its events out first, by someone who can see them all."""
    item = get_object_or_404(EventGroup, pk=id)
    back = item.program.get_absolute_url() if item.program else reverse('events:programs')
    if not groups.sees_all(request.user, item):
        raise PermissionDenied
    try:
        groups.delete_group(item, request.user)
    except Refused as refusal:
        messages.error(request, str(refusal))
        return HttpResponseRedirect(item.get_absolute_url())
    messages.success(request, 'Deleted the group "%s". Its events are still there%s.' % (item, ', in the program' if item.program else ''))
    return HttpResponseRedirect(back)


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
@require_POST
def delete_program(request, id):
    """Delete a program. Its groups and events stay, on their own."""
    item = get_object_or_404(Program, pk=id)
    if not groups.sees_all(request.user, item):
        raise PermissionDenied
    groups.delete_program(item)
    messages.success(request, 'Deleted the program "%s". Its groups and events are still there, on their own.' % item)
    return HttpResponseRedirect(reverse('events:programs'))


@login_required
@permission_required('events.edit_event_groups', raise_exception=True)
@require_POST
def leave_program(request, kind, id):
    """Take a group, with its events, or an event outside a group out of its program."""
    item = get_object_or_404(EventGroup if kind == 'group' else BaseEvent, pk=id)
    program = item.program
    seen = groups.sees_all(request.user, item) if kind == 'group' else can_view(request.user, item)
    if program is None or not seen or (kind == 'event' and item.group_id):
        raise PermissionDenied
    set_revision_comment('Taken out of the program "%s"' % program, None)
    groups.leave_program(item)
    messages.info(request, 'Took %s out of "%s".' % (item, program))
    return HttpResponseRedirect(program.get_absolute_url())


@login_required
@permission_required('events.review_event', raise_exception=True)
def review_group(request, id):
    """Review a group for billing, in one step with every event in it, by someone who can see them all."""
    item = get_object_or_404(EventGroup, pk=id)
    back = HttpResponseRedirect(reverse('events:group', args=[item.pk]))
    if not groups.sees_all(request.user, item):
        messages.error(request, "Some of this group's events are hidden from you, so someone who can see them all has to review it.")
        return back
    if item.reviewed_on:
        messages.info(request, "This group has already been reviewed.")
        return back
    events, waiting = groups.to_review(item)
    cautions = [caution for _, found in events for caution in found]
    form = StepForm(request.POST or None, cautions=cautions)
    if request.method == 'POST' and form.is_valid() and not waiting:
        set_revision_comment('Reviewed for billing with the group "%s"' % item, None)
        try:
            groups.review(item, request.user, form.cleaned_data['note'])
            messages.info(request, "Reviewed. The group is ready for billing.")
        except Refused as refusal:
            messages.error(request, str(refusal))
        return back
    owing = [duty.person for duty in reports.missing(over=False, event__group=item) if duty.group]
    ready = [event for event, _ in events] + list(item.events.filter(state=State.REVIEWED))
    return render(request, 'event_group_review.html', {
        'group': item, 'events': events, 'waiting': waiting, 'form': form, 'owing': owing, 'total': groups.total(ready)})
