"""The event page (``viewevent``, template ``uglydetail.html``). Each tab is a partial,
``partials/_event_tab_*.html``, and each ``_..._tab`` function here gathers what one of them draws."""
import datetime

from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch, prefetch_related_objects
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from reversion.models import Version

from accounts.perms import open_profiles
from events.forms import CountsAsForm, PullItemForm
from events import checkin as checkin_rules
from events import clients, crew, documents, pricing, reports, surveys
from events.places import rain_place
from events.progress import clients_next_step, next_step, tab_flags
from events.states import OFF, SETTLED, State, TO_COME
from events.visibility import can_view
from events.models import (BaseEvent, CrewNote, CrewSignup, Event2019, EventAttachment, EventLocation, ExtraInstance,
                           Position, ServiceInstance, StatusChange, rows_of, with_2012)
from helpers.challenges import is_officer_or_superuser
from .access import check_can_view
from .documents import can_read
from .flow import WorkdayEntry, why_no_worktag
from .steps import buttons


def schedule_by_day(event):
    """
    The event page's Schedule tab. First, its parts under the day each starts, in time order: the list a phone and a
    printout show. Second, what its hour-by-hour grid draws (``static/js/event-schedule.js``), or None for an event
    whose time isn't known yet and has no parts: each part as a block, and the event's own run shaded behind them, or
    drawn as the one block when it has no parts. The grid opens on the first day anything starts, as many days wide
    as everything runs (a week at most, then arrows), and shows only the hours that have something in them, with an
    hour to spare either side.
    """
    parts = sorted(rows_of(event.occurrences, 'location'), key=lambda part: part.start)
    by_day = {}
    for part in parts:
        by_day.setdefault(timezone.localtime(part.start).date(), []).append(part)
    days = [{'date': day, 'parts': day_parts} for day, day_parts in sorted(by_day.items())]
    if not parts and event.time_unknown:
        return days, None

    def block(name, start, end, **more):
        # Local times with no zone, as the calendar feeds send them (events.cal): FullCalendar has no zones of its own.
        return {'title': name, 'start': timezone.make_naive(start).isoformat(),
                'end': timezone.make_naive(end).isoformat(), **more}

    def place(part):
        return str(part.location) if part.location_id and part.location_id != event.location_id else ''
    if parts:
        blocks = [block(part.name, part.start, part.end,
                        extendedProps={'place': place(part), 'off': not part.display_on_cal},
                        classNames=['lnl-part'] + ([] if part.display_on_cal else ['lnl-part-off'])) for part in parts]
        blocks.append(block(event.event_name, event.datetime_start, event.datetime_end, display='background',
                            classNames=['lnl-run']))
    else:
        blocks = [block(event.event_name, event.datetime_start, event.datetime_end, classNames=['lnl-part'])]
    spans = [(timezone.localtime(part.start), timezone.localtime(part.end)) for part in parts] or [
        (timezone.localtime(event.datetime_start), timezone.localtime(event.datetime_end))]
    first, last, early, late = None, None, 24, 0
    for start, end in spans:
        end = max(start, end)
        midnight = end.time() == datetime.time(0) and end.date() > start.date()  # ends as the day does
        last_day = (end - datetime.timedelta(days=1)).date() if midnight else end.date()
        first = min(first or start.date(), start.date())
        last = max(last or last_day, last_day)
        if last_day > start.date():  # runs overnight: every hour of the day can hold some of it
            early, late = 0, 24
        else:
            early = min(early, start.hour)
            late = max(late, 24 if midnight else end.hour + (1 if end.minute or end.second else 0))
    return days, {
        'first': first.isoformat(), 'days': min((last - first).days + 1, 7),
        'from': '%02d:00:00' % max(early - 1, 0), 'to': '%02d:00:00' % min(max(late + 1, early + 2), 24),
        'blocks': blocks,
    }


