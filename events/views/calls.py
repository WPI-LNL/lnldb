"""The pages for calls for crew chief interest. Exec's (``events.make_crew_calls``): making and editing a call, putting
events and groups in it, each card, and moving it from draft to closed. Members': the list and answering. The rules are
in ``events/calls.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from events import calls, crew, interest
from events.forms import (CallAnswerForm, CallChoiceFormSet, CallOptionForm, CallQuestionFormSet, CrewCallForm,
                          OptionQuestionFormSet)
from events.models import CallAnswer, CallChoice, CallOption, CrewCall
from events.signals import tell_group_member
from events.states import AGREED, OFF
from events.tell import link_to, tell
from events.visibility import LISTED
from helpers.challenges import still_here
from helpers.revision import set_revision_comment
from helpers.util import row_id, row_ids

MAKES = calls.MAKES
#: How many events the page to add them lists, the soonest first. The rest are found by name.
MOST_LISTED = 60


@login_required
@permission_required('events.view_events', raise_exception=True)
def call_list(request):
    """Every call for exec; the published and open ones for members, and the closed ones too for an AVP, who reads their
    answers. Newest first."""
    return render(request, 'crew_calls.html', {'calls': calls.readable_calls(request.user),
                                               'makes': request.user.has_perm(MAKES),
                                               'sees_answers': request.user.has_perm('events.see_crew_interest')})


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
        'form': form, 'title': 'Edit call' if call else 'Add call', 'item': call,
        'back_url': call.get_absolute_url() if call else reverse('events:calls')})


@login_required
def call(request, id):
    """One call as exec sees it: its cards with what to know about each, its questions, and its moves. Members go to
    answering it."""
    item = get_object_or_404(CrewCall, pk=id)
    if not request.user.has_perm(MAKES):
        return HttpResponseRedirect(reverse('events:call-answer', args=[item.pk]))
    options = calls.load(item.options.all())
    return render(request, 'crew_call.html', {
        'call': item, 'cards': [calls.card(option) for option in
                                (options if calls.sees_all(request.user) else calls.shown(options))],
        'moves': calls.MOVES[item.state], 'questions': item.questions.all(),
        'answers': item.answers.filter(still_here('person__')).count()})


def _moved(formset):
    """The saved choices that a save gives to another department: a tick was for the old one, so it doesn't carry over."""
    return [form.instance for form in formset.forms if form not in formset.deleted_forms and form.instance.pk
            and 'department' in form.changed_data and isinstance(form.instance, CallChoice)]


def _losing(request, *formsets):
    """What members answered to the lines a save removes or gives to another department, for the page to ask about first: a sentence for each line, and
    their keys, which its button sends back. Nothing once that button was pressed for the same lines. A deactivated
    person's answer counts here, since it would be deleted too."""
    found = {}
    gone = [form.instance for formset in formsets for form in formset.deleted_forms if form.instance.pk]
    for line in gone + [CallChoice.objects.get(pk=line.pk) for formset in formsets for line in _moved(formset)]:
        ticks = isinstance(line, CallChoice)
        count = line.answers.count() if ticks else line.replies.exclude(text='').count()
        if count:
            found['%s%d' % ('c' if ticks else 'q', line.pk)] = '%s: %d %s' % (
                line, count, 'ticked it' if ticks else 'answered it')
    keys = ' '.join(sorted(found))
    return {} if keys == request.POST.get('losing', '') else {'losing': list(found.values()), 'losing_keys': keys}


@login_required
@permission_required(MAKES, raise_exception=True)
def call_questions(request, id):
    """The questions asked once in a call. Each event's own are on its card."""
    item = get_object_or_404(CrewCall, pk=id)
    formset = CallQuestionFormSet(request.POST or None, instance=item)
    losing = {}
    if request.method == 'POST' and formset.is_valid():
        losing = _losing(request, formset)
        if not losing:
            formset.save()
            return HttpResponseRedirect(item.get_absolute_url())
    return render(request, 'crew_call_questions.html', {'call': item, 'formset': formset, **losing})


