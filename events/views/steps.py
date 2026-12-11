"""The pages that move an event to its next status: confirm, decline, accept, cancel, review, close, reopen and the
rest. ``events/workflow.py`` decides which moves exist and records them. This module asks for what each needs (a
reason, who called it off) and tells whoever should hear.

Confirming and reviewing have pages of their own, because an officer corrects the event while doing them. Everything
else is ``step``: one page with the warnings, a box for a reason and a button.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from emails.generators import DefaultLNLEmailGenerator as DLEG
from events import workflow
from events.forms import (CancelForm, EventApprovalForm, EventDenialForm, EventReviewForm, ReopenForm,
                          ServiceInstanceForm, StepForm)
from events.models import BaseEvent, Event2019, ServiceInstance, StatusChange
from events.states import NOT_OFF, UNDECIDED, State
from events.visibility import is_hidden
from helpers.revision import set_revision_comment
from helpers.util import curry_class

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
    if not request.user.has_perm(permission, event):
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


def buttons(user, event):
    """The moves this person can make on this event, for its page: ``{'main': [...], 'more': [...]}``, each a dict of
    ``label``, ``url`` and ``style``. The likely next step is blue and comes first; everything unusual is under
    More."""
    def button(label, url, style='btn-outline-secondary'):
        return {'label': label, 'url': url, 'style': style}

    def page(name):
        return reverse('events:' + name, args=[event.pk])

    main, more = [], []
    can = {to for to in workflow.moves(event) if workflow.allowed(user, event, to)}
    state = event.state
    over = event.datetime_end < timezone.now()
    if state in UNDECIDED and State.CONFIRMED in can:
        main.append(button('Confirm', page('approve'), 'btn-primary'))
    if state in UNDECIDED and State.ACCEPTED in can:
        main.append(button('Accept', reverse('events:step', args=[event.pk, State.ACCEPTED.value]),
                           'btn-outline-primary'))
    if state == State.REQUESTED and State.DECLINED in can:
        main.append(button('Decline', page('deny'), 'btn-outline-danger'))
    if state in (State.CONFIRMED, State.HAPPENED) and State.REVIEWED in can:
        if state == State.HAPPENED or over:
            main.append(button('Review for billing', page('review'), 'btn-primary'))
        else:
            more.append(button('Review early', page('review')))
    for to in (State.REQUESTED, State.ACCEPTED, State.CONFIRMED, State.HAPPENED):
        if (state, to) in WORDS and to in can and not (to == State.ACCEPTED and state in UNDECIDED):
            more.append(button(WORDS[state, to][0], reverse('events:step', args=[event.pk, to.value])))
    if state == State.REVIEWED:
        if State.CLOSED in can:
            main.append(button('Close event', reverse('events:step', args=[event.pk, State.CLOSED.value])))
        before = can - {State.CLOSED}
        if before:
            more.append(button('Undo the review', reverse('events:step', args=[event.pk, before.pop().value])))
    if state == State.CANCELLED and State.REVIEWED in can:
        more.append(button('Bill cancellation costs', page('review')))
    if state in (State.CLOSED, State.CANCELLED, State.DECLINED) and user.has_perm(workflow.REOPEN, event):
        more.append(button('Reopen', page('reopen')))
    if workflow.can_become_not_ours(event) and user.has_perm('events.edit_event_flags'):
        more.append(button('Not ours, keep on calendar', page('not-ours')))
    if State.CANCELLED in can and state != State.REVIEWED:
        more.append(dict(button('Cancel event', page('cancel')), danger=True))
    return {'main': main, 'more': more}


def tell_crew(event, subject, body):
    """Tell everyone in a position on an event or signed up for it, without showing them each other's addresses. A test
    tells nobody."""
    crew = sorted({row.person.email for row in [*event.positions.filter(person__isnull=False).select_related('person'),
                                                *event.signups.select_related('person')] if row.person.email})
    if crew and not event.is_test:
        DLEG(subject=subject, to_emails=[], bcc=crew, body=body).send()


def _when(event):
    return timezone.localtime(event.datetime_start).strftime('%A, %B %d, %Y').replace(' 0', ' ')


@login_required
@permission_required('events.approve_event', raise_exception=True)
def approval(request, id):
    """Confirm an event: both sides are committed. The officer can correct the times, clients and services first. The
    event then shows to whoever its kind says, unless it is kept hidden or an officer chose before."""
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
    services_formset = None
    if is_event2019:
        mk_serviceinstance_formset = inlineformset_factory(BaseEvent, ServiceInstance, extra=3, exclude=[])
        mk_serviceinstance_formset.form = curry_class(ServiceInstanceForm, event=event)

    if request.method == 'POST':
        form = EventApprovalForm(request.POST, instance=event)
        step_form = StepForm(request.POST, confirming=event)
        if is_event2019:
            services_formset = mk_serviceinstance_formset(request.POST, request.FILES, instance=event)
        if form.is_valid() and step_form.is_valid() and (services_formset is None or services_formset.is_valid()):
            with transaction.atomic():
                form.save()
                if services_formset is not None:
                    services_formset.save()
                # Asked again now that the clients on the form are saved.
                cautions = workflow.warnings_for(event, State.CONFIRMED)
                ask_why = step_form.needs_reason(cautions)
                if ask_why:
                    transaction.set_rollback(True)
                else:
                    set_revision_comment("Approved", form)
                    moved = _move(request, event, State.CONFIRMED, note=step_form.cleaned_data['note'],
                                  keep_hidden=step_form.cleaned_data['keep_hidden'])
            if not ask_why:
                if moved:
                    # Tell the officer, and email the VP. The client is not emailed automatically.
                    messages.info(request, "Confirmed. The client isn't told automatically, so please give them the "
                                           "good news!")
                    DLEG(subject="Event Approved", to_emails=[settings.EMAIL_TARGET_VP_DB],
                         body='"%s" has been approved!' % event.event_name).send()
                return _detail(event)
            context['cautions'] = cautions
    else:
        _warn_about_client(request, event)
        cautions = workflow.warnings_for(event, State.CONFIRMED)
        form = EventApprovalForm(instance=event)
        step_form = StepForm(confirming=event, cautions=cautions)
        context['cautions'] = cautions
        if is_event2019:
            services_formset = mk_serviceinstance_formset(instance=event)
    context.update(form=form, step_form=step_form)
    if is_event2019:
        context['services_formset'] = services_formset
    return render(request, 'form_crispy_approval.html', context)


def _warn_about_client(request, event):
    """Warn about the client's other events that were billed and never paid, and about a delinquent client."""
    unpaid_events = BaseEvent.objects.filter(org__in=event.org.all()) \
        .exclude(billings__date_paid__isnull=False) \
        .filter(NOT_OFF, billings__date_billed__isnull=False, kind__counts_in_stats=True).exclude(state=State.CLOSED) \
        .distinct()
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
        messages.warning(request, "Organization has unbilled events: %s" % ", ".join(named))
    for org in event.org.filter(delinquent=True):
        messages.warning(request, "The client '%s' has been marked as delinquent. This means that the client has one "
                                  "or more long-outstanding bills which they should be required to pay before you "
                                  "confirm this event." % org)


