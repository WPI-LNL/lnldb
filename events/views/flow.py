"""An event's life after it is requested: the steps, the crew, and the event page itself.

- **Steps:** approve, deny, review for billing, close, cancel, reopen. Each sets its flag on ``BaseEvent`` with who
  and when, and records a reversion comment.
- **Crew:** crew chiefs (``assigncc``), hours (``hours_bulk_admin``, ``hours_prefill_self``), check-in and check-out
  (``checkin``, ``checkout``, ``bulk_checkin`` for ID swipes), and crew chief report reminders.
- **Details:** attachments, extras, one-offs, rentals, occurrences, crew chief reports (``CCRCreate`` and friends)
  and the calendar file.
- **The event page** (``viewevent``, template ``uglydetail.html``).
- **The client's Workday form** (``WorkdayEntry``), where a client tells LNL which fund and worktag to charge.

Most views check an object permission (``request.user.has_perm('events.x', event)``); the rules behind those are in
``events/perms.py``. A closed event refuses every change.
"""
import math
from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Avg, Count
from django.forms.models import inlineformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.text import slugify
from django.views.generic import CreateView, DeleteView, UpdateView
from django.views.decorators.http import require_GET, require_POST
from reversion.models import Version

from accounts.models import UserPreferences
from data.views import serve_file
from emails.generators import (ReportReminderEmailGenerator, EventEmailGenerator,
                               DefaultLNLEmailGenerator as DLEG, send_survey_if_necessary)
from slack.views import cc_report_reminder
from slack.api import lookup_user, slack_post
from events.forms import (
    AttachmentForm, CCIForm, CrewAssign, EventApprovalForm,
                          EventDenialForm, EventReviewForm, ExtraForm, InternalReportForm, MKHoursForm,
                          ServiceInstanceForm, WorkdayForm, CrewCheckinForm,
                          CrewCheckoutForm, CheckoutHoursForm, BulkCheckinForm, EventOccurrenceForm
)
from events.progress import next_step, tab_flags
from events.models import (BaseEvent, Category, CCReport, Event,
                           Event2019, EventArbitrary, EventAttachment, EventCCInstance, ExtraInstance, Hours,
                           ReportReminder, ServiceInstance, PostEventSurvey, CCR_DELTA, CrewAttendanceRecord, Rental, EventOccurrence)
from helpers.mixins import (ConditionalFormMixin, HasPermOrTestMixin,
                            LoginRequiredMixin, SetFormMsgMixin)
from helpers.challenges import is_officer
from helpers.revision import set_revision_comment
from helpers.util import curry_class
from pdfs.views import generate_pdfs_standalone
from ..cal import generate_ics


def check_can_view(user, event):
    """Refuse (403) anyone who may not see this event: the rule for the event page and everything that shows the same
    details. Seeing a hidden event takes ``view_hidden_event`` as well."""
    if not (user.has_perm('events.view_events') or user.has_perm('events.view_events', event)):
        raise PermissionDenied
    if event.sensitive and not user.has_perm('events.view_hidden_event', event):
        raise PermissionDenied


@login_required
@permission_required('events.approve_event', raise_exception=True)
def approval(request, id):
    """ Approve an event (agree to provide services for the event) """
    context = {'msg': "Approve event"}
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.approve_event', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if event.approved:
        messages.add_message(request, messages.INFO, 'Event has already been approved!')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    is_event2019 = isinstance(event, Event2019)
    context['is_event2019'] = is_event2019
    if is_event2019:
        mk_serviceinstance_formset = inlineformset_factory(BaseEvent, ServiceInstance, extra=3, exclude=[])
        mk_serviceinstance_formset.form = curry_class(ServiceInstanceForm, event=event)

    if request.method == 'POST':
        form = EventApprovalForm(request.POST, instance=event)
        if is_event2019:
            services_formset = mk_serviceinstance_formset(request.POST, request.FILES, instance=event)
        if form.is_valid() and (not is_event2019 or services_formset.is_valid()):
            e = form.save(commit=False)
            e.approved = True
            e.approved_on = timezone.now()
            e.approved_by = request.user
            e.event_status = "Confirmed"
            e.save()
            form.save_m2m()
            if is_event2019:
                services_formset.save()
            set_revision_comment("Approved", form)

            # Tell the officer, and email the VP. The client is no longer emailed automatically.
            messages.add_message(request, messages.INFO, 'Approved Event: No longer auto notifying clients. Please give them the good news!')
            email_body = '"%s" has been approved!' % event.event_name
            email = DLEG(subject="Event Approved", to_emails=[settings.EMAIL_TARGET_VP_DB], body=email_body)
            email.send()

            return HttpResponseRedirect(reverse('events:detail', args=(e.id,)))
        else:
            context['form'] = form
            if is_event2019:
                context['services_formset'] = services_formset
    else:
        # Warn about the client's other events that were billed and never paid (and aren't closed or cancelled).
        unbilled_events = BaseEvent.objects.filter(org__in=event.org.all())\
                                       .exclude(billings__date_paid__isnull=False)\
                                       .filter(billings__date_billed__isnull=False)\
                                       .filter(closed=False)\
                                       .filter(cancelled=False)\
                                       .filter(test_event=False)\
                                       .distinct()
        # Name only the events this officer may see; the rest are counted, not named (#426).
        named, hidden = [], 0
        for unbilled in unbilled_events:
            if unbilled.sensitive and not request.user.has_perm('events.view_hidden_event', unbilled):
                hidden += 1
            else:
                named.append(str(unbilled))
        if hidden:
            named.append("%d sensitive event%s" % (hidden, "" if hidden == 1 else "s"))
        if event.org.exists() and named:
            messages.add_message(request, messages.WARNING, "Organization has unbilled events: %s" % ", ".join(
                named))
        for org in event.org.filter(delinquent=True):
            messages.add_message(request, messages.WARNING, "The client '%s' has been marked as delinquent. \
                    This means that the client has one or more long-outstanding bills which they should be required to \
                    pay before you approve this event." % org)
        context['form'] = EventApprovalForm(instance=event)
        if is_event2019:
            context['services_formset'] = mk_serviceinstance_formset(instance=event)
    return render(request, 'form_crispy_approval.html', context)