@login_required
@permission_required(MAKES, raise_exception=True)
def call_add(request, id):
    """Put events and groups in a call. Events in a group are offered as their group."""
    item = get_object_or_404(CrewCall, pk=id)
    asked = request.GET.get('q', '').strip()
    events, group_choices = calls.theirs(request.user, calls.upcoming_events().exclude(call_options__call=item)
                                         .select_related('location'), calls.upcoming_groups().exclude(call_options__call=item))
    if asked:
        events, group_choices = events.filter(event_name__icontains=asked), group_choices.filter(name__icontains=asked)
    if request.method == 'POST':
        added = []
        with transaction.atomic():
            for event in events.filter(pk__in=row_ids(request.POST.getlist('events'))):
                added.append(calls.add(item, event=event))
            for group in group_choices.filter(pk__in=row_ids(request.POST.getlist('groups'))):
                added.append(calls.add(item, group=group))
        if added:
            messages.info(request, "Added %d. Check each card's departments and services." % len(added))
        hidden = [str(option) for option in added if not calls.members_see(option)]
        if hidden:
            messages.warning(request, "Members can't see %s yet, so %s left off their view of the call until they can."
                             % (', '.join(hidden), 'it is' if len(hidden) == 1 else 'they are'))
        return HttpResponseRedirect(item.get_absolute_url())
    return render(request, 'crew_call_add.html', {'call': item, 'events': events[:MOST_LISTED], 'groups': group_choices,
                                                  'more': events.count() > MOST_LISTED,
                                                  'asked': asked, 'listed': LISTED})


def _option_to_change(user, option):
    """A card this maker may change: any for whoever sees every event, else one members see, as on the call."""
    if not calls.sees_all(user) and not calls.members_see(option):
        raise Http404
    return option


@login_required
@permission_required(MAKES, raise_exception=True)
def option_edit(request, id):
    """One card: where it comes, its services and picture, what members tick, and its own questions."""
    option = _option_to_change(request.user, get_object_or_404(CallOption.objects.select_related('call', 'event', 'group'), pk=id))
    data, files = (request.POST, request.FILES) if request.method == 'POST' else (None, None)
    item = calls.item_of(option)
    form = CallOptionForm(data, files, instance=option, events=calls.events_in(item), item=item)
    choices = CallChoiceFormSet(data, instance=option, prefix='choices')
    questions = OptionQuestionFormSet(data, instance=option, prefix='questions')
    losing = {}
    # Each checked whatever the others say, so a page sent back shows all there is to fix
    if request.method == 'POST' and all([form.is_valid(), choices.is_valid(), questions.is_valid()]):
        losing = _losing(request, choices, questions)
        if not losing:
            with transaction.atomic():
                form.save()
                for choice in _moved(choices):
                    choice.answers.clear()
                choices.save()
                questions.save()
            return HttpResponseRedirect(option.call.get_absolute_url() + '#option-%d' % option.pk)
    return render(request, 'crew_call_option.html', {'option': option, 'call': option.call, 'form': form,
                                                     'choices': choices, 'questions': questions, **losing})


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def option_remove(request, id):
    """Take an event or group out of a call."""
    option = _option_to_change(request.user, get_object_or_404(CallOption, pk=id))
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
def answer(request, id):
    """A call as members see it: the cards they can see, and, while it is open, their answer, which they change until
    it closes. Exec sees the same page, to check it. An answer sent after it closed isn't kept, and the page shows what
    was typed."""
    item = get_object_or_404(CrewCall, pk=id)
    if request.method == 'POST' and item.state == CrewCall.CLOSED and request.user.has_perm('events.view_events') \
            and crew.may_be_chief(request.user):
        sent = CallAnswerForm(request.POST, call=item,
                              options=calls.shown(calls.load(item.options.prefetch_related('questions'))))
        return render(request, 'crew_call_late.html', {'call': item, 'typed': sent.typed()}, status=409)
    if not calls.can_read(request.user, item):
        raise Http404  # a draft, or one closed, is not for members
    options = calls.shown(calls.load(item.options.prefetch_related('questions')))
    mine = CallAnswer.objects.filter(call=item, person=request.user).first()
    answers = calls.may_answer(request.user, item)
    form = CallAnswerForm(request.POST if request.method == 'POST' else None, call=item, options=options, answer=mine)
    if request.method == 'POST':
        if not answers:
            raise PermissionDenied
        if form.is_valid():
            form.save(request.user)
            messages.success(request, "Thanks. Exec can see your answer, and you can change it until the call closes.")
            return HttpResponseRedirect(reverse('events:call-answer', args=[item.pk]))
    cards = []
    for option in options:
        card = calls.card(option)
        card['ticks'] = form.ticks_of(option, card['choices']) if answers else []
        card['fields'] = form.fields_of(option) if card['ticks'] else []  # nothing to tick, nothing to ask
        card['new'] = mine is not None and option.added_on > mine.changed_on
        cards.append(card)
    return render(request, 'crew_call_answer.html', {
        'call': item, 'cards': cards, 'form': form, 'answers': answers, 'mine': mine,
        'about_you': form.about_you() if answers else [], 'makes': request.user.has_perm(MAKES),
        'left_off': item.options.count() - len(options)})


