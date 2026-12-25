"""The pages for calls for crew chief interest. Exec's (``events.make_crew_calls``): making and editing a call, putting
events and groups in it, each card, and moving it from draft to closed. Members': the list and answering. The rules are
in ``events/calls.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from data.views import serve_file
from events import calls
from events import slides as slide_pictures
from events.forms import CallAnswerForm, CallChoiceFormSet, CallOptionForm, CallQuestionFormSet, CrewCallForm, OptionQuestionFormSet
from events.models import CallAnswer, CallChoice, CallOption, CrewCall
from events.states import State
from events.visibility import LISTED
from helpers.revision import set_revision_comment

MAKES = calls.MAKES


@login_required
@permission_required('events.view_events', raise_exception=True)
def call_list(request):
    """Every call for exec; the published and open ones for members. Newest first."""
    return render(request, 'crew_calls.html', {'calls': calls.readable_calls(request.user),
                                               'makes': request.user.has_perm(MAKES)})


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
def call(request, id):
    """One call as exec sees it: its cards with what to know about each, its questions, and its moves. Members go to
    answering it."""
    item = get_object_or_404(CrewCall, pk=id)
    if not request.user.has_perm(MAKES):
        return HttpResponseRedirect(reverse('events:call-answer', args=[item.pk]))
    options = item.options.select_related('event__location', 'group__location').prefetch_related('event__org')
    return render(request, 'crew_call.html', {
        'call': item, 'cards': [calls.card(option) for option in options], 'moves': calls.MOVES[item.state],
        'questions': item.questions.all(), 'answers': item.answers.count()})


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
                                                  'asked': asked, 'listed': LISTED})


@login_required
@permission_required(MAKES, raise_exception=True)
def option_edit(request, id):
    """One card: where it comes, its services and picture, what members tick, and its own questions."""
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
def picture(request, id):
    """A card's picture, for whoever can see the card."""
    option = get_object_or_404(CallOption, pk=id)
    if not option.picture:
        raise Http404
    if not calls.can_see_picture(request.user, option):
        raise PermissionDenied
    return serve_file(request, option.picture)



@login_required
def answer(request, id):
    """A call as members see it: the cards they can see, and, while it is open, their answer, which they change until
    it closes. Exec sees the same page, to check it."""
    item = get_object_or_404(CrewCall, pk=id)
    if not calls.can_read(request.user, item):
        raise Http404  # a draft, or one closed, is not for members
    options = calls.shown(item.options.select_related('event__location', 'group__location')
                          .prefetch_related('event__org', 'questions', 'choices'))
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


@login_required
@permission_required('events.see_crew_interest', raise_exception=True)
def answers(request, id):
    """Who answered a call: for each card and each thing to tick, who ticked it, with what they wrote, and giving it
    to one of them; then each person's whole answer."""
    item = get_object_or_404(CrewCall, pk=id)
    people, by_choice = calls.results(item)
    if request.method == 'POST':
        choice = get_object_or_404(CallChoice.objects.select_related('option__event', 'option__group'),
                                   pk=request.POST.get('choice'), option__call=item)
        event = choice.option.event
        if not request.user.has_perm('events.assign_positions', event) if event else \
                not request.user.has_perm('events.assign_positions'):
            raise PermissionDenied
        person = next((answer.person for answer, _ in by_choice.get(choice.pk, [])
                       if str(answer.person.pk) == request.POST.get('person')), None)
        if person is None:
            messages.error(request, "Choose someone who ticked it.")
        else:
            try:
                set_revision_comment('%s is crew chief, %s, from %s' % (person, choice, item), None)
                calls.give(choice, person, tell=bool(request.POST.get('tell')))
                messages.success(request, "%s is crew chief, %s, for %s.%s" % (
                    person, choice, choice.option, '' if request.POST.get('tell') else " Nobody has been told."))
                if any(each.state != State.CONFIRMED for each in calls.events_of(choice.option)):
                    messages.warning(request, "%s isn't confirmed yet." % choice.option)
            except calls.Refused as refusal:
                messages.error(request, str(refusal))
        return HttpResponseRedirect(reverse('events:call-answers', args=[item.pk]) + '#option-%d' % choice.option_id)
    cards = []
    for option in item.options.select_related('event__location', 'group__location').prefetch_related('event__org'):
        card = calls.card(option)
        card['picks'] = [(choice, by_choice.get(choice.pk, []), calls.holders(choice)) for choice in card['choices']]
        card['gives'] = request.user.has_perm('events.assign_positions', option.event) if option.event_id \
            else request.user.has_perm('events.assign_positions')
        cards.append(card)
    return render(request, 'crew_call_answers.html', {'call': item, 'cards': cards, 'people': people})


def _shown_cards(item):
    """The cards members see, in the call's order, for the slides."""
    options = item.options.select_related('event__location', 'group__location').prefetch_related('event__org')
    return [calls.card(option) for option in calls.shown(options)]


@login_required
def slides(request, id):
    """A call's slides full screen, one under another, for the general body meeting or to look at before it. Only the
    cards members see."""
    item = get_object_or_404(CrewCall, pk=id)
    if not calls.can_read(request.user, item):
        raise Http404
    return render(request, 'crew_call_slides.html', {'call': item, 'cards': _shown_cards(item),
                                                     'makes': request.user.has_perm(MAKES)})


@login_required
def slide(request, id):
    """One card's slide, as a picture."""
    option = get_object_or_404(CallOption.objects.select_related('call', 'event__location', 'group__location'), pk=id)
    if not calls.can_see_picture(request.user, option):
        raise PermissionDenied
    return HttpResponse(slide_pictures.draw(calls.card(option)), content_type='image/png')


@login_required
@permission_required(MAKES, raise_exception=True)
def slides_zip(request, id):
    """Every slide as a picture, in a zip file, to paste into the meeting's deck."""
    item = get_object_or_404(CrewCall, pk=id)
    response = HttpResponse(slide_pictures.deck(_shown_cards(item)), content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="%s-slides.zip"' % (slugify(item.title) or 'call')
    return response
