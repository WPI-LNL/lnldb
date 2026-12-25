"""The pages that move an event to its next status: confirm, decline, accept, cancel, review, close, reopen and the
rest. ``events/workflow.py`` decides which moves exist and records them. This module asks for what each needs (a
reason, who called it off). ``events/notices.py`` says who hears.

Confirming and reviewing have pages of their own, because an officer corrects the event while doing them. Declining,
canceling, reopening and *Not ours* have views of their own too (``denial``, ``cancel``, ``reopen``, ``mark_not_ours``).
Everything else is ``step``. All but confirming, reviewing and declining draw ``event_step.html``: one page with the
warnings, a box for a reason and a button.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import prefetch_related_objects
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from reversion import create_revision

from events import clients, pricing, workflow
from events.checkin import last_end
from events.forms import CancelForm, EventApprovalForm, EventDenialForm, EventReviewForm, ReopenForm, StepForm
from events.models import BaseEvent, Event2019, StatusChange
from events.reports import WHO_OWES, with_departments
from events.states import NOT_OFF, REVIEWABLE, SETTLED, UNDECIDED, State
from events.visibility import can_view, is_hidden
from helpers.revision import set_revision_comment

#: What each move is called on its button, and said to do on its page: ``(from, to): (button, sentence)``.
WORDS = {
    (State.EXPECTED, State.REQUESTED): ("The client has asked", "The client has now asked for this event."),
    (State.EXPECTED, State.ACCEPTED): ("Accept", "LNL will do this event. The client hasn't committed yet."),
    (State.REQUESTED, State.ACCEPTED): ("Accept", "LNL will do this event. The client hasn't committed yet."),
    (State.ACCEPTED, State.REQUESTED): ("Back to requested", "LNL hasn't agreed to this event after all."),
    (State.CONFIRMED, State.ACCEPTED): ("Back to accepted", "The client isn't committed to this event after all."),
    (State.CONFIRMED, State.HAPPENED): ("Mark as happened", "The event is over. This happens by itself once its end "
                                                            "has passed."),
    (State.HAPPENED, State.CONFIRMED): ("Back to confirmed", "The event isn't over: it was marked early, or its date "
                                                             "moved."),
    (State.REVIEWED, State.CLOSED): ("Close event", "Closing locks the event, except for reports and hours."),
}


def _detail(event, tab=''):
    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + tab)


def _check(request, event, to, permission):
    """Refuse someone who may not make this move on this event, whatever its status. If they may but the event can't
    go there now, say so and return the page to send them to."""
    if not request.user.has_perm(permission, event) or not can_view(request.user, event):
        raise PermissionDenied
    if to not in workflow.moves(event):
        messages.error(request, "This event is %s, so that can't be done to it now." %
                       event.get_state_display().lower())
        return _detail(event)
    return None


def _move(request, event, to, **details):
    """Make the move and return True, or say why it was refused."""
    try:
        workflow.move(event, to, request.user, **details)
    except workflow.Refused as refusal:
        messages.error(request, str(refusal))
        return False
    return True


def may_cancel(user, event):
    """Officers can cancel any event that hasn't happened. The contact and the client's people can cancel their own until
    it starts; after that they ask LNL."""
    return user.has_perm(workflow.CANCEL) or (
        event.datetime_start > timezone.now() and user.has_perm(workflow.CANCEL, event))


def buttons(user, event):
    """The moves this person can make on this event, for its page: ``{'main': [...], 'more': [...]}``, each a dict of
    ``label``, ``url`` and ``style``. The likely next step is blue and comes first; everything unusual is under
    More."""
    def button(label, url, style='btn-outline-secondary'):
        return {'label': label, 'url': url, 'style': style}

    def page(name):
        return reverse('events:' + name, args=[event.pk])

    def to_state(state):
        return reverse('events:step', args=[event.pk, state.value])

    main, more = [], []
    can = {to for to in workflow.moves(event) if workflow.allowed(user, event, to)}
    state = event.state
    over = last_end(event) < timezone.now()
    answers = more if event.not_ours else main  # nobody is waiting for an answer about one LNL isn't doing
    if state in UNDECIDED and State.CONFIRMED in can:
        answers.append(button('Confirm', page('approve'), 'btn-primary'))
    if state in UNDECIDED and State.ACCEPTED in can:
        answers.append(button('Accept', to_state(State.ACCEPTED), 'btn-outline-primary'))
    if state == State.REQUESTED and State.DECLINED in can:
        answers.append(button('Decline', page('deny'), 'btn-outline-danger'))
    if state in REVIEWABLE and State.REVIEWED in can:
        if state == State.HAPPENED or over:
            main.append(button('Review for billing', page('review'), 'btn-primary'))
        else:
            more.append(button('Review early', page('review')))
    for to in (State.REQUESTED, State.ACCEPTED, State.CONFIRMED, State.HAPPENED):
        if (state, to) in WORDS and to in can and not (to == State.ACCEPTED and state in UNDECIDED):
            more.append(button(WORDS[state, to][0], to_state(to)))
    if state == State.REVIEWED:
        if State.CLOSED in can:
            main.append(button('Close event', to_state(State.CLOSED)))
        # The site-wide permission, which the bill pages check: a client's billing contacts hold it for their own
        # events only. An event on a multi-bill is billed there.
        if (event.kind.billable and not event.group_id and user.has_perm('events.bill_event')
                and not event.multibillings.exists()):
            main.append(button('Create bill', reverse('finance:bill-new', args=[event.pk]),
                               'btn-outline-secondary' if event.billings.exists() else 'btn-primary'))
        before = can - {State.CLOSED}
        if before:
            more.append(button('Undo the review', to_state(before.pop())))
    if state == State.CANCELLED and State.REVIEWED in can:
        more.append(button('Bill cancellation costs', page('review')))
    if state in SETTLED and user.has_perm(workflow.REOPEN, event):
        more.append(button('Reopen', page('reopen')))
    if workflow.can_become_not_ours(event) and user.has_perm('events.edit_event_flags'):
        more.append(button('Not ours, keep on calendar', page('not-ours')))
    if State.CANCELLED in can and state != State.REVIEWED and may_cancel(user, event):
        more.append(dict(button('Cancel event', page('cancel')), danger=True))
    return {'main': main, 'more': more}


def _cautions_once_saved(event, form):
    """What confirming would warn about with the clients on the form saved: a try, always undone, and kept out of the
    event's history."""
    with create_revision(manage_manually=True), transaction.atomic():
        form.save()
        cautions = workflow.warnings_for(event, State.CONFIRMED)
        transaction.set_rollback(True)
    return cautions