def _more_links(user, event):
    """The links that head the event page's More menu, for this person: each a dict of ``label``, ``url``, ``icon`` and
    ``new_tab``. The unusual steps (``steps.buttons``) go under them, and with neither the menu is left out."""
    links = []
    if getattr(event, 'event_id', None):  # only a 2019 event has one, once 25Live knows it
        links.append({'label': "Open in 25Live", 'icon': 'box-arrow-up-right', 'new_tab': True,
                      'url': 'https://25live.collegenet.com/pro/wpi#!/home/event/%s/details' % event.event_id})
    if isinstance(event, Event2019) and (user.has_perm('events.make_slide_decks')
                                         or user.has_perm('events.make_crew_calls')):
        links.append({'label': "Picture for calls and slides", 'url': reverse('events:picture-edit', args=[event.pk]),
                      'icon': 'image'})
    if not getattr(event, 'night', None):  # attached already, the header says which night, with Change
        if user.has_perm('projection.change_filmshowing'):
            links.append({'label': "Attach to a film showing", 'icon': 'collection-play',
                          'url': reverse('projection:event-film-showing', args=[event.pk])})
        if user.has_perm('projection.add_filmshowing') and event.has_projection:
            links.append({'label': "Make a film showing from this event", 'icon': 'plus-lg',
                          'url': reverse('projection:film-showing-new') + '?from=%d' % event.pk})
    if user.has_perm('events.add_raw_event'):
        links.append({'label': "Duplicate", 'url': reverse('events:duplicate', args=[event.pk]), 'icon': 'copy'})
    return links


def _in_calendar(user, event):
    """``crew`` when the job already puts the event in their calendar as crew, ``invites_off`` for crew who turned their
    crew invites off in Preferences, ``follow`` when they asked for it (Add to my calendar), ``over`` when the event is
    over or called off, where adding it would do nothing, or None."""
    from accounts.models import UserPreferences
    on_crew = any(position.person_id == user.pk for position in event.positions.all())
    invites_off = on_crew and UserPreferences.objects.filter(user=user, crew_invites=False).exists()
    if on_crew and not invites_off:
        return 'crew'
    if event.followers.filter(person=user).exists():
        return 'follow'
    if event.state in OFF or checkin_rules.last_end(event) < timezone.now():
        return 'over'
    return 'invites_off' if invites_off else None


@login_required
def viewevent(request, id):
    """The event page. Its tabs are ``partials/_event_tab_*.html``, and each function below gathers what one of
    them draws."""
    event = get_object_or_404(BaseEvent.objects.select_related(
        'kind', 'location__building', 'contact', 'submitted_by', 'lnl_contact', 'billing_org'), pk=id)
    user = request.user
    _load_people(event)
    check_can_view(user, event)
    sees_prices = user.has_perm('events.view_event_billing', event)
    _load_event_page(event, sees_prices)
    context = {
        'event': event, 'next_step': next_step(event), 'steps': buttons(user, event),
        'settled': event.state in SETTLED, 'tab_flags': tab_flags(event),
        'as_client': _as_client(user, event),
        # Not .get_unique(): it skips versions where only a related row (a service, an extra) changed.
        'history': list(Version.objects.get_for_object(event).select_related('revision__user').defer('serialized_data')),
        **_when_and_where(user, event), **_crew_tab(user, event), **_services_tab(user, event), **_gear_tab(user, event),
        **_reports_tab(user, event), **_books(user, event)}
    if sees_prices:
        context.update(_billing_tab(user, event))
    if context['as_client']:
        context.update(_in_clients_words(user, event, context))
    context['sees_survey'] = surveys.may_see_results(user, event)
    if context['sees_survey']:
        context['survey'] = surveys.results(event)
        context['survey_plan'] = surveys.plan(event)
    context['more_links'] = _more_links(user, event)
    context['in_calendar'] = _in_calendar(user, event)
    context['opens'] = open_profiles(user, _people_named(event, context))
    return render(request, 'uglydetail.html', context)