@login_required
def denial(request, id):
    """ Deny an prospective event (LNL will not provide services for the event) """
    context = {'msg': "Deny event"}
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.decline_event', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if event.cancelled:
        messages.add_message(request, messages.INFO, 'Event has already been cancelled!')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    if request.method == 'POST':
        form = EventDenialForm(request.POST, instance=event)
        if form.is_valid():
            set_revision_comment("Denied", form)
            e = form.save(commit=False)
            e.cancelled = True
            e.cancelled_by = request.user
            e.cancelled_on = timezone.now()
            e.closed = True
            e.closed_by = request.user
            e.closed_on = timezone.now()
            e.save()
            messages.add_message(request, messages.INFO, 'Denied Event')
            if e.contact and e.contact.email and form.cleaned_data['send_email']:
                email_body = 'Sorry, but your event "%s" has been denied. \n Reason: "%s"' % (
                    event.event_name, event.cancelled_reason)
                email = DLEG(subject="Event Denied", to_emails=[e.contact.email], body=email_body,
                             bcc=[settings.EMAIL_TARGET_VP_DB])
                email.send()
            elif (not e.contact or not e.contact.email):
                messages.add_message(request, messages.INFO,
                                     'Event Denied. No contact info on file for denial. Please give them the bad news.')
            else:
                messages.add_message(request, messages.INFO, 'Event Denied. No email sent.')
            return HttpResponseRedirect(reverse('events:detail', args=(e.id,)))
    form = EventDenialForm(instance=event)
    context['form'] = form
    return render(request, 'form_crispy.html', context)


@login_required
def review(request, id):
    """ Review an event for billing """
    context = {'h2': "Review event for billing"}
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.review_event', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if event.reviewed:
        messages.add_message(request, messages.INFO, 'Event has already been reviewed!')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    context['event'] = event

    if request.method == 'POST':
        form = EventReviewForm(request.POST, instance=event, event=event)
        if form.is_valid():
            set_revision_comment("Reviewed for billing", form)
            e = form.save(commit=False)
            e.reviewed = True
            e.reviewed_on = timezone.now()
            e.reviewed_by = request.user
            e.event_status = "Post Event"
            e.save()
            form.save_m2m()
            # Drop the empty hours rows check-in made for people who never filled them in.
            Hours.objects.filter(event=e, hours__isnull=True).delete()
            # Anyone still checked in is checked in no longer.
            if isinstance(e, Event2019):
                e.crew_attendance.filter(active=True).update(active=False)
            messages.add_message(request, messages.INFO, 'Event has been reviewed and is ready for billing!')

            return HttpResponseRedirect(reverse('events:detail', args=(e.id,)) + "#billing")
        else:
            context['formset'] = form
    else:
        form = EventReviewForm(instance=event, event=event)
        context['formset'] = form
    return render(request, 'event_review.html', context)