def _confirm(request, event, form, step_form, cautions):
    """Confirm the event and save what the officer corrected on the way, then say so and return where to go next."""
    with transaction.atomic():
        set_revision_comment("Approved", form)
        # The move first, so one that is refused leaves the event as it was
        moved = _move(request, event, State.CONFIRMED, note=step_form.cleaned_data['note'],
                      keep_hidden=step_form.cleaned_data['keep_hidden'], cautions=cautions)
        if moved:
            form.save()
    if not moved:
        return _detail(event)
    # Exec are told (events/notices.py). The client isn't.
    messages.info(request, "Confirmed. The client isn't told automatically, so tell them the good news.")
    if 'org' in form.changed_data and clients.not_members_of(event, request.user):
        return HttpResponseRedirect(reverse('events:add-to-clients', args=[event.pk]))
    return _detail(event)


@login_required
@permission_required('events.approve_event', raise_exception=True)
def approval(request, id):
    """Confirm an event: both sides are committed. The officer can correct the times and clients first; the services
    are listed, with a link to their own page. The event then shows to whoever its kind says, unless it is kept hidden or
    an officer chose before."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.CONFIRMED, workflow.APPROVE)
    if refused:
        return refused
    if event.state == State.HAPPENED:
        return HttpResponseRedirect(reverse('events:step', args=[event.pk, State.CONFIRMED.value]))
    if event.state not in UNDECIDED:
        return HttpResponseRedirect(reverse('events:reopen', args=[event.pk]))
    is_event2019 = isinstance(event, Event2019)
    context = {'msg': "Confirm event", 'event': event, 'is_event2019': is_event2019}
    if is_event2019:
        context['services'] = event.serviceinstance_set.select_related('service__category')

    if request.method == 'POST':
        form = EventApprovalForm(request.POST, instance=event)
        step_form = StepForm(request.POST, confirming=event)
        if form.is_valid() and form.held_back(request):
            event = context['event'] = BaseEvent.objects.get(pk=event.pk)  # as saved, without what was typed
            again = EventApprovalForm(instance=event)
            context.update(form=again, step_form=step_form, changed_since=again.put_back(form),
                           cautions=workflow.warnings_for(event, State.CONFIRMED))
            return render(request, 'form_crispy_approval.html', context, status=409)
        if form.is_valid() and step_form.is_valid():
            cautions = _cautions_once_saved(event, form)  # asked again, now that the form may name the clients
            if not step_form.needs_reason(cautions):
                return _confirm(request, event, form, step_form, cautions)
            context['cautions'] = cautions
        else:  # the warnings stay on the page while a box is being fixed
            context['cautions'] = workflow.warnings_for(event, State.CONFIRMED)
        # What to fix can be far down the page, which opens again at its top.
        messages.warning(request, 'Not confirmed yet. Check the form and try again.')
    else:
        _warn_about_client(request, event)
        cautions = workflow.warnings_for(event, State.CONFIRMED)
        form = EventApprovalForm(instance=event)
        step_form = StepForm(confirming=event, cautions=cautions)
        context['cautions'] = cautions
    context.update(form=form, step_form=step_form)
    return render(request, 'form_crispy_approval.html', context)


def _warn_about_client(request, event):
    """Warn about the client's other events whose latest bill isn't paid (a corrected one counts, not the bill it
    replaced), and about a delinquent client."""
    from finance.calculators import latest_bills
    theirs = BaseEvent.objects.filter(NOT_OFF, org__in=event.org.all(), kind__counts_in_stats=True) \
        .exclude(state=State.CLOSED).values_list('pk', flat=True)
    unpaid_events = BaseEvent.objects.filter(
        pk__in=[pk for pk, bill in latest_bills(theirs).items() if bill.date_paid is None])
    # Name only the events this officer may see; the rest are counted, not named (#426).
    named, hidden = [], 0
    for unpaid in unpaid_events:
        if is_hidden(unpaid) and not request.user.has_perm('events.view_hidden_event', unpaid):
            hidden += 1
        else:
            named.append(str(unpaid))
    if hidden:
        named.append("%d hidden event%s" % (hidden, "" if hidden == 1 else "s"))
    if event.org.exists() and named:
        messages.warning(request, "This client has unpaid bills for: %s" % ", ".join(named))
    for org in event.org.filter(delinquent=True):
        messages.warning(request, '%s is marked delinquent: it has long-unpaid bills it should pay before you '
                                  'confirm this event.' % org)


@login_required
def denial(request, id):
    """Decline a request: LNL says no, before it has said yes. The client is told by a person, not the site."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.DECLINED, workflow.DECLINE)
    if refused:
        return refused
    form = EventDenialForm(request.POST or None, instance=event)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Denied", form)
        reason = form.cleaned_data['cancelled_reason'] or ''
        if _move(request, event, State.DECLINED, note=reason):
            messages.info(request, 'Declined. Let the client know yourself.')
        return _detail(event)
    return render(request, 'form_crispy.html', {'msg': "Decline event", 'form': form})