def _people_named(event, context):
    """Everyone the page's lists name, so whose profile opens for the reader is asked once for them all."""
    return [
        *(row.person for row in context['positions']), *(signup.person for signup, _ in context['stagehand_rows']),
        *(row.person for row in context['walk_ups']), *(record.user for record in context.get('checked_in', ())),
        *(record.user for record in context.get('forgotten', ())),
        *(who for hour in context['hours'] for who in (hour.user, hour.typed_by)),
        *(duty.person for duty in context.get('group_reports', ())),
        *(change.by for change in event.status_changes.all()), *(version.revision.user for version in context['history']),
        *(file.uploaded_by for file in event.attachments.all()),
        *(document.sent_by for document in context.get('documents', ()))]


def _as_client(user, event):
    """Whether they read the event's page as its client: someone who asked for it, or one of its clients' or payer's
    people. Never an officer, nor anyone else who sees every event's billing, who may have entered it for its client, nor
    its crew chief before the review, who has things to do on it."""
    if is_officer_or_superuser(user) or user.has_perm('events.view_event_billing'):
        return False
    if event.state != State.REVIEWED and reports.is_chief(user, event):
        return False
    if user.pk in (event.contact_id, event.submitted_by_id):
        return True
    clients = [*event.org.all(), *([event.billing_org] if event.billing_org else [])]
    return any(org.user_in_charge_id == user.pk or user in org.associated_users.all() for org in clients)


def _in_clients_words(user, event, context):
    """What a client's page says instead: where the event stands in words for them, and none of what officers and crew
    still have to do, such as a chief to find, a report that is due, a price to fix or a quote to make again. Gear that
    isn't back stays, since they are who has it."""
    pay = None
    if event.state == State.REVIEWED and not event.not_ours:
        step, pay = _clients_step(user, event)
        if event.costs_billed:  # as next_step says it
            step = (step[0], 'Canceled. ' + step[1])
    else:
        step = clients_next_step(event)
    if pay:
        context['steps']['main'].insert(0, pay)
    return {'next_step': step, 'tab_flags': {name: words for name, words in context['tab_flags'].items() if name == 'gear'},
            'stale_quote': None, 'price_problems': [], 'loose_lines': []}


def _clients_step(user, event):
    """What ``next_step`` says once an event is reviewed, in words for its client, and a button to the Workday form for
    whoever it is open to: ``((tone, sentence), button or None)``."""
    from finance.billing import CREATE_ISD, PAID, READY, WAITING_ON_APPROVAL, WAITING_ON_CLIENT, stage_of
    stage = stage_of(event)
    # Asked as the form itself does. A multi-bill's events have no form of their own.
    pays = isinstance(event, Event2019) and user.has_perm(WorkdayEntry.perms, event.org_to_be_billed)
    form_open = pays and why_no_worktag(event) is None

    def button(label, style):
        return {'label': label, 'url': reverse('events:worktag-form', args=[event.pk]), 'style': style}

    if stage == READY:
        return ('waiting', "LNL is preparing the bill."), None
    if stage == WAITING_ON_CLIENT:
        if form_open:
            return ('attention', "Bill sent. Enter your worktag to pay it."), button("Pay with Workday", 'btn-primary')
        if pays:
            return ('attention', "Bill sent, with other events on it. Contact the Treasurer to pay it."), None
        return ('waiting', "Bill sent. Not paid yet."), None
    if stage == CREATE_ISD:
        return (('waiting', "Worktag received. LNL charges it in Workday next."),
                button("Change worktag", 'btn-outline-secondary') if form_open else None)
    if stage == WAITING_ON_APPROVAL:
        return ('waiting', "Waiting for the Internal Service Delivery to be approved in Workday."), None
    if stage == PAID:
        return ('done', "Paid."), None
    return ('done', "Nothing to pay."), None


def _load_people(event):
    """The event's clients and crew, loaded before anything asks who this person is to it. The permission rules
    (``events/perms.py``) read the rows that came with an event, and ask the database once for each client when they
    didn't, which someone with no site-wide permission pays for."""
    prefetch_related_objects(
        [event], 'org__associated_users', Prefetch('positions', Position.objects.select_related('person', 'from_group')
                                 .prefetch_related('occurrences', 'areas__category')))