def _may_give(user, option):
    """Whether someone may make a card's crew chiefs: on its event, or for a group, on any event and with none of its own
    left out (``calls.shown``), since they go on all of them. ``option`` is one of the page's."""
    if option.event_id:
        return user.has_perm('events.assign_positions', option.event)
    return user.has_perm('events.assign_positions') and not hasattr(option, 'left_out')


@login_required
@permission_required('events.see_crew_interest', raise_exception=True)
def answers(request, id):
    """Who answered a call: for each card and each thing to tick, who ticked it, with what they wrote and what helps to
    choose (``calls.helps_to_choose``), and giving it to one of them; then each person's whole answer. Someone who can't
    see every event finds only the cards members see."""
    item = get_object_or_404(CrewCall, pk=id)
    options = calls.load(item.options.all(), 'positions__person', 'positions__areas')
    if not calls.sees_all(request.user):
        options = calls.shown(options)
    people, by_choice = calls.results(item, options)
    if request.method == 'POST':
        choice = get_object_or_404(CallChoice.objects.select_related('option__event', 'option__group'),
                                   pk=row_id(request.POST.get('choice')), option__call=item,
                                   option__in=options)
        if not _may_give(request.user, next(option for option in options if option.pk == choice.option_id)):
            raise PermissionDenied
        person = next((answer.person for answer, _ in by_choice.get(choice.pk, [])
                       if str(answer.person.pk) == request.POST.get('person')), None)
        if person is None:
            messages.error(request, "Choose someone who ticked it.")
        else:
            try:
                set_revision_comment('%s is crew chief, %s, from %s' % (person, choice, item), None)
                item_of = calls.item_of(choice.option)
                tells = bool(request.POST.get('tell')) and not getattr(item_of, 'is_test', False)
                on_it = item_of.positions.filter(person=person).exists()
                row = calls.give(choice, person, tell=tells)
                if tells and on_it:  # the notice of a crew row (events/signals.py) skips someone on the crew already
                    if choice.option.group_id:
                        tell_group_member(row, item_of)
                    else:
                        job = interest.describe(row)
                        tell([person], '%s for %s' % (job, item_of),
                             "You are %s for %s.\n\n%s" % (job, item_of, link_to(item_of)))
                messages.success(request, "%s is crew chief, %s, for %s.%s" % (
                    person, choice, choice.option, '' if tells else " Nobody has been told."))
                states = {each.state for each in calls.events_of(choice.option)}
                if states <= set(OFF):
                    messages.warning(request, "%s is canceled." % choice.option)
                elif not states <= set(AGREED):
                    messages.warning(request, "%s isn't confirmed yet." % choice.option)
            except calls.Refused as refusal:
                messages.error(request, str(refusal))
        return HttpResponseRedirect(reverse('events:call-answers', args=[item.pk]) + '#option-%d' % choice.option_id)
    cards = [calls.card(option) for option in options]
    helps = calls.helps_to_choose(cards, people, request.user)
    for card in cards:
        card['picks'] = [(choice, [(answer, ticked, helps(answer.person, card, choice))
                                   for answer, ticked in by_choice.get(choice.pk, [])], calls.holders(choice))
                         for choice in card['choices']]
        card['gives'] = _may_give(request.user, card['option'])
    return render(request, 'crew_call_answers.html', {'call': item, 'cards': cards, 'people': people})