@login_required
def reviewremind(request, id, uid):
    """
    Remind a crew chief to complete their CC report

    :param id: The primary key value of the respective event
    :param uid: The primary key value of the user to send a reminder to
    """
    event = get_object_or_404(BaseEvent, pk=id)
    if not (request.user.has_perm('events.review_event') or
            request.user.has_perm('events.review_event', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if event.reviewed or not event.approved:
        messages.add_message(request, messages.ERROR, 'You can only send reminders for an event that is approved and '
                                                      'has not yet been reviewed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    cci = event.ccinstances.filter(crew_chief_id=uid).first()
    if cci:
        # The chief's preferences say email, Slack or both. Nobody is reminded of something they just did themselves
        # if they turned that off (ignore_user_action).
        prefs, created = UserPreferences.objects.get_or_create(user=cci.crew_chief)
        send_notification = True
        if cci.crew_chief == request.user and prefs.ignore_user_action:
            send_notification = False
        if send_notification and prefs.cc_report_reminders in ['email', 'all']:
            pdf_handle = generate_pdfs_standalone([event.id])
            filename = "%s.workorder.pdf" % slugify(event.event_name)
            attachments = [{"file_handle": pdf_handle, "name": filename}]

            reminder = ReportReminder.objects.create(event=cci.event, crew_chief=cci.crew_chief)
            email = ReportReminderEmailGenerator(reminder=reminder, attachments=attachments)
            email.send()
        if send_notification and prefs.cc_report_reminders in ['slack', 'all']:
            message = "This is a reminder that you have a pending crew chief report for %s." % event.event_name
            blocks = cc_report_reminder(cci)
            slack_user = lookup_user(cci.crew_chief.email)
            if slack_user:
                slack_post(slack_user, text=message, content=blocks)
        messages.add_message(request, messages.INFO, 'Reminder Sent')
        return HttpResponseRedirect(reverse("events:review", args=(event.id,)))
    else:
        return HttpResponse("Bad Call")


@login_required
def remindall(request, id):
    """ Remind any crew chiefs who have not yet completed a CC report for a particular event to do so """
    event = get_object_or_404(BaseEvent, pk=id)
    if not (request.user.has_perm('events.review_event') or
            request.user.has_perm('events.review_event', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if event.reviewed or not event.approved:
        messages.add_message(request, messages.ERROR, 'Can only send reminders for an event that is approved and not '
                                                      'reviewed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    if event.num_crew_needing_reports == 0:
        messages.add_message(request, messages.INFO, 'All crew chiefs have already submitted reports.')
        return HttpResponseRedirect(reverse("events:review", args=(event.id,)))

    pdf_handle = generate_pdfs_standalone([event.id])
    filename = "%s.workorder.pdf" % slugify(event.event_name)
    attachments = [{"file_handle": pdf_handle, "name": filename}]

    for cci in event.crew_needing_reports:
        prefs, created = UserPreferences.objects.get_or_create(user=cci.crew_chief)
        if cci.crew_chief == request.user and prefs.ignore_user_action:
            continue
        if prefs.cc_report_reminders in ['email', 'all']:
            reminder = ReportReminder.objects.create(event=event, crew_chief=cci.crew_chief)
            email = ReportReminderEmailGenerator(reminder=reminder, attachments=attachments)
            email.send()
        if prefs.cc_report_reminders in ['slack', 'all']:
            message = "This is a reminder that you have a pending crew chief report for %s." % event.event_name
            blocks = cc_report_reminder(cci)
            slack_user = lookup_user(cci.crew_chief.email)
            if slack_user:
                slack_post(slack_user, text=message, content=blocks)

    messages.add_message(request, messages.INFO, 'Reminders sent to all crew chiefs needing reports for %s' %
                         event.event_name)
    if 'next' in request.GET:
        return HttpResponseRedirect(request.GET['next'])
    else:
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


@login_required
@require_POST
def close(request, id):
    """ Close an event (not to be confused with cancel). POST only. """
    set_revision_comment("Closed", None)
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.close_event', event):
        raise PermissionDenied
    event.closed = True
    event.closed_by = request.user
    event.closed_on = timezone.now()

    event.save()

    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


@login_required
@require_POST
def cancel(request, id):
    """ Cancel an event (LNL will no longer provide services for this event). POST only. """
    set_revision_comment("Cancelled", None)
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.cancel_event', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    event.cancelled = True
    event.cancelled_by = request.user
    event.cancelled_on = timezone.now()
    event.save()

    if request.POST.get('notify', '') == "on":
        if event.contact and event.contact.email:
            targets = [event.contact.email]
            email_body = 'The event "%s" has been cancelled by %s. If this is incorrect, please contact our vice president ' \
                    'at lnl-vp@wpi.edu.' % (event.event_name, str(request.user))
            if request.user.email:
                email_body = email_body[:-1]
                email_body += " or try them at %s." % request.user.email
            email = DLEG(subject="Event Cancelled", to_emails=targets, body=email_body, bcc=[settings.EMAIL_TARGET_VP])
            email.send()
            messages.add_message(request, messages.INFO, 'Event Closed and Client Notification Sent')
        else:
            messages.add_message(request, messages.INFO, 'Event Closed. Client email not found. Client has not been notified.')
    else:
        messages.add_message(request, messages.INFO, 'Event Closed. Client has not been notified.')
    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


@login_required
@require_POST
def reopen(request, id):
    """ Reopen an event that has already been closed. POST only. """
    set_revision_comment("Reopened", None)
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.reopen_event', event):
        raise PermissionDenied
    event.closed = False
    event.closed_by = None
    event.closed_on = None

    event.save()

    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


@login_required
def rmcrew(request, id, user):
    """
    Remove a user from the list of crew members who attended an event (pre-2019 events only)

    :param id: The primary key value of the event
    :param user: The primary key value of the user
    """
    event = get_object_or_404(Event, pk=id)
    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    event.crew.remove(user)
    return HttpResponseRedirect(reverse("events:add-crew", args=(event.id,)))


@login_required
def assigncrew(request, id):
    """
    - Pre-2019 Events: Assign crew members to an event
    - Newer Events: Redirect to crew list
    """
    context = {'msg': "Crew"}

    event = get_object_or_404(BaseEvent, pk=id)

    # 2019 events keep crew in Hours and check-in, shown on the event page.
    if isinstance(event, Event2019):
        return HttpResponseRedirect(reverse('events:detail', args=[event.id]) + "#crew")

    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    if request.method == 'POST':
        formset = CrewAssign(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = CrewAssign(instance=event)

    context['formset'] = formset

    return render(request, 'form_crew_add.html', context)


@login_required
def hours_bulk_admin(request, id):
    """ Update crew member hours in bulk """
    context = {'msg': "Bulk hours entry"}

    event = get_object_or_404(BaseEvent, pk=id)
    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event
    context['oldevent'] = isinstance(event, Event)

    mk_hours_formset = inlineformset_factory(BaseEvent, Hours, extra=3, exclude=[])
    mk_hours_formset.form = curry_class(MKHoursForm, event=event)

    if request.method == 'POST':
        formset = mk_hours_formset(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = mk_hours_formset(instance=event)

    context['formset'] = formset
    return render(request, 'formset_hours_bulk.html', context)


@login_required
@require_GET
def hours_prefill_self(request, id):
    """
    Log the current user as a crew member for an event. This only works after setup begins and will continue to work up
    until 3 hours after the event. GET requests only.
    """
    event = get_object_or_404(BaseEvent, pk=id)
    if not event.ccinstances.exists():
        raise PermissionDenied
    if event.hours.filter(user=request.user).exists():
        messages.add_message(request, messages.ERROR, 'You already have hours for this event.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if timezone.now() < min(event.ccinstances.values_list('setup_start', flat=True)):
        messages.add_message(request, messages.ERROR, 'You cannot use this feature until the event setup has started.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if timezone.now() > event.datetime_end + timedelta(hours=3):
        messages.add_message(request, messages.ERROR, 'This feature is disabled 3 hours after the event end time.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    Hours.objects.create(event=event, user=request.user)
    messages.add_message(request, messages.SUCCESS, 'You have been added as crew for this event.')
    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


@login_required
@require_GET
def crew_tracker(request):
    """ Event checkin / checkout menu for crew members. GET requests only. """
    context = {'NO_FOOT': True, 'NO_NAV': True, 'NO_API': True, 'LIGHT_THEME': True}
    return render(request, 'crew_checkin.html', context)


def checkin_events(now=None):
    """
    Events crew can check in to now: setup has begun, it ended less than five hours ago, and it isn't full.
    The check-in page offers these, and Home shows its check-in bar while there are any.
    """
    now = now or timezone.now()
    events = Event2019.objects.filter(
        sensitive=False, closed=False, ccinstances__setup_start__lte=now,
        datetime_end__gt=now + timezone.timedelta(hours=-5), cancelled=False).distinct()
    for event in events:
        if event.max_crew and event.crew_attendance.filter(active=True).count() == event.max_crew:
            events = events.exclude(pk=event.pk)
    return events


@login_required
def checkin(request):
    """ Event checkin page for crew members """
    context = {'NO_FOOT': True, 'NO_NAV': True, 'NO_API': True, 'LIGHT_THEME': True}

    if not request.user.is_lnl:
        raise PermissionDenied

    events = checkin_events()
    if events.count() == 0:
        context['page'] = {"title": "There are currently no events available for checkin",
                           "body": "<a href='" + reverse("events:crew-tracker") + "' class='btn btn-primary'>Back</a>"}
        return render(request, 'static_page.html', context)

    if request.user.event_records.filter(active=True).exists():
        context['page'] = {"title": "You are already checked into an event",
                           "body": "<a href='" + reverse("events:crew-tracker") + "' class='btn btn-primary'>Back</a>"}
        return render(request, 'static_page.html', context)

    if request.method == 'POST':
        form = CrewCheckinForm(request.POST, events=events, title="Checkin")
        if form.is_valid():
            event = Event2019.objects.get(pk=request.POST['event'])
            event.crew_attendance.create(user=request.user)
            if not event.hours.filter(user=request.user).exists():
                event.hours.create(user=request.user)
            name = request.user.nickname
            if not name:
                name = request.user.first_name
            messages.success(request, "Welcome, %s. You have checked in successfully!" % name, extra_tags="success")
            return HttpResponseRedirect(reverse("events:detail", args=[event.pk]))
    else:
        form = CrewCheckinForm(events=events, title="Checkin")
    context['form'] = form
    return render(request, 'form_crispy_static.html', context)


@login_required
def checkout(request):
    """ Event checkout page for crew members """
    context = {'NO_FOOT': True, 'NO_NAV': True, 'NO_API': True, 'LIGHT_THEME': True,
               'styles': ".control {\n\tpadding: .375rem .75rem;\n\tfont-size: 1rem;\n\tline-height: 1.5;\n\t"
                         "border-radius: .25rem;\n\tborder: 1px solid #cde4da;\n\tbackground-clip: padding-box;}"}

    if not request.user.is_lnl:
        raise PermissionDenied

    record = CrewAttendanceRecord.objects.filter(user=request.user, active=True).first()
    if record is None:
        context['page'] = {"title": "Whoops! It appears you haven't checked in yet.",
                           "body": "<a href='" + reverse("events:crew-tracker") + "' class='btn btn-primary'>Back</a>"}
        return render(request, 'static_page.html', context)

    categories = []
    for category in ServiceInstance.objects.filter(event=record.event).values_list('service__category', flat=True) \
            .distinct():
        categories.append(Category.objects.get(pk=int(category)))

    # Hours worked, rounded down to the quarter hour.
    if record.checkout:
        delta = record.checkout - record.checkin
        quarter_hrs = delta.seconds / 900
        hours = math.floor(delta.seconds / 3600)
        remainder = math.floor(quarter_hrs % 4) * 0.25
        total = hours + remainder

    if request.method == 'POST':
        if not record.checkout:
            form = CrewCheckoutForm(request.POST)
            if form.is_valid():
                checkin_datetime = timezone.make_aware(timezone.datetime.strptime(
                    "%s%s" % (request.POST['checkin_0'], request.POST['checkin_1']), "%Y-%m-%d%I:%M %p"))
                checkout_datetime = timezone.make_aware(timezone.datetime.strptime(
                    "%s%s" % (request.POST['checkout_0'], request.POST['checkout_1']), "%Y-%m-%d%I:%M %p"))
                # A check-in time before the earliest setup start is moved up to it.
                if checkin_datetime < min(record.event.ccinstances.values_list('setup_start', flat=True)):
                    checkin_datetime = min(record.event.ccinstances.values_list('setup_start', flat=True))
                record.checkin = checkin_datetime
                record.checkout = checkout_datetime
                record.save()

                delta = checkout_datetime - checkin_datetime
                quarter_hrs = delta.seconds / 900
                hours = math.floor(delta.seconds / 3600)
                remainder = math.floor(quarter_hrs % 4) * 0.25
                total = hours + remainder
                form = CheckoutHoursForm(categories=categories, total_hrs=total)
        else:
            form = CheckoutHoursForm(request.POST, categories=categories, total_hrs=total)
            if form.is_valid():
                record.active = False
                record.save()

                hour_fields = []
                # One hours field per service category on the event (hours_<category name>).
                for field in request.POST:
                    if "hour" in field:
                        hour_fields.append(field)
                # Add each non-zero entry to the person's hours for that category.
                for field in hour_fields:
                    hour_input = request.POST[field]
                    if hour_input not in [None, ''] and Decimal(hour_input) != 0:
                        cat = field.replace('hours_', '')
                        category = Category.objects.get(name=cat)
                        # The empty row check-in made (no category yet) is turned into this category's row.
                        placeholder = Hours.objects.filter(category__isnull=True, event=record.event,
                                                           user=request.user).first()
                        if placeholder:
                            placeholder.category = category
                            placeholder.hours = 0
                            placeholder.save()
                        hour_record, created = Hours.objects.get_or_create(event=record.event, user=request.user,
                                                                           category=category)
                        if created:
                            hour_record.hours = Decimal(hour_input)
                        else:
                            hour_record.hours += Decimal(hour_input)
                        hour_record.save()
                messages.success(request, "You have successfully checked out!", extra_tags="success")
                return HttpResponseRedirect(reverse("events:detail", args=[record.event.pk]))
    else:
        if not record.checkout:
            form = CrewCheckoutForm(initial={'checkin': record.checkin, 'checkout': timezone.now()})
        else:
            form = CheckoutHoursForm(categories=categories, total_hrs=total)
    context['form'] = form
    return render(request, 'form_crispy_static.html', context)


@login_required
def bulk_checkin(request):
    """ Scan or swipe a registered WPI ID to checkin or checkout of an event as a crew member """
    context = {'NO_FOOT': True, 'NO_NAV': True, 'NO_API': True, 'LIGHT_THEME': True}

    if not request.user.is_lnl:
        raise PermissionDenied

    event_id = request.GET.get('id', None)
    if event_id:
        event = get_object_or_404(Event2019, pk=event_id)

        if request.method == 'POST':
            form = BulkCheckinForm(request.POST, result=None, user_name=None, event=event.event_name)
            if form.is_valid():
                student_id = request.POST['id']
                user = get_user_model().objects.filter(student_id=student_id).first()
                name = ""
                if not user:
                    # No account has this ID number.
                    result = "fail"
                else:
                    existing_checkin = CrewAttendanceRecord.objects.filter(user=user, active=True).first()
                    if existing_checkin and existing_checkin.event != event:
                        # Already checked in to another event.
                        result = "checkin-fail"
                    else:
                        # A swipe checks in, or checks out someone already in; a full event takes no one new.
                        if event.max_crew and event.crew_attendance.filter(active=True).count() == event.max_crew and \
                                not existing_checkin:
                            result = "checkin-limit"
                        else:
                            record, created = CrewAttendanceRecord.objects.get_or_create(
                                event=event, user=user, active=True
                            )
                            if not created:
                                record.checkout = timezone.now()
                                record.active = False
                                record.save()
                                result = "checkout-success"
                            else:
                                # Checked in: greet them by nickname or first name.
                                name = user.nickname
                                if not name:
                                    name = user.first_name
                                if not event.hours.filter(user=user).exists():
                                    # An empty hours row puts them on the crew list; check-out fills it in.
                                    event.hours.create(user=user)
                                result = "checkin-success"
                form = BulkCheckinForm(result=result, user_name=name, event=event.event_name)
        else:
            form = BulkCheckinForm(result=None, user_name=None, event=event.event_name)
    else:
        events = Event2019.objects.filter(
            datetime_end__gt=timezone.now() + timezone.timedelta(hours=-5), sensitive=False, closed=False,
            cancelled=False, ccinstances__setup_start__lte=timezone.now()).distinct()

        # Officers see every event on now; crew chiefs only their own.
        if not is_officer(request.user):
            events = events.filter(ccinstances__crew_chief=request.user)
        for event in events:
            if event.max_crew and event.crew_attendance.filter(active=True).count() == event.max_crew:
                events = events.exclude(pk=event.pk)

        if events.count() == 0:
            context['page'] = {"title": "Hmm. We couldn't find any eligible events.",
                               "body": "<p>If you are not a crew chief, please use the standard checkin / checkout "
                                       "tools.<br><br></p><a href='" + reverse("events:crew-tracker") +
                                       "' class='btn btn-primary'>Back</a>"}
            return render(request, 'static_page.html', context)

        if request.method == 'POST':
            form = CrewCheckinForm(request.POST, events=events, title="Bulk Checkin")
            if form.is_valid():
                event = request.POST['event']
                return HttpResponseRedirect(reverse("events:crew-bulk") + "?id=" + event)
        else:
            form = CrewCheckinForm(events=events, title="Bulk Checkin")
    context['form'] = form
    return render(request, 'form_crispy_static.html', context)


@login_required
def rmcc(request, id, user):
    """
    Remove a crew chief from an event (pre-2019 events only)

    :param id: The primary key value of the event
    :param user: The primary key value of the user
    """
    event = get_object_or_404(Event, pk=id)
    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    event.crew_chief.remove(user)
    return HttpResponseRedirect(reverse("events:chiefs", args=(event.id,)))


@login_required
def assigncc(request, id):
    """ Assign crew chiefs to an event """
    context = {}

    event = get_object_or_404(BaseEvent, pk=id)

    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event
    context['oldevent'] = isinstance(event, Event)

    cc_formset = inlineformset_factory(Event, EventCCInstance, extra=3, exclude=[])
    cc_formset.form = curry_class(CCIForm, event=event)

    if request.method == 'POST':
        formset = cc_formset(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = cc_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_helpers.html', context)


@login_required
def assignattach(request, id):
    """ Update attachments for an event (file uploads) """
    context = {}

    event = get_object_or_404(BaseEvent, pk=id)
    if not (request.user.has_perm('events.event_attachments') or
            request.user.has_perm('events.event_attachments', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    att_formset = inlineformset_factory(BaseEvent, EventAttachment, extra=2, exclude=[])
    att_formset.form = curry_class(AttachmentForm, event=event)

    if request.method == 'POST':
        set_revision_comment("Edited attachments", None)
        formset = att_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            should_send_email = not event.test_event
            if should_send_email:
                to = [settings.EMAIL_TARGET_VP_DB]
                if hasattr(event, 'projection') and event.projection \
                        or event.serviceinstance_set.filter(service__category__name='Projection').exists():
                    to.append(settings.EMAIL_TARGET_HP)
                for ccinstance in event.ccinstances.all():
                    if ccinstance.crew_chief.email:
                        prefs, created = UserPreferences.objects.get_or_create(user=ccinstance.crew_chief)
                        if not prefs.ignore_user_action or ccinstance.crew_chief != request.user:
                            to.append(ccinstance.crew_chief.email)
                subject = "Event Attachments"
                email_body = "Attachments for the following event were modified by %s." % request.user.get_full_name()
                email = EventEmailGenerator(event=event, subject=subject, to_emails=to, body=email_body)
                email.send()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = att_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_attachments.html', context)


@login_required
def assignattach_external(request, id):
    """ Update attachments for an event (client-view) """
    context = {}

    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.event_attachments', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    context['event'] = event

    mk_att_formset = inlineformset_factory(Event, EventAttachment, extra=1, exclude=[])
    # mk_att_formset.queryset = mk_att_formset.queryset.filter(externally_uploaded=True)
    mk_att_formset.form = curry_class(AttachmentForm, event=event, externally_uploaded=True)

    if request.method == 'POST':
        set_revision_comment("Edited attachments", None)
        formset = mk_att_formset(request.POST, request.FILES, instance=event,
                                 queryset=EventAttachment.objects.filter(externally_uploaded=True))
        if formset.is_valid():
            f = formset.save(commit=False)
            for i in f:
                i.externally_uploaded = True
                i.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('my:workorders', ))
    else:
        formset = mk_att_formset(instance=event, queryset=EventAttachment.objects.filter(externally_uploaded=True))

    context['formset'] = formset

    return render(request, 'formset_crispy_attachments.html', context)


@login_required
@require_GET
def download_attachment(request, id, att_id):
    """ Send one of an event's files to someone who can see the event """
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)
    att = get_object_or_404(EventAttachment, pk=att_id, event=event)
    return serve_file(request, att.attachment, forced_name=att.file_name)


@login_required
def download_ics(request, pk):
    """ Generate and download an ics file """

    event = get_object_or_404(BaseEvent, pk=pk)
    check_can_view(request.user, event)
    invite = generate_ics([event], None)

    response = HttpResponse(invite, content_type="text/calendar")
    response['Content-Disposition'] = "attachment; filename=event.ics"
    return response


@login_required
def extras(request, id):
    """ This form is for adding extras to an event """
    context = {'msg': "Extras"}

    event = get_object_or_404(BaseEvent, pk=id)

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    mk_extra_formset = inlineformset_factory(BaseEvent, ExtraInstance, extra=1, exclude=[])
    mk_extra_formset.form = curry_class(ExtraForm, event=event)

    if request.method == 'POST':
        set_revision_comment("Edited extras", None)
        formset = mk_extra_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#billing")
    else:
        formset = mk_extra_formset(instance=event)

    context['formset'] = formset

    if any(event.extrainstance_set.values_list('extra__disappear', flat=True)):
        messages.add_message(request, messages.ERROR, 'One or more of the existing extras of this \
        event has since been removed as an available extra. You cannot make any changes to the extras \
        of this event without deleting those rows. If you believe this is in error, contact the webmaster.')
    return render(request, 'formset_crispy_extras.html', context)


@login_required
def oneoff(request, id):
    """ This form is for adding oneoff fees to an event """
    context = {'msg': "One-off charges"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_oneoff_formset = inlineformset_factory(BaseEvent, EventArbitrary, extra=3, exclude=[])

    if request.method == 'POST':
        set_revision_comment("Edited billing charges", None)
        formset = mk_oneoff_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#billing")
    else:
        formset = mk_oneoff_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_arbitrary.html', context)


@login_required
def rentals(request, id):
    """ This form is for adding rentals to an event """
    context = {'msg': "Rentals"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if not isinstance(event, Event2019):
        messages.add_message(request, messages.ERROR, "Can't add rentals to 2012 events")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if not event.uses_new_discounts:
        messages.add_message(request, messages.ERROR, "Can't add rentals to an event that doesn't have the new discounts and fees enabled")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_rental_formset = inlineformset_factory(BaseEvent, Rental, extra=3, exclude=[])

    if request.method == 'POST':
        set_revision_comment("Edited rental charges", None)
        formset = mk_rental_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#billing")
    else:
        formset = mk_rental_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_rentals.html', context)


@login_required
def occurrences(request, id):
    """ This form is for editing event occurrences """
    context = {'msg': "Occurrences"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.edit_event_times') or
            request.user.has_perm('events.edit_event_times', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_occurrence_formset = inlineformset_factory(BaseEvent, EventOccurrence, extra=3, exclude=[], form=EventOccurrenceForm)

    if request.method == 'POST':
        set_revision_comment("Edited occurrences", None)
        formset = mk_occurrence_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#schedule")
    else:
        formset = mk_occurrence_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_occurrences.html', context)


@login_required
def viewevent(request, id):
    """ View event details """
    context = {}
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)

    send_survey_if_necessary(event)

    context['event'] = event
    context['next_step'] = next_step(event)
    context['tab_flags'] = tab_flags(event)
    # Not .get_unique(): it skips versions where only a related row (a service, an extra) changed.
    context['history'] = Version.objects.get_for_object(event)
    if isinstance(event, Event2019):
        context['crew_count'] = event.crew_attendance.filter(active=True).values('user').count()
 
    if event.serviceinstance_set.exists():
        context['categorized_services_and_extras'] = {}
        for category in Category.objects.all():
            # (services, extras) for each category that has either.
            services_and_extras = (
                list(event.serviceinstance_set.filter(service__category=category)),
                list(event.extrainstance_set.filter(extra__category=category))
            )
            if services_and_extras[0] or services_and_extras[1]:
                context['categorized_services_and_extras'][category.name] = services_and_extras
    if event.surveys.exists() and request.user.has_perm('events.view_posteventsurveyresults', event.surveys.all().first()):
        context['survey_takers'] = get_user_model().objects.filter(pk__in=event.surveys.values_list('person', flat=True))
        work_order_method_choices = dict(PostEventSurvey._meta.get_field('work_order_method').choices)
        context['survey_workorder_methods'] = [work_order_method_choices[choice] for choice in event.surveys.values_list('work_order_method', flat=True)]
        context['survey_workorder_comments'] = [c for c in event.surveys.values_list('work_order_comments', flat=True) if c != '']
        context['survey_comments'] = [c for c in event.surveys.values_list('comments', flat=True) if c != '']
        context['survey_results'] = {}
        context['survey_results'].update(event.surveys.filter(services_quality__gte=0).aggregate(
            Avg('services_quality'),
            Count('services_quality'),
        ))
        context['survey_results']['services_quality__verbose_name'] = PostEventSurvey._meta.get_field('services_quality').verbose_name
        context['survey_results'].update(event.surveys.filter(lighting_quality__gte=0).aggregate(
            Avg('lighting_quality'),
            Count('lighting_quality'),
        ))
        context['survey_results']['lighting_quality__verbose_name'] = PostEventSurvey._meta.get_field('lighting_quality').verbose_name
        context['survey_results'].update(event.surveys.filter(sound_quality__gte=0).aggregate(
            Avg('sound_quality'),
            Count('sound_quality'),
        ))
        context['survey_results']['sound_quality__verbose_name'] = PostEventSurvey._meta.get_field('sound_quality').verbose_name
        context['survey_results'].update(event.surveys.filter(work_order_experience__gte=0).aggregate(
            Avg('work_order_experience'),
            Count('work_order_experience'),
        ))
        context['survey_results']['work_order_experience__verbose_name'] = PostEventSurvey._meta.get_field('work_order_experience').verbose_name
        context['survey_results'].update(event.surveys.filter(work_order_ease__gte=0).aggregate(
            Avg('work_order_ease'),
            Count('work_order_ease'),
        ))
        context['survey_results']['work_order_ease__verbose_name'] = PostEventSurvey._meta.get_field('work_order_ease').verbose_name
        context['survey_results'].update(event.surveys.filter(communication_responsiveness__gte=0).aggregate(
            Avg('communication_responsiveness'),
            Count('communication_responsiveness'),
        ))
        context['survey_results']['communication_responsiveness__verbose_name'] = PostEventSurvey._meta.get_field('communication_responsiveness').verbose_name
        context['survey_results'].update(event.surveys.filter(pricelist_ux__gte=0).aggregate(
            Avg('pricelist_ux'),
            Count('pricelist_ux'),
        ))
        context['survey_results']['pricelist_ux__verbose_name'] = PostEventSurvey._meta.get_field('pricelist_ux').verbose_name
        context['survey_results'].update(event.surveys.filter(setup_on_time__gte=0).aggregate(
            Avg('setup_on_time'),
            Count('setup_on_time'),
        ))
        context['survey_results']['setup_on_time__verbose_name'] = PostEventSurvey._meta.get_field('setup_on_time').verbose_name
        context['survey_results'].update(event.surveys.filter(crew_respectfulness__gte=0).aggregate(
            Avg('crew_respectfulness'),
            Count('crew_respectfulness'),
        ))
        context['survey_results']['crew_respectfulness__verbose_name'] = PostEventSurvey._meta.get_field('crew_respectfulness').verbose_name
        context['survey_results'].update(event.surveys.filter(price_appropriate__gte=0).aggregate(
            Avg('price_appropriate'),
            Count('price_appropriate'),
        ))
        context['survey_results']['price_appropriate__verbose_name'] = PostEventSurvey._meta.get_field('price_appropriate').verbose_name
        context['survey_results'].update(event.surveys.filter(customer_would_return__gte=0).aggregate(
            Avg('customer_would_return'),
            Count('customer_would_return'),
        ))
        context['survey_results']['customer_would_return__verbose_name'] = PostEventSurvey._meta.get_field('customer_would_return').verbose_name
        context['survey_composites'] = {}
        try:
            context['survey_composites']['vp'] = context['survey_results']['communication_responsiveness__avg']
        except TypeError:
            context['survey_composites']['vp'] = None

        crew_avg = 0
        crew_count = 4
        try:
            crew_avg += context['survey_results']['setup_on_time__avg']
        except TypeError:
            crew_count -= 1
        try:
            crew_avg += context['survey_results']['crew_respectfulness__avg']
        except TypeError:
            crew_count -= 1
        try:
            crew_avg += context['survey_results']['lighting_quality__avg']
        except TypeError:
            crew_count -= 1
        try:
            crew_avg += context['survey_results']['sound_quality__avg']
        except TypeError:
            crew_count -= 1
        if crew_count == 0:
            context['survey_composites']['crew'] = None
        else:
            context['survey_composites']['crew'] = crew_avg / crew_count

        price_avg = 0
        price_count = 2
        try:
            price_avg += context['survey_results']['pricelist_ux__avg']
        except TypeError:
            price_count -= 1
        try:
            price_avg += context['survey_results']['price_appropriate__avg']
        except TypeError:
            price_count -= 1
        if price_count == 0:
            context['survey_composites']['pricelist'] = None
        else:
            context['survey_composites']['pricelist'] = price_avg / price_count

        overall_avg = 0
        overall_count = 2
        try:
            overall_avg += context['survey_results']['services_quality__avg']
        except TypeError:
            overall_count -= 1
        try:
            overall_avg += context['survey_results']['customer_would_return__avg']
        except TypeError:
            overall_count -= 1
        if overall_count == 0:
            context['survey_composites']['overall'] = None
        else:
            context['survey_composites']['overall'] = overall_avg / overall_count

    # What the subledger says this show brought in and cost. Imported here
    # rather than at the top: finance already imports the events models, and
    # this is the only place the events app looks the other way.
    if request.user.has_perm('finance.view_subledger'):
        from finance.calculators import event_entries, event_financials
        context['finance'] = event_financials(event)
        context['finance_entries'] = event_entries(event)

    return render(request, 'uglydetail.html', context)


class CCRCreate(SetFormMsgMixin, HasPermOrTestMixin, ConditionalFormMixin, LoginRequiredMixin, CreateView):
    """ Create a new crew chief report """
    model = CCReport
    form_class = InternalReportForm
    template_name = "form_crispy.html"
    msg = "New Crew Chief Report"
    perms = 'events.add_event_report'

    def dispatch(self, request, *args, **kwargs):
        self.event = get_object_or_404(BaseEvent, pk=kwargs['event'])
        return super(CCRCreate, self).dispatch(request, *args, **kwargs)

    def user_passes_test(self, request, *args, **kwargs):
        return request.user.has_perm(self.perms, self.event)

    def get_form_kwargs(self):
        kwargs = super(CCRCreate, self).get_form_kwargs()
        kwargs['event'] = self.event
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "Crew Chief Report Created!", extra_tags='success')
        return super(CCRCreate, self).form_valid(form)

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],))


class CCRUpdate(SetFormMsgMixin, HasPermOrTestMixin, ConditionalFormMixin, LoginRequiredMixin, UpdateView):
    """ Update an existing crew chief report """
    model = CCReport
    form_class = InternalReportForm
    template_name = "form_crispy.html"
    msg = "Update Crew Chief Report"
    perms = 'events.change_ccreport'

    def user_passes_test(self, request, *args, **kwargs):
        obj = self.get_object()
        return obj.event.reports_editable and request.user.has_perm(self.perms, obj)

    def get_form_kwargs(self):
        kwargs = super(CCRUpdate, self).get_form_kwargs()
        event = get_object_or_404(BaseEvent, pk=self.kwargs['event'])
        kwargs['event'] = event
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "Crew Chief Report Updated!", extra_tags='success')
        return super(CCRUpdate, self).form_valid(form)

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],))


class CCRDelete(SetFormMsgMixin, HasPermOrTestMixin, LoginRequiredMixin, DeleteView):
    """ Delete a crew chief report """
    model = CCReport
    template_name = "form_delete_cbv.html"
    msg = "Delete Crew Chief Report"
    perms = 'events.delete_ccreport'

    def user_passes_test(self, request, *args, **kwargs):
        obj = self.get_object()
        return obj.event.reports_editable and request.user.has_perm(self.perms, obj)

    def get_object(self, queryset=None):
        """ Hook to ensure object isn't closed """
        obj = super(CCRDelete, self).get_object()
        if obj.event.closed:
            raise ValidationError("Event is closed")
        else:
            return obj

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],))


class WorkdayEntry(HasPermOrTestMixin, LoginRequiredMixin, UpdateView):
    """The client's bill payment form: which Workday fund and worktag LNL should charge for an event.

    Open to anyone who may edit the client's billing, or to anyone with the link the bill email carries
    (``?verification=`` plus ``Event2019.workday_form_hash``). Only for an event that is reviewed and billed, not yet
    paid, and not yet entered into Workday. Saving emails the Treasurer and updates the client's fund and worktag on
    file, unless the new fund would switch the client between student org and department.
    """
    model = Event2019
    form_class = WorkdayForm
    template_name = "form_crispy_workday.html"
    perms = 'events.edit_org_billing'

    def user_passes_test(self, request, *args, **kwargs):
        obj = self.get_object()
        return request.user.has_perm(self.perms, obj.org_to_be_billed) or request.GET.get('verification') == obj.workday_form_hash

    def get_initial(self):
        """
        The client's fund and worktag on file, for an event that has none of its own yet.

        Built on a copy (``super().get_initial()``): ``self.initial`` is the class's own dict, shared by every
        request the worker serves, so writing into it showed one client's fund and worktag on the next client's
        form, over that event's own.
        """
        initial = super(WorkdayEntry, self).get_initial()
        org = self.object.org_to_be_billed
        if org is None:
            return initial
        if self.object.workday_fund is None:
            initial['workday_fund'] = org.workday_fund
        if self.object.worktag is None:
            initial['worktag'] = org.worktag
        return initial

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        # What the client sent last time, read now: by the time form_valid runs, the form has already copied the new
        # values onto the event. Only this form sets the worktag, so a worktag on the event is what says the form was
        # filled out before. The fund alone can be on the event without one.
        self.previous = {name: getattr(self.object, name) for name in WorkdayForm.Meta.fields}
        self.previous_entered_by = self.object.workday_entered_by
        self.is_update = is_update = bool(self.object.worktag)
        if self.object.closed:
            messages.add_message(request, messages.ERROR, 'Event is closed.')
            return HttpResponseRedirect(reverse('events:detail', args=(self.object.pk,)))
        if not self.object.reviewed:
            messages.add_message(request, messages.ERROR, 'Event has not been reviewed for billing.')
            return HttpResponseRedirect(reverse('events:detail', args=(self.object.pk,)))
        if not self.object.billings.exists():
            messages.add_message(request, messages.ERROR, 'Event has not yet been billed.')
            return HttpResponseRedirect(reverse('events:detail', args=(self.object.pk,)))
        if self.object.paid:
            messages.add_message(request, messages.ERROR, 'Event has already been paid.')
            return HttpResponseRedirect(reverse('events:detail', args=(self.object.pk,)))
        if self.object.entered_into_workday:
            messages.add_message(request, messages.ERROR, 'An Internal Service Delivery has already been created in '
                                                          'Workday for this event. The worktag to charge can no longer '
                                                          'be edited through this website.')
            return HttpResponseRedirect(reverse('events:detail', args=(self.object.pk,)))
        if is_update:
            messages.add_message(request, messages.INFO, 'This bill payment form has already been filled out by {}. '
                                                         'You are editing it.'.format(self.object.workday_entered_by))
        return super(WorkdayEntry, self).dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        # Imported here rather than at the top: finance already imports the events models.
        from finance.models import changes_client_type

        # Automatically add the user who submitted the workday form to the client
        org = self.object.org_to_be_billed
        if org is not None and self.request.user not in org.associated_users.all():
            set_revision_comment("Entered Workday billing info for {}. User automatically added to client.".format(
                self.object.event_name), form)
            org.associated_users.add(self.request.user)
        else:
            set_revision_comment("Entered Workday billing info", form)
        # Keep the client's workday info on file current, so their next bill's form is pre-filled with what they
        # used last. Not when it is a fund of the other kind: the fund on file says whether the client is a student
        # org or a department, and one show paid from elsewhere must not change that. The event keeps what was sent.
        if (org is not None and (org.workday_fund, org.worktag) != (self.object.workday_fund, self.object.worktag)
                and not changes_client_type(org, self.object.workday_fund)):
            org.workday_fund = self.object.workday_fund
            org.worktag = self.object.worktag
            org.save()
        self.email_treasurer(form)
        self.object.workday_entered_by = self.request.user
        messages.success(self.request, "Billing info received. Please approve the Internal Service Delivery in "
                                       "Workday when you receive it.", extra_tags='success')
        return super(WorkdayEntry, self).form_valid(form)

    def email_treasurer(self, form):
        """
        Tell the Treasurer the workday info has arrived and the ISD can be created, or, when the client is editing
        info they already sent, exactly what changed.

        Everything in the body is escaped: the event email template marks it safe, and the worktag and comments are
        typed by the client.
        """
        def shown(name, value):
            if name == 'workday_fund':
                value = dict(form.fields[name].choices).get(value, value)
            return escape(value) if value not in (None, '') else '(blank)'

        if self.is_update:
            changes = ['{}: {} → {}'.format(form[name].label, shown(name, self.previous[name]),
                                            shown(name, getattr(self.object, name)))
                       for name in WorkdayForm.Meta.fields
                       if (self.previous[name] or None) != (getattr(self.object, name) or None)]
            subject = 'Event Workday Info Updated'
            body = '{} updated the workday billing info for this event. It had been entered by {}.\n\n'.format(
                escape(self.request.user), escape(self.previous_entered_by or 'nobody on record'))
            body += 'Changed:\n' + '\n'.join(changes) if changes else 'Nothing was changed.'
        else:
            subject = 'Worktag Received: {}'.format(self.object.event_name)
            body = '{} entered the workday billing info for this event. It is ready for an Internal Service ' \
                   'Delivery.\n\n'.format(escape(self.request.user))
            body += '\n'.join('{}: {}'.format(form[name].label, shown(name, getattr(self.object, name)))
                              for name in WorkdayForm.Meta.fields)
        EventEmailGenerator(event=self.object, subject=subject, to_emails=settings.EMAIL_TARGET_T, body=body).send()

    def get_success_url(self):
        return reverse("events:detail", args=(self.object.pk,))