@login_required
def denial(request, id):
    """Decline a request: LNL says no, before it has said yes. Can email the reason to the contact."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.DECLINED, workflow.DECLINE)
    if refused:
        return refused
    form = EventDenialForm(request.POST or None, instance=event)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Denied", form)
        reason = form.cleaned_data['cancelled_reason'] or ''
        if _move(request, event, State.DECLINED, note=reason):
            if event.contact and event.contact.email and form.cleaned_data['send_email']:
                DLEG(subject="Event Denied", to_emails=[event.contact.email], bcc=[settings.EMAIL_TARGET_VP_DB],
                     body='Sorry, but your event "%s" has been denied. \n Reason: "%s"' % (
                         event.event_name, reason)).send()
                messages.info(request, 'Declined. The contact has been emailed.')
            elif not event.contact or not event.contact.email:
                messages.info(request, 'Declined. No contact info on file for denial. Please give them the bad news.')
            else:
                messages.info(request, 'Declined. No email sent.')
        return _detail(event)
    return render(request, 'form_crispy.html', {'msg': "Decline event", 'form': form})


@login_required
def review(request, id):
    """Review an event for billing. Also reviews one before it is over, and bills what a cancelled one still owes;
    both ask for a reason. An event that comes to $0 needs no bill and closes by itself."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.REVIEWED, workflow.REVIEW)
    if refused:
        return refused
    if event.state == State.CLOSED:
        return HttpResponseRedirect(reverse('events:reopen', args=[event.pk]))
    cancelled = event.state == State.CANCELLED
    cautions = workflow.warnings_for(event, State.REVIEWED)
    form = EventReviewForm(request.POST or None, instance=event, event=event, cautions=cautions)
    free = event.kind.billable and event.cost_total == 0
    if request.method == 'POST' and form.is_valid():
        if cancelled and free:
            messages.info(request, "Nothing is owed on it, so it stays cancelled.")
            return _detail(event, '#billing')
        with transaction.atomic():
            form.save()
            set_revision_comment("Cancellation costs reviewed for billing" if cancelled else "Reviewed for billing",
                                 form)
            moved = _move(request, event, State.REVIEWED, note=form.cleaned_data['note'])
        if moved:
            if free:
                messages.info(request, "Reviewed. It comes to $0, so it needs no bill and will close by itself.")
            elif event.kind.billable:
                messages.info(request, 'Event has been reviewed and is ready for billing!')
            else:
                messages.info(request, "Reviewed. It isn't billed, so it will close by itself.")
        return _detail(event, '#billing')
    return render(request, 'event_review.html', {
        'h2': "Bill cancellation costs" if cancelled else "Review event for billing", 'event': event,
        'formset': form, 'cautions': cautions, 'free': free, 'cancelled': cancelled})


