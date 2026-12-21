"""Exec's pages for calls for crew chief interest: the list, making and editing a call, putting events and groups in
it, each card, and moving it from draft to closed. The rules are in ``events/calls.py``. Everything here takes
``events.make_crew_calls``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from data.views import serve_file
from events import calls
from events.forms import CallChoiceFormSet, CallOptionForm, CallQuestionFormSet, CrewCallForm, OptionQuestionFormSet
from events.models import CallOption, CrewCall

MAKES = 'events.make_crew_calls'


@login_required
@permission_required(MAKES, raise_exception=True)
def call_list(request):
    """Every call, newest first."""
    return render(request, 'crew_calls.html', {'calls': CrewCall.objects.all()})


@login_required
@permission_required(MAKES, raise_exception=True)
def call_edit(request, id=None):
    """Make a call, or change its title, introduction and closing time."""
    call = get_object_or_404(CrewCall, pk=id) if id else None
    form = CrewCallForm(request.POST or None, instance=call)
    if request.method == 'POST' and form.is_valid():
        call = form.save() if call else calls.start(request.user, form.save(commit=False))
        return HttpResponseRedirect(call.get_absolute_url())
    return render(request, 'event_group_form.html', {
        'form': form, 'title': 'Edit %s' % call if call else 'New call for crew chiefs',
        'back_url': call.get_absolute_url() if call else reverse('events:calls')})


@login_required
@permission_required(MAKES, raise_exception=True)
def call(request, id):
    """One call as exec sees it: its cards with what to know about each, its questions, and its moves."""
    item = get_object_or_404(CrewCall, pk=id)
    options = item.options.select_related('event__location', 'group__location').prefetch_related('event__org')
    return render(request, 'crew_call.html', {
        'call': item, 'cards': [calls.card(option) for option in options], 'moves': calls.MOVES[item.state],
        'questions': item.questions.all()})


@login_required
@permission_required(MAKES, raise_exception=True)
def call_questions(request, id):
    """The questions asked once in a call. Each event's own are on its card."""
    item = get_object_or_404(CrewCall, pk=id)
    formset = CallQuestionFormSet(request.POST or None, instance=item)
    if request.method == 'POST' and formset.is_valid():
        formset.save()
        return HttpResponseRedirect(item.get_absolute_url())
    return render(request, 'crew_call_questions.html', {'call': item, 'formset': formset})


@login_required
@permission_required(MAKES, raise_exception=True)
def call_add(request, id):
    """Put events and groups in a call. Events in a group are offered as their group."""
    item = get_object_or_404(CrewCall, pk=id)
    asked = request.GET.get('q', '').strip()
    events = calls.upcoming_events().exclude(call_options__call=item).select_related('location')
    groups = calls.upcoming_groups().exclude(call_options__call=item)
    if asked:
        events, groups = events.filter(event_name__icontains=asked), groups.filter(name__icontains=asked)
    if request.method == 'POST':
        added = []
        with transaction.atomic():
            for event in events.filter(pk__in=request.POST.getlist('events')):
                added.append(calls.add(item, event=event))
            for group in groups.filter(pk__in=request.POST.getlist('groups')):
                added.append(calls.add(item, group=group))
        if added:
            messages.info(request, "Added %d. Check each card's departments and services." % len(added))
        hidden = [str(option) for option in added if not calls.members_see(option)]
        if hidden:
            messages.warning(request, "Members can't see %s yet, so %s left off their view of the call until they can."
                             % (', '.join(hidden), 'it is' if len(hidden) == 1 else 'they are'))
        return HttpResponseRedirect(item.get_absolute_url())
    return render(request, 'crew_call_add.html', {'call': item, 'events': events[:60], 'groups': groups,
                                                  'asked': asked})


@login_required
@permission_required(MAKES, raise_exception=True)
def option_edit(request, id):
    """One card: where it comes, its services, picture and text box, what members tick, and its own questions."""
    option = get_object_or_404(CallOption.objects.select_related('call', 'event', 'group'), pk=id)
    data, files = (request.POST, request.FILES) if request.method == 'POST' else (None, None)
    form = CallOptionForm(data, files, instance=option, events=calls.events_of(option))
    choices = CallChoiceFormSet(data, instance=option, prefix='choices')
    questions = OptionQuestionFormSet(data, instance=option, prefix='questions')
    if request.method == 'POST' and form.is_valid() and choices.is_valid() and questions.is_valid():
        with transaction.atomic():
            form.save()
            choices.save()
            questions.save()
        return HttpResponseRedirect(option.call.get_absolute_url() + '#option-%d' % option.pk)
    return render(request, 'crew_call_option.html', {'option': option, 'call': option.call, 'form': form,
                                                     'choices': choices, 'questions': questions})


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def option_remove(request, id):
    """Take an event or group out of a call."""
    option = get_object_or_404(CallOption, pk=id)
    option.delete()
    messages.info(request, "Took %s out of the call." % option)
    return HttpResponseRedirect(option.call.get_absolute_url())


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def call_move(request, id, to):
    """Publish, open, close or reopen a call."""
    item = get_object_or_404(CrewCall, pk=id)
    try:
        calls.move(item, to)
        messages.success(request, "The call is %s." % item.get_state_display().lower())
    except calls.Refused as refusal:
        messages.error(request, str(refusal))
    return HttpResponseRedirect(item.get_absolute_url())


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def call_delete(request, id):
    """Delete a call while it is a draft. Once published it is kept, with its answers."""
    item = get_object_or_404(CrewCall, pk=id)
    if item.state != CrewCall.DRAFT:
        messages.error(request, "Only a draft can be deleted. A published call is kept.")
        return HttpResponseRedirect(item.get_absolute_url())
    item.delete()
    messages.info(request, "Deleted %s." % item)
    return HttpResponseRedirect(reverse('events:calls'))


@login_required
@permission_required(MAKES, raise_exception=True)
def picture(request, id):
    """A card's picture."""
    option = get_object_or_404(CallOption, pk=id)
    if not option.picture:
        raise Http404
    return serve_file(request, option.picture)