def _reviewed_words(event, free):
    """What to say once an event is reviewed: what happens to it next. ``free`` is that it is billable and comes to
    $0."""
    if event.group_id and event.kind.billable:
        return "Reviewed. It is billed with its group, once the whole group is reviewed."
    if free:
        return "Reviewed. It comes to $0, so it needs no bill and will close by itself once it's over."
    if event.kind.billable:
        return 'Reviewed. It is ready for billing.'
    return "Reviewed. It isn't billed, so it will close by itself once it's over."


@login_required
def review(request, id):
    """Review an event for billing. Also reviews one before it is over, and bills what a canceled one still owes;
    both ask for a reason. An event that comes to $0 needs no bill and closes by itself. One in a group is usually reviewed
    with it, and is billed with it either way."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.REVIEWED, workflow.REVIEW)
    if refused:
        return refused
    if event.state == State.CLOSED:
        return HttpResponseRedirect(reverse('events:reopen', args=[event.pk]))
    cancelled = event.state == State.CANCELLED
    if request.method != 'POST':
        prefetch_related_objects([event], *WHO_OWES)
    # The save reads the price too, for its warnings and to see whether anything is owed, and changes no line of it
    pricing.load([event])
    cautions = workflow.warnings_for(event, State.REVIEWED)
    form = EventReviewForm(request.POST or None, instance=event, event=event, cautions=cautions)
    free = event.kind.billable and event.cost_total == 0
    changed_since = None
    if request.method == 'POST' and form.is_valid() and form.held_back(request):
        event = BaseEvent.objects.get(pk=event.pk)  # as saved, without what was typed
        pricing.load([event])
        sent, form = form, EventReviewForm(instance=event, event=event, cautions=cautions)
        changed_since = form.put_back(sent)
    elif request.method == 'POST' and form.is_valid():
        if cancelled and free:
            messages.info(request, "Nothing is owed on it, so it stays canceled.")
            return _detail(event, '#billing')
        with transaction.atomic():
            set_revision_comment("Cancellation costs reviewed for billing" if cancelled else "Reviewed for billing",
                                 form)
            # The move first, so one that is refused leaves the event as it was
            moved = _move(request, event, State.REVIEWED, note=form.cleaned_data['note'], cautions=cautions)
            if moved:
                form.save()
        if moved:
            messages.info(request, _reviewed_words(event, free))
        return _detail(event, '#billing')
    if form.errors:  # far down the page on a phone, which opens again at its top
        messages.warning(request, 'Not reviewed yet. Check the form and try again.')
    return render(request, 'event_review.html', {
        'h2': "Bill cancellation costs" if cancelled else "Review event for billing", 'event': event,
        'reports': with_departments(event.submitted_reports),
        'formset': form, 'cautions': cautions, 'free': free and not event.group_id, 'cancelled': cancelled,
        'changed_since': changed_since}, status=409 if changed_since else 200)


@login_required
def cancel(request, id):
    """Call an event off. An officer can cancel any event before it has happened. The contact and the client's people
    can cancel their own until it starts (``may_cancel``), and then the VP is told."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.CANCELLED, workflow.CANCEL)
    if refused:
        return refused
    if not may_cancel(request.user, event):
        messages.error(request, "This event has started, so ask LNL to cancel it.")
        return _detail(event)
    officer = request.user.has_perm(workflow.CANCEL)
    form = CancelForm(request.POST or None, officer=officer)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Canceled", None)
        reason = form.cleaned_data['note']
        who = form.cleaned_data['called_off_by'] if officer else StatusChange.CLIENT
        if not _move(request, event, State.CANCELLED, note=reason, called_off_by=who):
            return _detail(event)
        messages.info(request, 'Event canceled. Let the client know yourself.' if officer and who == StatusChange.LNL
                      else 'Event canceled.')
        return _detail(event)
    return render(request, 'event_step.html', {
        'title': "Cancel event", 'event': event, 'form': form, 'danger': True, 'button': "Cancel event",
        'skip': "Keep the event",
        'sentence': "Canceling calls the event off. It stays on members' pages, marked canceled."})