@login_required
def cancel(request, id):
    """Call an event off. An officer can cancel any event before it has happened. The contact and the client's people
    can cancel their own, and then the VP is told."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.CANCELLED, workflow.CANCEL)
    if refused:
        return refused
    officer = request.user.has_perm(workflow.CANCEL)
    form = CancelForm(request.POST or None, officer=officer)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Cancelled", None)
        reason = form.cleaned_data['note']
        who = form.cleaned_data['called_off_by'] if officer else StatusChange.CLIENT
        if not _move(request, event, State.CANCELLED, note=reason, called_off_by=who):
            return _detail(event)
        tell_crew(event, "Event Cancelled: %s" % event.event_name,
                   '"%s", on %s, has been cancelled. You are still listed on it in case it is reopened.' % (
                       event.event_name, _when(event)))
        if not officer:
            DLEG(subject="Event Cancelled by the client", to_emails=[settings.EMAIL_TARGET_VP_DB],
                 body='%s cancelled "%s", on %s.%s' % (request.user, event.event_name, _when(event),
                                                       '\nReason: %s' % reason if reason else '')).send()
        if officer and form.cleaned_data['notify'] and event.contact and event.contact.email:
            body = 'The event "%s" has been cancelled by %s. If this is incorrect, please contact our vice president ' \
                   'at lnl-vp@wpi.edu' % (event.event_name, request.user)
            body += " or try them at %s." % request.user.email if request.user.email else "."
            DLEG(subject="Event Cancelled", to_emails=[event.contact.email], body=body,
                 bcc=[settings.EMAIL_TARGET_VP]).send()
            messages.info(request, 'Event cancelled and the contact emailed.')
        elif officer and form.cleaned_data['notify']:
            messages.info(request, 'Event cancelled. No email address for the contact, so please tell them.')
        else:
            messages.info(request, 'Event cancelled.')
        return _detail(event)
    return render(request, 'event_step.html', {
        'title': "Cancel event", 'event': event, 'form': form, 'danger': True, 'button': "Cancel event",
        'sentence': "Cancelling calls the event off. It stays on members' pages, marked cancelled."})


@login_required
def reopen(request, id):
    """Reopen a closed event (back to reviewed), or bring back a cancelled or declined one (to the status it had, or
    an earlier one). The people assigned to an event that is back on are told."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm(workflow.REOPEN, event):
        raise PermissionDenied
    if event.state not in (State.CLOSED, State.CANCELLED, State.DECLINED):
        messages.error(request, "Only a closed, cancelled or declined event can be reopened.")
        return _detail(event)
    was_closed = event.state == State.CLOSED
    choices = [State.REVIEWED] if was_closed else workflow.reopen_choices(event)
    form = ReopenForm(request.POST or None, choices=choices)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Reopened", None)
        if _move(request, event, form.cleaned_data['to'], note=form.cleaned_data['note']):
            if not was_closed:
                tell_crew(event, "Event back on: %s" % event.event_name,
                           '"%s", on %s, is back on. You are still assigned to it.' % (
                               event.event_name, _when(event)))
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
    if not request.user.has_perm(permission, event):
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
        if _move(request, event, to, note=form.cleaned_data['note']):
            messages.info(request, "It is now %s." % to.label.lower())
        return _detail(event)
    return render(request, 'event_step.html', {'title': title, 'sentence': sentence, 'event': event, 'form': form,
                                               'cautions': cautions, 'button': title})


@login_required
@require_POST
def close(request, id):
    """Close a reviewed event without the page in between. POST only."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = _check(request, event, State.CLOSED, workflow.CLOSE)
    if refused:
        return refused
    set_revision_comment("Closed", None)
    _move(request, event, State.CLOSED)
    return _detail(event)


@login_required
@permission_required('events.edit_event_flags', raise_exception=True)
def mark_not_ours(request, id):
    """The client hired someone else, but the event still happens: keep it on the calendar as a placeholder."""
    event = get_object_or_404(BaseEvent, pk=id)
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