def _load_event_page(event, sees_prices):
    """Load once what the event page reads again and again. It only shows the event, so nothing here can go stale."""
    prefetch_related_objects(
        [event], 'occurrences__location', 'ccreport_set', 'billings__billingemail_set',
        'multibillings__multibillingemail_set', 'multibillings__events', 'pull_list__source',
        Prefetch('signups', CrewSignup.objects.select_related('person').prefetch_related('occurrences')),
        Prefetch('status_changes', StatusChange.objects.select_related('by')),
        Prefetch('attachments', EventAttachment.objects.select_related('uploaded_by')),
        Prefetch('crew_notes', CrewNote.objects.select_related('author')),
        Prefetch('places', EventLocation.objects.select_related('location', 'role')),
        Prefetch('serviceinstance_set', ServiceInstance.objects.select_related('service__category')
                 .prefetch_related('answers__prompt')),
        Prefetch('extrainstance_set', ExtraInstance.objects.select_related('extra__category')))
    if sees_prices:
        pricing.load([event])
    with_2012([event])


def _when_and_where(user, event):
    """The Schedule tab, the rain plan, and the events this one replaced or was replaced by."""
    days, grid = schedule_by_day(event)
    context = {'schedule_days': days, 'schedule_grid': grid, 'rain': rain_place(event),
               # Without a part before the start, crew can't check in until it, so whoever sets the times is reminded
               'no_setup': (isinstance(event, Event2019) and event.state in TO_COME and not event.time_unknown
                            and event.kind.needs_crew and event.kind.checkin_allowed
                            and checkin_rules.opened_by(event) is None),
               'can_call_rain': event.state in TO_COME,
               'replaced_by': [copy for copy in event.copies.filter(rescheduled=True) if can_view(user, copy)]}
    if event.rescheduled and event.copied_from and can_view(user, event.copied_from):
        context['replaces'] = event.copied_from
    return context


def _crew_tab(user, event):
    """Who is assigned, signed up and checked in, each with what they turned up for, and everyone's hours."""
    is_event2019 = isinstance(event, Event2019)
    positions = list(event.positions.all())
    came = {row.person.pk: row for row in crew.turnout(event)} if is_event2019 else {}
    context = {
        'hours': event.hours.select_related('user', 'category', 'service__category', 'typed_by'),
        'positions': positions,
        'chief_rows': [(row, came.get(row.person_id)) for row in positions if row.is_chief],
        'assigned_rows': [(row, came.get(row.person_id)) for row in positions if not row.is_chief],
        'stagehand_rows': [(signup, came.get(signup.person_id)) for signup in event.signups.all()],
        'walk_ups': [row for row in came.values() if row.who == 'walk-up'],
        'checkin_open': is_event2019 and checkin_rules.opens_at(event) <= timezone.now(),
        'can_sign_up': crew.can_sign_up(user, event),
        'signed_up': any(signup.person_id == user.pk for signup in event.signups.all()),
        'out_of_step': crew.out_of_step(event) if event.state not in SETTLED else [], 'out_of_step_text': crew.OUT_OF_STEP}
    if is_event2019:
        context['checked_in'] = event.crew_attendance.filter(active=True).select_related('user')
        context['forgotten'] = crew.forgotten(event)
        context['my_check_in'] = _my_check_in(user, event)
    return context


def _my_check_in(user, event):
    """The Crew tab's check-in bar, as Home's: 'out' while this person is checked in here, 'in' while they can check in
    here now and aren't checked in anywhere. None otherwise."""
    record = crew.current_check_in(user)
    if record:
        return 'out' if record.event_id == event.pk else None
    if checkin_rules.open_events().filter(pk=event.pk).exists() and crew.may_check_in(user, event):
        return 'in'
    return None


def _services_tab(user, event):
    """What is booked, as ``(services, extras)`` for each category that has either. The services page changes what is
    booked for whoever may adjust the charges, and only the notes on it for whoever may edit the event's details."""
    context = {'edits_services': not event.closed and (
        user.has_perm('events.adjust_event_charges', event)
        or bool(event.serviceinstance_set.all()) and user.has_perm('events.edit_event_text', event))}
    # A 2012 event's extras are listed under the services it keeps on itself
    if event.serviceinstance_set.all() or isinstance(event, Event2019) and event.extrainstance_set.all():
        booked = {}
        for line in event.serviceinstance_set.all():
            booked.setdefault(line.service.category, ([], []))[0].append(line)
        for line in event.extrainstance_set.all():
            booked.setdefault(line.extra.category, ([], []))[1].append(line)
        context['categorized_services_and_extras'] = {
            category.name: booked[category] for category in sorted(booked, key=lambda c: (c.order, c.name))}
    return context


