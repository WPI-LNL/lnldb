"""Crew chief reports and crew notes: writing, reading, deleting, and reminding whoever owes one. The rules are in
``events/reports.py``."""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_POST
from django.db import transaction
from django.views.generic import DeleteView

from events import reports
from events.forms import CrewNoteForm, ReportForm, LOCAL_COPY, report_prompts
from events.models import BaseEvent, CCReport, CrewNote, EventGroup, Position
from events.reminders import Unreachable, remind
from events.visibility import can_view
from helpers.mixins import HasPermOrTestMixin, LoginRequiredMixin, SetFormMsgMixin
from helpers.revision import set_revision_comment
from helpers.util import own_page

logger = logging.getLogger(__name__)


# --- Writing and changing them -------------------------------------------------------------------------------------
# Everyone writes on one page (cc_report.html). Your own report saves itself as a draft until it is handed in. Officers
# who can add reports also say whose it is, for one that came by email or their own when they weren't a crew chief.

@login_required
def my_report(request, eventid):
    """Write or change your own report on an event: a crew chief's, or an officer's."""
    event = get_object_or_404(BaseEvent, pk=eventid)
    started = event.ccreport_set.filter(crew_chief=request.user).exists()
    if not (reports.is_chief(request.user, event) or started or reports.adds_for_others(request.user, event)):
        raise PermissionDenied
    if not started and any(reports.writes_for_group(position) for position in event.positions.filter(
            person=request.user, tier=Position.CHIEF).select_related('from_group')):
        return HttpResponseRedirect(reports.write_url(group=event.group))
    return _write(request, event=event)


@login_required
def add_report(request, event):
    """Add someone else's report. Until your own is in, this is your own page, where you can still pick someone else."""
    event = get_object_or_404(BaseEvent, pk=event)
    if not reports.adds_for_others(request.user, event):
        if reports.is_chief(request.user, event):
            return HttpResponseRedirect(reports.write_url(event=event))
        raise PermissionDenied
    if not event.ccreport_set.filter(crew_chief=request.user, draft=False).exists():
        return HttpResponseRedirect(reports.write_url(event=event))
    return _write(request, event=event, report=CCReport(event=event, draft=False))


@login_required
def edit_report(request, event, pk):
    """Change someone else's report, or a second one of your own. Drafts are their author's alone."""
    report = get_object_or_404(CCReport, pk=pk, event=event, draft=False)
    if report.crew_chief_id == request.user.pk:
        if reports.mine(request.user, report.event) == report:
            return HttpResponseRedirect(reports.write_url(event=report.event))
    elif not request.user.has_perm('events.change_ccreport', report) or not can_view(request.user, report.event):
        raise PermissionDenied
    return _write(request, event=report.event, report=report)


@login_required
def my_group_report(request, group_id):
    """Write or change your one report for a whole group you are a crew chief of."""
    group = get_object_or_404(EventGroup, pk=group_id)
    if not reports.is_chief(request.user, group) and not group.ccreport_set.filter(crew_chief=request.user).exists():
        raise PermissionDenied
    return _write(request, group=group)