@login_required
def reopen(request, id):
    """Reopen a closed event (back to reviewed), or bring back a canceled or declined one (to the status it had, or
    an earlier one). The people assigned to an event that is back on are told."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm(workflow.REOPEN, event) or not can_view(request.user, event):
        raise PermissionDenied
    if event.state not in SETTLED:
        messages.error(request, "Only a closed, canceled or declined event can be reopened.")
        return _detail(event)
    was_closed = event.state == State.CLOSED
    choices = [State.REVIEWED] if was_closed else workflow.reopen_choices(event)
    form = ReopenForm(request.POST or None, choices=choices)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Reopened", None)
        cautions = workflow.warnings_for(event, form.cleaned_data['to'])
        if _move(request, event, form.cleaned_data['to'], note=form.cleaned_data['note'], cautions=cautions):
            messages.info(request, "Reopened. It is %s again." % event.get_state_display().lower())
        return _detail(event)
    return render(request, 'event_step.html', {
        'title': "Reopen event", 'event': event, 'form': form, 'button': "Reopen event",
        'cautions': workflow.warnings_for(event, choices[0]),
        'sentence': "It goes back to reviewed, and can be changed again." if was_closed else
                    "It goes back to the status it had, unless you pick an earlier one."})


#: The moves whose page asks for more than a note.
OWN_PAGES = {State.DECLINED: 'deny', State.REVIEWED: 'review', State.CANCELLED: 'cancel'}


@login_required
def step(request, id, to):
    """Any other move: a page with what it does, the warnings and a box for a note."""
    event = get_object_or_404(BaseEvent, pk=id)
    if to not in State.values:
        raise PermissionDenied
    to = State(to)
    permission = workflow.moves(event).get(to)
    if permission is None:
        return _check(request, event, to, 'events.view_events') or _detail(event)
    if not request.user.has_perm(permission, event) or not can_view(request.user, event):
        raise PermissionDenied
    undoing = event.state == State.REVIEWED and to != State.CLOSED
    if not undoing:
        if event.state in (State.CLOSED, State.DECLINED) or (event.state == State.CANCELLED and to != State.REVIEWED):
            return HttpResponseRedirect(reverse('events:reopen', args=[event.pk]))
        if to in OWN_PAGES:
            return HttpResponseRedirect(reverse('events:' + OWN_PAGES[to], args=[event.pk]))
        if to == State.CONFIRMED and event.state in UNDECIDED:
            return HttpResponseRedirect(reverse('events:approve', args=[event.pk]))
        title, sentence = WORDS[event.state, to]
        cautions = workflow.warnings_for(event, to)
    else:
        title, cautions = "Undo the review", []
        sentence = "It goes back to %s. If the review recorded that no bill is needed, that is taken back too." % \
            to.label.lower()
    form = StepForm(request.POST or None, cautions=cautions, reason_required=undoing)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Closed" if to == State.CLOSED else "Status changed to %s" % to.label, None)
        if _move(request, event, to, note=form.cleaned_data['note'], cautions=cautions):
            messages.info(request, "It is now %s." % to.label.lower())
        return _detail(event)
    return render(request, 'event_step.html', {'title': title, 'sentence': sentence, 'event': event, 'form': form,
                                               'cautions': cautions, 'button': title})


@login_required
@permission_required('events.edit_event_flags', raise_exception=True)
def mark_not_ours(request, id):
    """The client hired someone else, but the event still happens: keep it on the calendar as a placeholder."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    if not workflow.can_become_not_ours(event):
        messages.error(request, "Only an event LNL hasn't agreed to can be marked as not ours.")
        return _detail(event)
    form = StepForm(request.POST or None, reason_required=True)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Not ours, kept on the calendar", None)
        workflow.not_ours(event, request.user, form.cleaned_data['note'])
        messages.info(request, "Kept on the calendar as a %s." % str(event.kind).lower())
        return _detail(event)
    return render(request, 'event_step.html', {
        'title': "Not ours, keep on calendar", 'event': event, 'form': form, 'button': "Keep on the calendar",
        'sentence': "For an event that still happens without LNL, such as when the client hired someone else. It drops "
                    "off the crew and billing lists, and next year's search finds it with your reason."})
