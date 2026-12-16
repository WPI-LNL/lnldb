"""Crew chief reports and crew notes: writing, reading, deleting, and reminding whoever owes one. The rules are in
``events/reports.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import CreateView, DeleteView, UpdateView

from events import reports
from events.forms import CrewNoteForm, InternalReportForm, MyReportForm, LOCAL_COPY, report_prompts
from events.models import BaseEvent, CCReport, CrewNote, EventGroup
from events.reminders import remind
from helpers.mixins import ConditionalFormMixin, HasPermOrTestMixin, LoginRequiredMixin, SetFormMsgMixin


# --- Writing your own -----------------------------------------------------------------------------------------------

@login_required
def my_report(request, eventid):
    """Write or change your report on an event you are a crew chief of."""
    event = get_object_or_404(BaseEvent, pk=eventid)
    if not reports.is_chief(request.user, event):
        raise PermissionDenied
    started = event.ccreport_set.filter(crew_chief=request.user).exists()
    if not started and any(reports.writes_for_group(position) for position in event.positions.filter(
            person=request.user, tier='chief').select_related('from_group')):
        return HttpResponseRedirect(reports.write_url(group=event.group))
    return _write(request, event=event)


@login_required
def my_group_report(request, group_id):
    """Write or change your one report for a whole group you are a crew chief of."""
    group = get_object_or_404(EventGroup, pk=group_id)
    if not reports.is_chief(request.user, group) and not group.ccreport_set.filter(crew_chief=request.user).exists():
        raise PermissionDenied
    return _write(request, group=group)


def _write(request, event=None, group=None):
    """The writing page. It saves what has been typed as a draft every few seconds (``autosave``), until it is handed
    in; after that it changes only when its author saves it."""
    about = event or group
    if request.method == 'POST' and ('autosave' in request.POST or 'save_draft' in request.POST):
        report = reports.save_draft(request.user, request.POST.get('report', ''), event=event, group=group)
        if 'autosave' in request.POST:
            return JsonResponse({'draft': report.draft})
        messages.success(request, "Saved as a draft. Only you can see it until you submit it.")
        return HttpResponseRedirect(reports.write_url(event=event, group=group))
    report = reports.mine(request.user, event, group)
    was_draft = report.draft
    form = MyReportForm(request.POST or None, instance=report)
    if request.method == 'POST' and form.is_valid():
        reports.hand_in(report)
        form.save()
        messages.success(request, "Thanks! Your report is in." if was_draft else "Report saved.")
        return HttpResponseRedirect(reverse('my:events'))
    return render(request, 'cc_report.html', {
        'form': form, 'report': report, 'about': about, 'group': group, 'draft': was_draft, 'prompts': report_prompts(), 'local_copy': LOCAL_COPY,
        'last_time': reports.last_time(event, request.user) if event is not None else None})


# --- For officers: someone else's report ----------------------------------------------------------------------------

class ReportPage(SetFormMsgMixin, HasPermOrTestMixin, LoginRequiredMixin):
    """What the officers' pages about an event's reports share. A report belongs to the event in the address, and a
    draft is its author's alone."""
    model = CCReport

    def get_queryset(self):
        return CCReport.objects.filter(event=self.kwargs['event'], draft=False)

    def user_passes_test(self, request, *args, **kwargs):
        return request.user.has_perm(self.perms, self.get_object())

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],)) + '#reports'


class CCRCreate(ConditionalFormMixin, ReportPage, CreateView):
    """ Add a report for a crew chief, such as one that came by email """
    form_class = InternalReportForm
    template_name = "form_crispy.html"
    msg = "New crew chief report"
    perms = 'events.add_event_report'

    def dispatch(self, request, *args, **kwargs):
        self.event = get_object_or_404(BaseEvent, pk=kwargs['event'])
        if request.user.is_authenticated and not request.user.has_perm(self.perms) \
                and reports.is_chief(request.user, self.event):
            return HttpResponseRedirect(reports.write_url(event=self.event))
        return super(CCRCreate, self).dispatch(request, *args, **kwargs)

    def user_passes_test(self, request, *args, **kwargs):
        return request.user.has_perm(self.perms)

    def get_form_kwargs(self):
        return dict(super(CCRCreate, self).get_form_kwargs(), event=self.event)

    def form_valid(self, form):
        messages.success(self.request, "Report added.", extra_tags='success')
        return super(CCRCreate, self).form_valid(form)


class CCRUpdate(ConditionalFormMixin, ReportPage, UpdateView):
    """ Change a report that has been handed in """
    form_class = InternalReportForm
    template_name = "form_crispy.html"
    msg = "Edit crew chief report"
    perms = 'events.change_ccreport'

    def get_form_kwargs(self):
        return dict(super(CCRUpdate, self).get_form_kwargs(), event=self.object.event)

    def form_valid(self, form):
        messages.success(self.request, "Report saved.", extra_tags='success')
        return super(CCRUpdate, self).form_valid(form)


class CCRDelete(ReportPage, DeleteView):
    """ Delete a report, while its event is open """
    template_name = "form_delete_cbv.html"
    msg = "Delete crew chief report"
    perms = 'events.delete_ccreport'

    def dispatch(self, request, *args, **kwargs):
        if get_object_or_404(BaseEvent, pk=kwargs['event']).closed:
            raise PermissionDenied
        return super(CCRDelete, self).dispatch(request, *args, **kwargs)


# --- Notes from the rest of the crew --------------------------------------------------------------------------------

@login_required
def crew_note(request, id, note_id=None):
    """Leave a note about an event for next time, or change or delete your own."""
    event = get_object_or_404(BaseEvent, pk=id)
    note = get_object_or_404(CrewNote, pk=note_id, event=event, author=request.user) if note_id else None
    if note is None and not reports.may_note(request.user, event):
        raise PermissionDenied
    back = reverse('events:detail', args=[event.pk])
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

def _reminding(request, id):
    """The event to send reminders about, or the page to go back to."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.review_event', event) and not request.user.has_perm('events.review_event'):
        raise PermissionDenied
    if not event.approved or event.cancelled:
        messages.error(request, "You can only send reminders about an event that is going ahead.")
        return None, HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    return event, None


@login_required
def reviewremind(request, id, uid):
    """ Remind one crew chief of their report and their crew's hours """
    event, away = _reminding(request, id)
    if away:
        return away
    chief = event.positions.filter(person_id=uid, tier='chief').first()
    if chief is None:
        messages.error(request, "They aren't a crew chief of this event.")
    else:
        remind(chief.person, event=event, by=request.user)
        messages.info(request, 'Reminder sent.')
    # The button is on the review page, which opens only until the event is reviewed
    if event.reviewed or event.closed:
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#reports')
    return HttpResponseRedirect(reverse('events:review', args=[event.pk]))


@login_required
def remindall(request, id):
    """ Remind every crew chief who still owes this event a report """
    event, away = _reminding(request, id)
    if away:
        return away
    owing = {chief.person for chief in event.crew_needing_reports}
    for person in owing:
        remind(person, event=event, by=request.user)
    messages.info(request, 'Reminders sent to everyone who still owes a report.' if owing else
                  'All crew chiefs have submitted their reports.')
    if url_has_allowed_host_and_scheme(request.GET.get('next'), allowed_hosts={request.get_host()}):
        return HttpResponseRedirect(request.GET['next'])
    return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#reports')