def _gear_tab(user, event):
    """The pull list, and the files and gear of its group. A rental of LNL's gear has no services: its Gear tab lists what
    it is charged for instead, going out and coming back."""
    priced_by_gear = isinstance(event, Event2019) and event.kind.priced_by_gear
    on_crew = crew.on_crew(user, event)
    context = {'priced_by_gear': priced_by_gear, 'out_and_back': priced_by_gear,
               'still_out': crew.still_out(event) if priced_by_gear else [],
               'edits_gear': priced_by_gear and not event.closed and user.has_perm('events.adjust_event_charges', event),
               'sees_prices': priced_by_gear and (on_crew or user.has_perm('events.view_event_billing', event)),
               'on_crew': on_crew, 'pull_places': crew.pull_list_by_place(event),
               'can_pull': on_crew and not event.closed}
    if context['can_pull']:
        context['pull_form'] = PullItemForm.for_adding(event)
    if event.group_id:  # the group's own, shown on each of its events (docs/plans/group-tabs.md, G7)
        context['group_files'] = list(event.group.attachments.all())
        context['group_gear'] = list(event.group.pull_list.select_related('source'))
    return context


def _reports_tab(user, event):
    """The crew chief reports and crew notes, with one button for reports: a chief's own until it is in, then the Edit
    beside it is the way back. Officers add anyone's, their own included, on the same page. A report on the whole group
    has no Edit here, so the button stays."""
    context = {'reports': reports.with_departments(reports.readable(user, event.submitted_reports)), 'can_note': reports.may_note(user, event),
               'my_note': next((note for note in event.crew_notes.all() if note.author_id == user.pk), None)}
    own_in = any(report.crew_chief_id == user.pk and not report.draft for report in event.ccreport_set.all())
    if reports.is_chief(user, event) and not own_in:
        context['report_button'] = ('Write report', reports.write_url(event=event), 'pencil')
    elif user.has_perm('events.add_event_report'):
        context['report_button'] = ('Add report', reverse('events:reports:new', args=[event.pk]), 'plus-lg')
    if event.group_id and event.datetime_end < timezone.now():
        context['group_reports'] = [duty for duty in reports.missing(event__group=event.group_id) if duty.group]
    return context


def _books(user, event):
    """What the subledger says this show brought in and cost: all of it for those who see the books, only the costs for
    those who see every event's billing. Imported here because finance imports the events models."""
    if user.has_perm('finance.view_subledger'):
        from finance.activity import Prices
        from finance.calculators import event_entries, event_financials
        prices = Prices()
        return {'finance': event_financials(event, prices=prices), 'finance_entries': event_entries(event, prices)}
    if user.has_perm('events.view_event_billing'):
        from finance.calculators import costs_of
        return {'costs': costs_of([event])}
    return {}


def _billing_tab(user, event):
    """The quotes and invoices sent, and what is off about the prices, for those who see them."""
    # The group's are left out for someone who isn't on every event in it
    sent = [document for document in documents.history(event) if document.event_id or can_read(user, document)]
    context = {'documents': sent, 'revised_quote': documents.revised_quote(event, sent),
               'stale_quote': documents.stale_quote(event, sent),
               'sends_documents': user.has_perm('events.send_event_documents') and documents.can_quote(event),
               'price_problems': pricing.problems(event), 'loose_lines': pricing.loose_lines(event)}
    if user.has_perm('events.edit_event_fund'):
        context['sga_warning'] = clients.sga_warning(event)
        from finance.models import client_type_answer  # finance imports the events models
        context['counts_as'] = client_type_answer(event)
        if not event.lnl_own:
            context['counts_as_form'] = CountsAsForm(event=event)
    return context