def _write(request, event=None, group=None, report=None):
    """The page. A draft of your own saves itself three seconds after the last key (``autosave``) until it is handed in;
    anything else changes only when it is saved, and the browser keeps a copy until then (``js/report_autosave.js``)."""
    user = request.user
    about = event or group
    back = (reverse('events:detail', args=[event.pk]) if event is not None else group.get_absolute_url()) + '#reports'
    report = report or reports.mine(user, event, group)
    own = report.crew_chief_id == user.pk
    drafting = own and report.draft
    # Whose it is is said once, when it is made: a report already handed in keeps its author
    choose = event is not None and user.has_perm('events.add_event_report') and (report.pk is None or report.draft)
    if request.method == 'POST' and ('autosave' in request.POST or 'save_draft' in request.POST):
        return _save_draft(request, event, group, drafting)
    form = ReportForm(request.POST or None, instance=report, choose=choose, someone_else=not own).sent_by(request)
    changed_since = None
    # Not on a draft, which the page itself saves as it is typed
    if request.method == 'POST' and form.is_valid() and form.held_back() and not drafting:
        report = CCReport.objects.get(pk=report.pk)  # as saved, without what was typed
        sent, form = form, ReportForm(instance=report, choose=choose, someone_else=not own)
        changed_since = form.put_back(sent)
    elif request.method == 'POST' and form.is_valid():
        whose = (form.cleaned_data.get('crew_chief') if choose else None) or \
            (report.crew_chief if report.crew_chief_id else user)
        theirs = CCReport.objects.filter(event=event, group=group, crew_chief=whose).exclude(pk=report.pk)
        if whose.pk != report.crew_chief_id and theirs.filter(draft=False).exists():
            form.add_error('crew_chief', "%s already has a report on this event. Change that one instead." % whose)
        else:
            with transaction.atomic():
                theirs.filter(draft=True).delete()  # an unfinished draft of theirs gives way to the report handed in for them
                new, was_draft, report.crew_chief = report.pk is None or report.draft, report.draft, whose
                reports.hand_in(report)
                form.save()
                _in_history("%s's crew chief report %s" % (whose, "handed in" if new else "changed"), event, group)
            mine = whose.pk == user.pk
            messages.success(request, "Thanks! Your report is in." if mine and was_draft else "Report saved.")
            return HttpResponseRedirect(back)
    return render(request, 'cc_report.html', {
        'form': form, 'report': report, 'about': about, 'group': group, 'draft': drafting, 'own': own,
        'prompts': report_prompts(), 'local_copy': LOCAL_COPY, 'back_url': back, 'changed_since': changed_since},
        status=409 if changed_since else 200)


def _in_history(comment, event=None, group=None):
    """Put what happened to a report in its event's history, or in that of each event of its group. Only for one that
    has been handed in: a draft is its author's alone. The history says whose and when, never what the report says."""
    set_revision_comment(comment, None)
    for each in [event] if event is not None else group.events.all():
        each.get_real_instance().save()  # saving the event gives the change a revision in its history


def _save_draft(request, event, group, drafting):
    """The page's own ``autosave``, which its script reads as JSON, and the button that does the same. Only your own report
    is a draft (``drafting``): one written in someone else's name is saved for real or not at all."""
    by_script = 'autosave' in request.POST
    if not drafting or request.POST.get('crew_chief') not in (None, '', str(request.user.pk)):
        if by_script:
            return JsonResponse({'draft': False}, status=409)
        messages.error(request, "Only your own report can be saved as a draft.")
        return HttpResponseRedirect(request.path)
    report = reports.save_draft(request.user, request.POST.get('report', ''), event=event, group=group)
    if by_script:
        return JsonResponse({'draft': report.draft})
    messages.success(request, "Saved as a draft. Only you can see it until you submit it.")
    return HttpResponseRedirect(request.path)


class CCRDelete(SetFormMsgMixin, HasPermOrTestMixin, LoginRequiredMixin, DeleteView):
    """ Delete a report, while its event is open """
    model = CCReport
    template_name = "form_delete_cbv.html"
    msg = "Delete this crew chief report?"
    perms = 'events.delete_ccreport'

    def dispatch(self, request, *args, **kwargs):
        # Nothing about the event is said to someone who hasn't signed in; the mixins send them to sign in.
        if request.user.is_authenticated and get_object_or_404(BaseEvent, pk=kwargs['event']).closed:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return CCReport.objects.filter(event=self.kwargs['event'], draft=False)

    def get_object(self, queryset=None):
        report = super().get_object(queryset)
        if report.crew_chief_id != self.request.user.pk and not can_view(self.request.user, report.event):
            raise PermissionDenied
        return report

    def get_context_data(self, **kwargs):
        # A report is read on its event's page, so that is where the way back and Cancel go
        report = self.object
        return super().get_context_data(
            back_url=self.get_success_url(), back_label=report.event,
            label="%s's report on %s" % (report.crew_chief, report.event), **kwargs)

    def user_passes_test(self, request, *args, **kwargs):
        return request.user.has_perm(self.perms, self.get_object())

    def form_valid(self, form):
        response = super().form_valid(form)
        _in_history("%s's crew chief report deleted" % self.object.crew_chief, self.object.event)
        return response

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],)) + '#reports'


# --- Notes from the rest of the crew --------------------------------------------------------------------------------

@login_required
def crew_note(request, id, note_id=None):
    """Leave a note about an event for next time, or change or delete your own."""
    event = get_object_or_404(BaseEvent, pk=id)
    note = get_object_or_404(CrewNote, pk=note_id, event=event, author=request.user) if note_id else None
    if note is None and not reports.may_note(request.user, event):
        raise PermissionDenied
    back = reverse('events:detail', args=[event.pk]) + '#crew'
    if note is not None and request.method == 'POST' and 'delete' in request.POST:
        note.delete()
        messages.info(request, "Note deleted.")
        return HttpResponseRedirect(back)
    form = CrewNoteForm(request.POST or None, instance=note or CrewNote(event=event, author=request.user))
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "Thanks! Whoever does this next will see it.")
        return HttpResponseRedirect(back)
    return render(request, 'crew_note.html', {'form': form, 'event': event, 'note': note})


# --- Reminders ------------------------------------------------------------------------------------------------------

def _remind(request, people, event):
    """Remind some crew chiefs by hand, and say what happened: one who can't be reached doesn't stop the rest."""
    sent = skipped = failed = 0
    unreachable, deactivated = [], []
    hours = event.kind.needs_crew and not event.hours.filter(hours__gt=0).exists()  # as the scheduled ones ask (jobs.py)
    for person in people:
        if not person.is_active:
            deactivated.append(str(person))
            continue
        try:
            if remind(person, event=event, by=request.user, hours=hours):
                sent += 1
            else:
                skipped += 1
        except Unreachable:
            unreachable.append(str(person))
        except Exception:
            logger.exception('Could not remind %s about event %s', person.pk, event.pk)
            failed += 1
    if sent:
        messages.info(request, 'Reminder sent.' if sent == 1 else '%d reminders sent.' % sent)
    if skipped:
        messages.info(request, "You weren't reminded: you turned off messages about what you do yourself.")
    if deactivated:
        messages.error(request, "Not sent to %s: deactivated." % ', '.join(deactivated))
    if unreachable:
        messages.error(request, "Not sent to %s: no email address here, or not on Slack." % ', '.join(unreachable))
    if failed:
        messages.error(request, '%s could not be sent. Try again.' % ('1 reminder' if failed == 1 else '%d reminders' % failed))


def _reminding(request, id):
    """The event to send reminders about, or the page to go back to."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.review_event', event) or not can_view(request.user, event):
        raise PermissionDenied
    if not event.approved or event.cancelled:
        messages.error(request, "You can only send reminders about an event that is going ahead.")
        return None, HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    return event, None


@login_required
@require_POST
def reviewremind(request, id, uid):
    """ Remind one crew chief of their report and their crew's hours """
    event, away = _reminding(request, id)
    if away:
        return away
    chief = event.positions.filter(person_id=uid, tier=Position.CHIEF).first()
    if chief is None:
        messages.error(request, "They aren't a crew chief of this event.")
    else:
        _remind(request, [chief.person], event)
    # The button is on the review page, which opens only until the event is reviewed
    if event.reviewed or event.closed:
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#reports')
    return HttpResponseRedirect(reverse('events:review', args=[event.pk]))


@login_required
@require_POST
def remindall(request, id):
    """ Remind every crew chief who still owes this event a report """
    event, away = _reminding(request, id)
    if away:
        return away
    owing = {chief.person for chief in event.crew_needing_reports}
    _remind(request, owing, event)
    if not owing:
        messages.info(request, 'All crew chiefs have submitted their reports.')
    return HttpResponseRedirect(own_page(request, request.GET.get('next'),
                                         reverse('events:detail', args=[event.pk]) + '#reports'))
