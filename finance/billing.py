"""
Where each bill stands, and what comes next.

Billing an event runs through the same steps every time. The Treasurer bills
the client, the client confirms the worktag to charge, the Treasurer creates
the Internal Service Delivery (ISD) in Workday and records its number, the
client approves it, the money arrives, and the event is closed. This module
decides which of those steps a bill is waiting on: its *stage*. The Billing
page lists bills by stage, the event page's *Next step* box shows one event's,
and the Owed to LNL report labels each debt with it, so the three always
agree.

A stage is read off what the bill and its event record:

======================  =====================================================
Stage                   Read off
======================  =====================================================
Ready to bill           Reviewed, with no bill; or a bill that was never
                        sent, which is shown as *Not sent*
No bill needed          The Treasurer decided the event is not billed
                        (:class:`~finance.models.NoBillNeeded`)
Waiting on client       The bill has been sent (emailed, or marked sent
                        by the Treasurer) and no worktag has come back
Create ISD              A worktag has come back: through the bill's form, onto
                        the event, or recorded on the bill by the Treasurer
Waiting on approval     The ISD's number is recorded on the bill, or, for a
                        bill from before the number was kept, the event is
                        marked entered into Workday (:func:`isd_made`)
Paid                    The bill is paid and the event is still open
======================  =====================================================

Only events reviewed for billing and not yet closed have a stage: before the
review the event belongs to the VP, and closing it is the last step. The bill
that stands for an event is its latest own bill, else its latest multi-bill
(:func:`finance.calculators.latest_bill`), the same one finance's figures
read. A multi-bill is one row for all its events. It has no form for the
client, so its worktag is always the one the Treasurer records.

A bill is paid when the Treasurer says so, never on its own. The ingestion
queue offers to mark it paid when the payment being settled covers it, and the
*Mark paid* form does it for anything else; see *Payments* below. Then the
event is closed, from its own page or the Billing page (*Closing*), and the
weekly digest lists whatever has waited too long (*The weekly digest*).
"""
import datetime
import logging
from collections import Counter, OrderedDict

from django.contrib.contenttypes.models import ContentType
from django.db import router
from django.db.models import Max, Min, Prefetch, Q, Sum, prefetch_related_objects
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from reversion.models import Version

from data.dates import day_end, midnight
from events import pricing
from events.checkin import not_over
from events.models import HAS_PROJECTION, BaseEvent, Event2019, Organization, events_with_projection
from events.visibility import visible_to
from events.states import LOCKED, State
from events.workflow import move, moves
from finance.calculators import EVENT_SPENDING, bill_payments, days_owed, latest_bill, latest_bills, received_by_event
from finance.models import (ZERO, Billing, MultiBilling, NoBillNeeded, ParsedTransaction, RuleOverride, books_start_date,
                            client_of, dollars, finance_settings, fiscal_year_bounds, fiscal_year_for, held, local_day,
                            money, no_bill_needed_for)

logger = logging.getLogger(__name__)

READY = 'ready'
NO_BILL_NEEDED = 'no-bill-needed'
WAITING_ON_CLIENT = 'waiting-on-client'
CREATE_ISD = 'create-isd'
WAITING_ON_APPROVAL = 'waiting-on-approval'
PAID = 'paid'

#: Each stage's name, in the order a bill passes through them. *No bill
#: needed* sits beside *Ready to bill*, as the other way out of it.
STAGES = OrderedDict((
    (READY, "Ready to bill"),
    (NO_BILL_NEEDED, "No bill needed"),
    (WAITING_ON_CLIENT, "Waiting on client"),
    (CREATE_ISD, "Create ISD"),
    (WAITING_ON_APPROVAL, "Waiting on approval"),
    (PAID, "Paid"),
))

#: What each stage is waiting for, as a sentence.
STAGE_HELP = {
    READY: "Reviewed. Not billed yet.",
    NO_BILL_NEEDED: "Not billed. Close each event once it's done.",
    WAITING_ON_CLIENT: "Bill sent. Waiting on the client's worktag.",
    CREATE_ISD: "Worktag received. Create the ISD in Workday, then record its number.",
    WAITING_ON_APPROVAL: "ISD in Workday. Waiting on the client's approval and the money.",
    PAID: "Paid. Close the event once it's done.",
}

#: The memo an ISD is given in Workday: these words, then what is billed. The
#: ingestion queue reads the event back out of it when the payment arrives
#: (``finance.suggestions.ISD_MEMO_PREFIX``).
ISD_MEMO = "Lens and Lights services for %s"

#: How a change is described in the event's history when the client sends a
#: worktag through the bill's form, and when an event was marked entered into
#: Workday before ISD numbers were recorded. The day each was last saved is
#: the day the bill reached that stage, for a bill with no date of its own.
WORKTAG_SENT_COMMENT = "Entered Workday billing info"
WORKDAY_ENTERED_COMMENT = "Marked entered into Workday"


class BillItem:
    """
    One row of the Billing page: an event billed on its own, or a multi-bill
    with every event on it.

    ``since`` is the day the item reached its stage, from which ``days`` is
    counted. ``not_sent`` marks a bill that exists but was never sent,
    which is still ready to bill. ``no_bill`` is the event's *No bill needed*
    record, when it has one.

    ``received``, ``owed``, ``days_owed`` and ``last_payment`` are what has
    been filed against the bill, filled in by :func:`attach_payments`; ``None``
    until then, and for a bill whose payments were never imported. ``not_over``
    says one of its events isn't over yet (:func:`attach_closing`), and
    ``worktag_unconfirmed`` that the Treasurer went ahead without the client
    confirming the worktag (:func:`attach_unconfirmed`).
    """

    def __init__(self, stage, events, bill=None, since=None, not_sent=False, no_bill=None):
        self.stage = stage
        self.events = events
        self.bill = bill
        self.since = since
        self.not_sent = not_sent
        self.no_bill = no_bill
        self.received = self.owed = self.days_owed = self.last_payment = None
        self.not_over = False
        self.worktag_unconfirmed = False

    def __repr__(self):
        return '<BillItem %s: %s>' % (self.stage, self.name)

    @property
    def is_multibill(self):
        return isinstance(self.bill, MultiBilling)

    @property
    def key(self):
        """ What names the item in a form: ``e`` and the event's pk, or ``m`` and the multi-bill's. """
        if self.is_multibill:
            return 'm%s' % self.bill.pk
        return 'e%s' % self.event.pk

    @property
    def event(self):
        """ The event, for one billed on its own; the first, for a multi-bill. """
        return self.events[0] if self.events else None

    @property
    def name(self):
        return self.bill.display_name if self.is_multibill else self.event.event_name

    @property
    def paid_multibill(self):
        """ For a bill of an event's own that wasn't sent: the paid multi-bill the event is on too, if any. """
        if not self.not_sent or self.is_multibill:
            return None
        return next((bill for bill in held(self.event, 'multibillings') if bill.date_paid), None)

    @property
    def stage_label(self):
        return STAGES[self.stage]

    @property
    def client(self):
        """ Who is billed: a multi-bill's *Bill to*, or the event's client. """
        if self.is_multibill:
            return self.bill.org
        return client_of(self.event)

    @property
    def date(self):
        """ The day the (first) event started, which decides its fiscal year. """
        if self.event is not None:
            return timezone.localtime(self.event.datetime_start).date()
        return self.bill.date_billed

    @property
    def fiscal_year(self):
        return fiscal_year_for(self.date)

    @property
    def url(self):
        if self.is_multibill:
            return reverse('finance:multibill-detail', args=(self.bill.pk,))
        return reverse('events:detail', args=(self.event.pk,))

    @property
    def days(self):
        """
        Whole days the item has been at its stage, or ``None`` when that is not
        known. Never fewer than none, whatever date was typed.
        """
        if self.since is None:
            return None
        return max((timezone.localdate() - self.since).days, 0)

    @property
    def price_now(self):
        """
        What the bill would come to if it were made today: the event's price,
        or what the multi-bill's events and charges add up to.
        """
        if not hasattr(self, '_price_now'):
            if self.is_multibill:
                self._price_now = self.bill.breakdown()['total']
            else:
                try:
                    self._price_now = money(self.event.cost_total)
                except Exception:
                    # A price the events app cannot work out is no price, not
                    # a crash on the Billing page.
                    logger.exception("Event %s could not be priced", self.event.pk)
                    self._price_now = None
        return self._price_now

    @property
    def amount(self):
        """ What was billed, or, before there is a bill, what would be. """
        if self.bill is not None:
            return money(self.bill.amount)
        return self.price_now

    @property
    def price_differs(self):
        """ Whether an unpaid bill no longer matches what its event(s) cost now. """
        if self.bill is None or self.bill.date_paid or self.price_now is None:
            return False
        return money(self.bill.amount) != self.price_now

    @property
    def suggest_no_bill(self):
        """
        Whether to suggest *No bill needed*, for SGA-funded: an event with no
        bill that is marked SGA-funded and comes to $0, which it does when it
        has no rentals or one-off charges. Only a suggestion; the Treasurer
        decides.
        """
        return (self.bill is None and self.no_bill is None
                and getattr(self.event, 'is_sga_funded', False) and self.price_now == ZERO)

    @property
    def last_sent(self):
        """ When the bill last went to the client, by email or otherwise, or ``None``. See :func:`sent_on`. """
        return None if self.bill is None else sent_on(self.bill)

    @property
    def sent_by_hand(self):
        """ Whether the bill last went out some other way than its email: marked sent by the Treasurer. """
        return self.bill is not None and self.bill.sent_on is not None and self.bill.sent_on == self.last_sent

    @property
    def memo(self):
        """ The ISD memo: "Lens and Lights services for" the event, or the multi-bill's name. """
        return ISD_MEMO % self.name

    @property
    def client_worktag(self):
        """ What the client sent through the bill's form: ``(worktag, fund)``, blank for a multi-bill. """
        if self.is_multibill:
            return '', None
        return (getattr(self.event, 'worktag', None) or ''), getattr(self.event, 'workday_fund', None)

    @property
    def worktag(self):
        """ The worktag to charge: the one recorded on the bill, else the one the client sent. """
        if self.bill is not None and self.bill.worktag_charged:
            return self.bill.worktag_charged
        return self.client_worktag[0]

    @property
    def fund_number(self):
        """ The Workday fund to charge, as a number, or ``None``. """
        if self.bill is not None and self.bill.worktag_charged:
            return self.bill.fund_charged
        return self.client_worktag[1]

    @property
    def fund(self):
        """ The fund to charge as Workday writes it ("810-FD"), or ``''``. """
        return '%s-FD' % self.fund_number if self.fund_number else ''

    @property
    def worktag_disagrees(self):
        """
        Whether the client's form says one worktag and the bill another: the
        Treasurer recorded one from an email, and the client then used the
        form as well.
        """
        sent = self.client_worktag[0]
        return bool(self.bill is not None and self.bill.worktag_charged and sent
                    and sent.upper() != self.bill.worktag_charged.upper())

    @property
    def requester(self):
        """
        Who asked for the work, for the ISD's requester: the event's contact,
        or, for a multi-bill, its client's owner, else its first
        event's contact.
        """
        if self.is_multibill and self.bill.org_id and self.bill.org.user_in_charge_id:
            return self.bill.org.user_in_charge
        return getattr(self.event, 'contact', None)

    @property
    def isd_differs(self):
        return self.bill is not None and self.bill.isd_differs

    @property
    def covered(self):
        """ Whether the payments received against this unpaid bill add up to it. """
        return (self.bill is not None and not self.bill.date_paid
                and bool(self.received) and self.owed == ZERO)

    @property
    def close_refusal(self):
        """ Why the Billing page will not close this item, or ``None``. See :func:`close_refusal`. """
        return close_refusal(self)

    @property
    def paid_url(self):
        """ The *Mark paid* form. """
        if self.is_multibill:
            return reverse('finance:multibill-paid', args=(self.bill.pk,))
        return reverse('finance:bill-paid', args=(self.event.pk, self.bill.pk))

    @property
    def pdf_url(self):
        if self.is_multibill:
            return reverse('finance:multibill-pdf', args=(self.bill.pk,))
        return reverse('events:bills:pdf', args=(self.event.pk,))

    @property
    def sent_url(self):
        """ The *Mark sent* form, for a bill that reached the client some other way than its email. """
        if self.is_multibill:
            return reverse('finance:multibill-sent', args=(self.bill.pk,))
        return reverse('finance:bill-sent', args=(self.event.pk, self.bill.pk))

    @property
    def worktag_url(self):
        """ Where the Treasurer records the worktag a client sent by email. """
        if self.is_multibill:
            return reverse('finance:multibill-worktag', args=(self.bill.pk,))
        return reverse('finance:bill-worktag', args=(self.event.pk, self.bill.pk))

    @property
    def isd_url(self):
        """ Where the Treasurer records the ISD. """
        if self.is_multibill:
            return reverse('finance:multibill-isd', args=(self.bill.pk,))
        return reverse('finance:bill-isd', args=(self.event.pk, self.bill.pk))


def _last_emailed(emails):
    """ The day the latest of these bill emails went out, or ``None`` if none did. """
    sent = [email.sent_at for email in emails if email.sent_at is not None]
    return local_day(max(sent)) if sent else None


def sent_on(bill):
    """
    The day a bill last went to its client: the latest email that sent it, or
    the day the Treasurer marked it sent some other way (``sent_on``),
    whichever is later. ``None`` if neither.
    """
    emails = bill.multibillingemail_set.all() if isinstance(bill, MultiBilling) else bill.billingemail_set.all()
    days = [day for day in (_last_emailed(emails), bill.sent_on) if day is not None]
    return max(days) if days else None


def _reviewed_day(event):
    """ The day an event was reviewed for billing, or, with no record of it, the day it ended. """
    change = event.reviewed_change
    return local_day(change.at if change and change.known else event.datetime_end)


def _history_days(events, comment):
    """
    ``{event pk: day}`` of the latest change to each event saved under
    ``comment`` in its history, for the events that have one.
    """
    if not events:
        return {}
    types = list(ContentType.objects.get_for_models(BaseEvent, Event2019).values())
    # ``db`` changes nothing in what is found: the index on an object's versions starts with it, and without it
    # this reads every version of every event.
    rows = (Version.objects.filter(db=router.db_for_write(BaseEvent), content_type__in=types,
                                   object_id__in=[str(e.pk) for e in events],
                                   revision__comment__startswith=comment)
            .values('object_id').annotate(last=Max('revision__date_created')))
    return {int(row['object_id']): local_day(row['last']) for row in rows}


def isd_made(event, bill):
    """
    Whether the ISD for ``bill``, an event's latest, is in Workday: its number
    is recorded on it, or the event is ticked "entered into Workday", as for a
    bill from before numbers were kept. The tick says nothing about a
    correction when an earlier bill's ISD left it: one of the event's bills has
    a number, or another of them is paid.
    """
    if bill is not None and bill.isd_number:
        return True
    return bool(getattr(event, 'entered_into_workday', False)
                and not any(other.isd_number or (other.date_paid and other != bill)
                            for other in (*held(event, 'billings'), *held(event, 'multibillings'))))


def event_item(event, bill, no_bill=None):
    """
    The item for an event billed on its own (or not yet billed at all), with
    its stage. ``since`` for a bill that reached *Create ISD* or *Waiting on
    approval* without a date of its own is filled in by
    :func:`_date_from_history`, which reads the event's history.
    """
    if bill is None:
        no_bill = no_bill if no_bill is not None else no_bill_needed_for(event)
        if no_bill is not None:
            return BillItem(NO_BILL_NEEDED, [event], since=local_day(no_bill.decided_on), no_bill=no_bill)
        return BillItem(READY, [event], since=_reviewed_day(event))
    if bill.date_paid:
        return BillItem(PAID, [event], bill, since=bill.date_paid)
    sent = sent_on(bill)
    # A worktag on the event is only ever put there by the client's form; the
    # fund can be there without one, so it is not read.
    worktag_sent = bool(getattr(event, 'worktag', None))
    if isd_made(event, bill):
        return BillItem(WAITING_ON_APPROVAL, [event], bill, since=bill.isd_entered_on)
    if bill.worktag_charged:
        return BillItem(CREATE_ISD, [event], bill, since=bill.worktag_entered_on)
    if worktag_sent:
        return BillItem(CREATE_ISD, [event], bill)
    if sent is None:
        return BillItem(READY, [event], bill, since=bill.date_billed, not_sent=True)
    return BillItem(WAITING_ON_CLIENT, [event], bill, since=sent)


def multibill_item(bill):
    """ The item for a multi-bill and every event on it, with its stage. """
    events = sorted(bill.events.all(), key=lambda e: (e.datetime_start, e.pk))
    if bill.date_paid:
        return BillItem(PAID, events, bill, since=bill.date_paid)
    if bill.isd_number:
        return BillItem(WAITING_ON_APPROVAL, events, bill, since=bill.isd_entered_on)
    if bill.worktag_charged:
        return BillItem(CREATE_ISD, events, bill, since=bill.worktag_entered_on)
    sent = sent_on(bill)
    if sent is None:
        return BillItem(READY, events, bill, since=bill.date_billed, not_sent=True)
    return BillItem(WAITING_ON_CLIENT, events, bill, since=sent)


def _date_from_history(items):
    """
    When each single bill that reached *Create ISD* or *Waiting on approval*
    without a date of its own got there: the day the client last sent the
    worktag through the bill's form, or, for a bill from before ISD numbers
    were recorded, the day its event was marked entered into Workday; both
    from the event's history. An event with no such history (one imported, or
    changed outside the site) counts from the last step that left a date, back
    to the day it was billed. Never from before that day: the worktag on the
    event can be from an earlier bill.
    """
    undated = [item for item in items if item.since is None and not item.is_multibill
               and item.stage in (CREATE_ISD, WAITING_ON_APPROVAL)]
    if not undated:
        return
    worktag_days = _history_days([item.event for item in undated], WORKTAG_SENT_COMMENT)
    entered_days = _history_days([item.event for item in undated if item.stage == WAITING_ON_APPROVAL],
                                 WORKDAY_ENTERED_COMMENT)
    for item in undated:
        pk = item.event.pk
        fallback = (worktag_days.get(pk) or item.bill.worktag_entered_on or item.last_sent
                    or item.bill.date_billed)
        since = entered_days.get(pk, fallback) if item.stage == WAITING_ON_APPROVAL else fallback
        item.since = max(since, item.bill.date_billed)


def _billing_events(user=None):
    """
    Every event that has a stage: of a kind that can be billed, reviewed for
    billing and not yet closed. Events a ``user`` may not see are left out
    (:func:`events.visibility.visible_to`), as every event list does.
    """
    events = BaseEvent.objects.filter(state=State.REVIEWED, kind__billable=True)
    # A group is billed together, so none of its events is ready until the whole group has been reviewed.
    events = events.exclude(group__isnull=False, group__reviewed_on__isnull=True, billings__isnull=True,
                            multibillings__isnull=True)
    if user is not None:
        events = visible_to(user, events)
    return events


def billing_items(user=None):
    """
    Everything with a stage, as :class:`BillItem`\\ s: one per event billed
    (or to be billed, or not to be billed) on its own, and one per multi-bill
    that still has an open event on it.

    Nearly all of them are paid and only wait to be closed, years of them, so
    each comes with what its stage is read off and no more, and a paid event
    is a plain ``BaseEvent``, without what only an ``Event2019`` has. A page
    that shows some of them calls :func:`load_shown` with those first.
    """
    events = list(_billing_events(user).non_polymorphic())
    latest = latest_bills([event.pk for event in events])
    whole = BaseEvent.objects.in_bulk(
        [event.pk for event in events if event.pk not in latest or not latest[event.pk].date_paid])
    events = [whole.get(event.pk, event) for event in events]
    bills = {model: model.objects.in_bulk({bill.pk for bill in latest.values() if bill.model is model})
             for model in (Billing, MultiBilling)}
    prefetch_related_objects([event for event in events if event.pk not in latest],
                             'status_changes', 'no_bill_needed__decided_by')
    # What says whether that tick is about the latest bill (isd_made).
    prefetch_related_objects([event for event in events if getattr(event, 'entered_into_workday', False)],
                             'billings', 'multibillings')
    unpaid = {model: [bill for bill in found.values() if not bill.date_paid] for model, found in bills.items()}
    prefetch_related_objects(unpaid[Billing], 'billingemail_set')
    prefetch_related_objects(unpaid[MultiBilling], 'multibillingemail_set', 'events')
    prefetch_related_objects([bill for bill in bills[MultiBilling].values() if bill.date_paid],
                             Prefetch('events', BaseEvent.objects.non_polymorphic()))

    items, multibills = [], OrderedDict()
    for event in events:
        found = latest.get(event.pk)
        bill = bills[found.model][found.pk] if found else None
        if isinstance(bill, MultiBilling):
            if bill.pk not in multibills:
                multibills[bill.pk] = multibill_item(bill)
            continue
        items.append(event_item(event, bill))
    items.extend(multibills.values())
    _date_from_history(items)
    return items


def load_shown(items):
    """
    Load at once what a table of these items reads from each: its client, whom
    to ask, and, while nothing is paid, what it costs now.
    """
    multibills = [item.bill for item in items if item.is_multibill]
    unpaid = [event for item in items if item.bill is None or not item.bill.date_paid for event in item.events]
    prefetch_related_objects(multibills, 'org__user_in_charge', 'charges')
    prefetch_related_objects([item.event for item in items if not item.is_multibill] + unpaid, 'billing_org', 'org')
    prefetch_related_objects(unpaid, 'contact')
    prefetch_related_objects([item.event for item in items if item.not_sent and not item.is_multibill],
                             'multibillings__org', 'multibillings__events')
    pricing.load(unpaid)


def item_for_event(event):
    """
    The item an event is part of, with its stage, or ``None`` when it has no
    stage: not yet reviewed for billing, closed, or of a kind that is never
    billed.
    """
    if event.closed or not event.reviewed or not event.kind.billable:
        return None
    bill = latest_bill(event)
    item = multibill_item(bill) if isinstance(bill, MultiBilling) else event_item(event, bill)
    _date_from_history([item])
    return item


def stage_of(event, bill=None):
    """
    The stage an event's bill is at, or ``None`` when it has none. ``bill``
    saves looking it up again when the caller already has it.
    """
    if event.closed or not event.reviewed or not event.kind.billable:
        return None
    bill = bill if bill is not None else latest_bill(event)
    if isinstance(bill, MultiBilling):
        return multibill_item(bill).stage
    return event_item(event, bill).stage


def canceled_with_costs(user, is_projection=None):
    """
    Canceled events with costs linked to them and nothing said about billing them: no bill and no *No bill needed*.
    LNL's own events are left out, since nobody is billed for one. ``{'event', 'cost'}`` for each, the cost what was
    spent or is encumbered; newest first, whatever the year. They have no stage and are in no tab's count: *Bill
    cancellation costs* on the event moves one to *Ready to bill*.
    """
    costs = dict(ParsedTransaction.objects
                 .filter(EVENT_SPENDING, linked_event__state=State.CANCELLED, linked_event__kind__billable=True,
                         linked_event__lnl_own=False)
                 .order_by().values_list('linked_event').annotate(Sum('amount')))
    events = visible_to(user, BaseEvent.objects.filter(
        pk__in=[pk for pk, cost in costs.items() if cost < 0], billings__isnull=True, multibillings__isnull=True,
        no_bill_needed__isnull=True))
    if is_projection is not None:
        events = events.filter(HAS_PROJECTION) if is_projection else events.exclude(HAS_PROJECTION)
    return [{'event': event, 'cost': -costs[event.pk]} for event in events.non_polymorphic().select_related('billing_org')
            .prefetch_related('org').order_by('-datetime_start', '-pk')]


def filter_items(items, fiscal_year=None, is_projection=None):
    """
    The items in a fiscal year (by the day their first event started) and on
    one side of the partition, as the finance filter bar asks. A multi-bill
    is Projection's when every event on it is a film.
    """
    if fiscal_year:
        items = [item for item in items if item.fiscal_year == fiscal_year]
    if is_projection is not None:
        films = events_with_projection({event.pk for item in items for event in item.events})
        items = [item for item in items
                 if bool(item.events) and all(e.pk in films for e in item.events) == is_projection]
    return items


def filter_multibills(bills, fiscal_year=None, is_projection=None):
    """ :func:`filter_items` for a queryset of multi-bills, so their list can be paged in the database. """
    if fiscal_year:
        start, end = fiscal_year_bounds(fiscal_year)
        bills = (bills.annotate(first_start=Min('events__datetime_start'))
                 .filter(first_start__gte=midnight(start), first_start__lt=day_end(end)))
    if is_projection is not None:
        others = MultiBilling.objects.filter(events__in=BaseEvent.objects.exclude(HAS_PROJECTION))
        bills = bills.exclude(events=None).exclude(pk__in=others) if is_projection else bills.filter(pk__in=others)
    return bills


def by_stage(items):
    """ ``{stage: [items]}`` for every stage, each list longest-waiting first. """
    grouped = OrderedDict((stage, []) for stage in STAGES)
    for item in items:
        grouped[item.stage].append(item)
    for rows in grouped.values():
        rows.sort(key=lambda item: (item.since or datetime.date.max, item.date))
    return grouped


def ready_sections(items):
    """
    The *Ready to bill* items, split the way they are billed: bills made but
    never sent; events to bill on their own; and events marked to be billed
    in bulk, grouped by client, clients A to Z, as ``[{'client', 'items',
    'total'}]`` where ``total`` is what the group's events cost now.
    """
    not_sent = [item for item in items if item.not_sent]
    alone = [item for item in items if not item.not_sent and not item.event.billed_in_bulk]
    groups = OrderedDict()
    for item in items:
        if not item.not_sent and item.event.billed_in_bulk:
            groups.setdefault(item.client, []).append(item)
    bulk = [{'client': client, 'items': rows, 'total': sum((row.price_now or ZERO for row in rows), ZERO)}
            for client, rows in sorted(groups.items(), key=lambda pair: (
                pair[0] is None, pair[0].retname.lower() if pair[0] else ''))]
    return {'not_sent': not_sent, 'alone': alone, 'bulk': bulk}


# ---------------------------------------------------------------------------
# What goes on a bill
#
# Which events a multi-bill may cover, whom a bill's events are for, and whom
# it can be emailed to.
# ---------------------------------------------------------------------------

def billable_events(bill=None, include_unmarked=False):
    """
    The events a multi-bill may cover, earliest first.

    Of a kind that can be billed, reviewed, still open, with no bill of their own, on no other multi-bill
    (an event on two bills would be billed twice), and not marked *No bill
    needed*, and, for an event in a group, once the whole group has been
    reviewed. Only events marked to be billed in bulk unless
    ``include_unmarked``. The events already on ``bill`` are always offered,
    so editing it can keep them.
    """
    others = MultiBilling.objects.all()
    if bill is not None and bill.pk:
        others = others.exclude(pk=bill.pk)
    events = (BaseEvent.objects.filter(state=State.REVIEWED, kind__billable=True, billings__isnull=True,
                                       no_bill_needed__isnull=True)
              .exclude(multibillings__in=others)
              .exclude(group__isnull=False, group__reviewed_on__isnull=True))
    if not include_unmarked:
        events = events.filter(billed_in_bulk=True)
    if bill is not None and bill.pk:
        events = events | BaseEvent.objects.filter(multibillings=bill)
    return (events.distinct().select_related('billing_org').prefetch_related('org')
            .order_by('datetime_start', 'pk'))


def client_tally(events):
    """
    The clients a set of events would be billed to, most events first, as
    ``[(org, count)]``. Events with no client on file are left out. A tie goes
    to the client of the earlier event.
    """
    clients = [event.org_to_be_billed for event in sorted(events, key=lambda e: (e.datetime_start, e.pk))]
    return Counter(org for org in clients if org is not None).most_common()


def too_much(total):
    """
    Why a multi-bill can't be saved at ``total``, or ``None`` when it can. It would have more digits than are kept:
    MySQL refuses it, and SQLite keeps it and then stops every page that reads the bill.
    """
    if abs(total) < 1000000:    # MultiBilling.amount's max_digits
        return None
    return "That would bring the bill to %s. A bill can't come to $1,000,000 or more." % dollars(total)


def client_recipients(events, payer=None):
    """
    The clients a bill for ``events`` can be emailed to: everyone attached to
    them, whoever pays for them, and the bill's own *Bill to*, who need not be
    attached to any of them.
    """
    pks = {org.pk for event in events for org in event.org.all()}
    pks.update(event.billing_org_id for event in events if event.billing_org_id)
    if payer is not None:
        pks.add(payer.pk)
    return Organization.objects.filter(pk__in=pks)


# ---------------------------------------------------------------------------
# What a bill is charged to in Workday
#
# The worktag a bill's form starts with, and the ISD: which bills record it,
# and the client's worktag form, locked while one does.
# ---------------------------------------------------------------------------

def bill_events(bill):
    """ The events a bill is for, as their own kind (an ``Event2019`` reads its worktag). """
    if isinstance(bill, MultiBilling):
        pks = list(bill.events.values_list('pk', flat=True))
    else:
        pks = [bill.event_id]
    return sorted(BaseEvent.objects.filter(pk__in=pks), key=lambda e: (e.datetime_start, e.pk))


def bill_label(bill):
    """ "the bill for Spring Gala", or a multi-bill's name. """
    if isinstance(bill, MultiBilling):
        return bill.display_name
    return "the bill for %s" % bill.event.event_name


def worktag_prefill(bill, events):
    """
    The worktag and fund to start a bill's form with, and where they came
    from, as ``(worktag, fund, source)``. What the bill already records comes
    first; then what the client sent through the bill's form; then what is on
    file for the client from their last bill, which still has to be confirmed
    with them.
    """
    if bill.worktag_charged:
        return bill.worktag_charged, bill.fund_charged, "recorded on this bill."
    if not isinstance(bill, MultiBilling) and events:
        event = events[0]
        if getattr(event, 'worktag', None):
            return event.worktag, getattr(event, 'workday_fund', None), \
                "sent by the client through the bill's form."
    client = bill.org if isinstance(bill, MultiBilling) else (events[0].org_to_be_billed if events else None)
    if client is not None and client.worktag:
        return client.worktag, client.workday_fund, \
            "on file for %s from their last bill. Confirm it with them." % client.retname
    return '', None, ''


def bills_with_isd(number, besides=None):
    """
    Every bill, of either kind, that records ISD ``number``, except
    ``besides``. More than one is possible: an ISD saved past the check that
    it was already recorded.
    """
    if not number:
        return []
    found = []
    for model in (Billing, MultiBilling):
        bills = model.objects.filter(isd_number=number)
        if isinstance(besides, model) and besides.pk is not None:
            bills = bills.exclude(pk=besides.pk)
        found.extend(bills.select_related('event') if model is Billing else bills)
    return found


def set_entered_into_workday(events, entered):
    """
    Tick, or untick, the events app's "entered into Workday" box on each of
    these events that has one. The client's worktag form stays locked while it
    is ticked.
    """
    for event in events:
        if hasattr(event, 'entered_into_workday') and event.entered_into_workday != entered:
            event.entered_into_workday = entered
            event.save(update_fields=['entered_into_workday'])


def clear_isd(bill, events):
    """
    Take a recorded ISD off a bill (one entered by mistake, or canceled in
    Workday) so it is back at *Create ISD*, and unlock its events' worktag
    form. The worktag stays.
    """
    bill.isd_number = None
    bill.isd_amount = None
    bill.isd_entered_on = None
    bill.isd_entered_by = None
    bill.save(update_fields=['isd_number', 'isd_amount', 'isd_entered_on', 'isd_entered_by'])
    release_events(events)


def release_events(events):
    """
    Unlock the worktag form of each of these events no bill holds an ISD for
    any more. One still billed on a bill that has an ISD stays locked.
    """
    set_entered_into_workday(
        [event for event in events
         if not event.billings.filter(isd_number__isnull=False).exists()
         and not event.multibillings.filter(isd_number__isnull=False).exists()], False)


# ---------------------------------------------------------------------------
# Payments
#
# The money for a bill arrives in Workday, and is linked to the bill's
# event (or, for a multi-bill, split across its events) from the ingestion
# queue. What has been linked is what the bill has received. Marking the bill
# paid stays the Treasurer's: the queue offers to when the payment it settles
# covers the bill, dated the day the last of the money arrived, and the *Mark
# paid* form does it for anything else (cash, a check, a bill from before
# the books start) and asks how it was paid.
# ---------------------------------------------------------------------------

def bill_closed(bill):
    """ Whether an event the bill covers is closed, which locks the bill. """
    if isinstance(bill, MultiBilling):
        return any(event.closed for event in bill.events.all())
    return bill.event.closed


def payment_offer(bill, amount, arrived):
    """
    What filing a payment of ``amount`` against ``bill``, which reached Workday
    on ``arrived``, would do, for the box that offers to mark the bill paid.

    A dict of ``bill``, ``paid_on`` (the day the last of its money arrived,
    this payment's included), ``received`` (with this payment) and ``owed``,
    when the payments received against the bill would then cover it. ``None``
    when they would not, or the bill is already paid, or an event on it is
    closed.
    """
    if bill is None or bill.date_paid or bill_closed(bill):
        return None
    received, last = bill_payments(bill)
    owed = money(bill.amount)
    received += money(amount)
    if owed <= ZERO or received < owed:
        return None
    paid_on = max(day for day in (last, arrived) if day is not None)
    return {'bill': bill, 'paid_on': paid_on, 'received': received, 'owed': owed}


def mark_paid_from_payments(bill):
    """
    Mark ``bill`` paid on the day the last of its money arrived, when the
    payments received against it cover it. Returns that day, or ``None`` when the
    bill was left as it was: already paid, or not yet covered.
    """
    received, last = bill_payments(bill)
    owed = money(bill.amount)
    if bill.date_paid or last is None or owed <= ZERO or received < owed:
        return None
    bill.date_paid = last
    bill.paid_note = ''
    bill.save(update_fields=['date_paid', 'paid_note'])
    return last


def mark_paid_on_settling(bill, linked, not_linked):
    """
    Mark ``bill`` (an event's or a multi-bill) paid because its *Mark paid*
    box was ticked while a payment was settled, and say what happened, as a
    sentence or ``''``.

    ``linked`` is whether the payment was settled against the bill, and
    ``not_linked`` ends the sentence that says it was not. A bill that is
    gone, already paid or locked by a closed event is left alone and nothing
    is said. Otherwise it is marked paid when what has been received covers
    it (:func:`mark_paid_from_payments`). The queue and the split page both
    come here.
    """
    if bill is None or bill.date_paid or bill_closed(bill):
        return ''
    if isinstance(bill, MultiBilling):
        name = first = bill.display_name
    else:
        name, first = 'the bill for %s' % bill.event.event_name, 'The bill for %s' % bill.event.event_name
    if not linked:
        return "%s was not marked paid, because %s." % (first, not_linked)
    paid_on = mark_paid_from_payments(bill)
    if paid_on is None:
        received, _ = bill_payments(bill)
        return ("%s was not marked paid: %s of its %s has been received."
                % (first, dollars(received), dollars(bill.amount)))
    return "Marked %s paid on %s." % (name, date_format(paid_on, 'M j, Y'))


# ---------------------------------------------------------------------------
# Payments taken back
#
# A bill marked paid with no word on how it was paid was paid through Workday:
# the payments received against it covered it. When one of those payments is
# taken back (settling undone, the entry removed, or linked to something
# else) the bill may not be covered any more, and then nothing shows it was
# paid. These find the bills a change could leave like that, before it is
# made, and take the paid date off the ones it did, after.
# ---------------------------------------------------------------------------

def bill_covered(bill):
    """ Whether the payments received against ``bill`` add up to it. """
    received, _ = bill_payments(bill)
    owed = money(bill.amount)
    return owed > ZERO and received >= owed


def bills_paid_from(entries):
    """
    The bills marked paid on the strength of the payments among ``entries``.

    Each bill for an event or a multi-bill one of them is linked to (a
    multi-bill's payment counts toward each of its events' bills too) that
    is marked paid with no word on how, and that the payments received against
    it cover. Read before the payments change, and handed to
    :func:`unpay_uncovered` after.
    """
    events, multibills = set(), set()
    for entry in entries:
        if entry.refund_of_id or entry.parent_transaction_id is None or money(entry.amount) <= ZERO:
            continue
        if entry.linked_event_id:
            events.add(entry.linked_event_id)
        if entry.linked_multibill_id:
            multibills.add(entry.linked_multibill_id)
    if not events and not multibills:
        return []
    events |= {pk for pk in MultiBilling.objects.filter(pk__in=multibills).values_list('events', flat=True)
               if pk is not None}
    bills = list(Billing.objects.filter(event_id__in=events, date_paid__isnull=False, paid_note='')
                 .select_related('event'))
    bills += list(MultiBilling.objects.filter(Q(pk__in=multibills) | Q(events__in=events),
                                              date_paid__isnull=False, paid_note='')
                  .distinct().prefetch_related('events'))
    return [bill for bill in bills if bill_covered(bill)]


def unpay_uncovered(bills, user):
    """
    Take the paid date off each of ``bills`` (from :func:`bills_paid_from`) that
    the payments received against it no longer cover, and say what happened, as a
    list of sentences.

    A bill with a closed event is locked, and ``user`` may not be able to bill:
    then the bill is left paid, and the sentence says it is no longer covered.
    """
    notes = []
    for bill in bills:
        bill.refresh_from_db(fields=['date_paid', 'paid_note', 'amount'])
        if not bill.date_paid or bill.paid_note or bill_covered(bill):
            continue
        if isinstance(bill, MultiBilling):
            name = bill.display_name
        else:
            name = "The bill for %s" % bill.event.event_name
        received, _ = bill_payments(bill)
        figures = "%s of its %s has been received" % (dollars(received), dollars(bill.amount))
        if bill_closed(bill):
            notes.append("%s is still marked paid, though only %s now. An event on it is closed, so it "
                         "can't be changed." % (name, figures))
        elif not user.has_perm('events.bill_event'):
            notes.append("%s is still marked paid, though only %s now. Someone who can bill should mark "
                         "it unpaid." % (name, figures))
        else:
            bill.date_paid = None
            bill.save(update_fields=['date_paid'])
            notes.append("%s is unpaid again: it was marked paid from the payments received, and only %s now."
                         % (name, figures))
    return notes


def attach_payments(items, today=None, paid=False):
    """
    Give each unpaid bill among ``items`` (and with ``paid``, each paid one
    too) what has been received against it, what is still owed, how many
    days it has been owed and when the last payment arrived, in one query for
    them all.

    Received and owed are worked out as the Owed to LNL report works them
    out, and the days by the same :func:`~finance.calculators.days_owed`, so
    the Billing page and the report agree. Like the report, a bill for events
    from before the books start gets none of them: their payments were never
    imported.
    """
    billed = [item for item in items if item.bill is not None and (paid or not item.bill.date_paid)]
    if not billed:
        return
    start = books_start_date()
    today = today or timezone.localdate()
    filed = received_by_event({event.pk for item in billed for event in item.events})
    for item in billed:
        if start is not None and any(local_day(event.datetime_start) < start for event in item.events):
            continue
        payments = [filed[event.pk] for event in item.events if event.pk in filed]
        days = [last for _, last in payments if last is not None]
        item.received = sum((received for received, _ in payments), ZERO)
        item.owed = max(item.amount - item.received, ZERO)
        item.days_owed = days_owed(item.bill, item.owed, today)
        item.last_payment = max(days) if days else None


def attach_unconfirmed(items):
    """
    Say of each item whether its bill's worktag was recorded without the
    client confirming it (the ``worktag-unconfirmed`` check, saved past), in
    one query for them all. Not once the client has sent the same one.
    """
    kinds = {model: ContentType.objects.get_for_model(model).pk for model in (Billing, MultiBilling)}
    charged = [item for item in items if item.bill is not None and item.bill.worktag_charged]
    if not charged:
        return
    skipped = set(RuleOverride.objects.filter(
        rule='worktag-unconfirmed', cleared_on__isnull=True, content_type__in=kinds.values(),
        object_id__in={item.bill.pk for item in charged}).values_list('content_type_id', 'object_id', 'fingerprint'))
    for item in charged:
        worktag = item.bill.worktag_charged
        item.worktag_unconfirmed = (kinds[type(item.bill)], item.bill.pk, worktag) in skipped \
            and item.client_worktag[0].upper() != worktag


# ---------------------------------------------------------------------------
# Closing
#
# Closing an event is the last step: it locks the event and takes it off every
# working list. Besides the event page's Close button, the Billing page closes
# events from its Paid and No bill needed tabs, one at a time or ticked
# together, and does exactly what that button does. An event money is still
# owed on (a bill marked paid that the payments received through Workday do not
# cover) is a check, closed-money-owed: closing it hides the debt everywhere
# but the Owed to LNL report, so it takes a reason. One that isn't over, such
# as a showing reviewed early with its group, is not closed from here, because
# nobody can check in to a closed event.
# ---------------------------------------------------------------------------

#: The stages the Billing page closes events from.
CLOSABLE = (PAID, NO_BILL_NEEDED)


def closable_items(user=None):
    """
    The items at a stage the Billing page closes events from, each ready for
    :func:`close_refusal`.
    """
    items = [item for item in billing_items(user) if item.stage in CLOSABLE]
    attach_closing(items)
    return items


def attach_closing(items):
    """
    Give each item what :func:`close_refusal` reads: what has been filed
    against its bill (:func:`attach_payments`), and whether any of its events
    isn't over yet, in one more query for them all.
    """
    attach_payments(items, paid=True)
    events = {event.pk for item in items for event in item.events}
    coming = set(not_over(BaseEvent.objects.filter(pk__in=events)).values_list('pk', flat=True)) if events else set()
    for item in items:
        item.not_over = any(event.pk in coming for event in item.events)


def close_refusal(item):
    """
    Why ``item`` isn't simply ready to close, as a phrase, or ``None`` when it
    is: an event that isn't over, which the Billing page never closes, then its
    money (:func:`money_refusal`), which the page can be told to close past.
    The item needs :func:`attach_closing`.
    """
    return "it isn't over yet" if item.not_over else money_refusal(item)


def money_refusal(item):
    """
    What is wrong with the money on ``item``, as a phrase, or ``None`` when
    it is all settled. The item needs :func:`attach_payments`, with ``paid``.

    Money is still owed when the payments received against a paid bill come to
    less than it, counted as the Owed to LNL report counts it. A bill for
    events from before the books start has no payments on file to count, so
    its being marked paid is taken as it stands, as the report takes it.
    """
    if item.stage not in CLOSABLE:
        return "it is not paid"
    if item.owed and not item.received:
        return "none of the %s billed has been received" % dollars(item.amount)
    if item.owed:
        return "%s of the %s billed has not been received" % (dollars(item.owed), dollars(item.amount))
    return None


def money_owed_check(item):
    """ What the ``closed-money-owed`` check says about an item :func:`money_refusal` stops. """
    return ("%s still has %s owed: %s. Once it's closed, only the Owed to LNL report shows that."
            % (item.name, dollars(item.owed), money_refusal(item)))


def money_left(event):
    """
    What is still to do about a reviewed event's money, as a sentence, or
    ``None`` when its bill is settled or it needs none. The event page's own
    Close says it and asks why.
    """
    item = item_for_event(event)
    if item is None:
        return None
    attach_payments([item], paid=True)
    if item.bill is None and item.stage == READY:
        return "It hasn't been billed, and nobody has marked it No bill needed."
    refusal = money_refusal(item)
    return "Its bill isn't settled: %s." % refusal if refusal else None


def close_item(item, user):
    """
    Close every event on ``item`` that is still open, the way every status
    changes (:func:`events.workflow.move`). The caller names the
    change "Closed" in the events' history. Returns the events closed. One on
    a multi-bill that isn't reviewed is left as it is.
    """
    closed = closing_events(item)
    for event in closed:
        move(event, State.CLOSED, user)
    return closed


def closing_events(item):
    """
    The events on ``item`` that :func:`close_item` would close: still open,
    and able to move to Closed. What ``close_finished_events --dry-run``
    counts, so it says what the real run will do.
    """
    # Fetched again through the polymorphic manager, as the event page fetches
    # the event it closes, so each is saved, and kept in its history, as the
    # kind of event it really is.
    events = (BaseEvent.objects.filter(pk__in=[event.pk for event in item.events]).exclude(state__in=LOCKED)
              .order_by('datetime_start', 'pk'))
    return [event for event in events if State.CLOSED in moves(event)]


def sync_lnl_own(event, user):
    """
    Keep *No bill needed* in step with an event's *LNL's own event* tick:
    ticking records it and unticking takes it back, but never one the
    Treasurer made. A kind that is never billed needs no record. The event
    form refuses the tick on an event that already has a bill.
    """
    record = no_bill_needed_for(event)
    if event.lnl_own and event.kind.billable:
        if record is None and latest_bill(event) is None:
            NoBillNeeded.objects.create(event=event, reason=NoBillNeeded.LNL_EVENT, decided_by=user, automatic=True)
    elif record is not None and record.automatic and record.reason == NoBillNeeded.LNL_EVENT:
        record.delete()


def record_free_event(event, user, note=''):
    """
    Record *No bill needed* for an event that has just been reviewed and comes
    to $0, with the reason it does. Returns the record, or ``None`` when the
    event is billed, costs something, is never billed, or already has one.

    The review is the check on the price, so nobody is asked again.
    """
    if not event.kind.billable or no_bill_needed_for(event) is not None or latest_bill(event) is not None:
        return None
    if money(event.cost_total) != ZERO:
        return None
    sga = getattr(event, 'is_sga_funded', False) and money(event.lnl_services_subtotal) != ZERO
    return NoBillNeeded.objects.create(
        event=event, reason=NoBillNeeded.SGA_FUNDED if sga else NoBillNeeded.NOT_APPLICABLE,
        note=note, decided_by=user, automatic=True)


# ---------------------------------------------------------------------------
# The weekly digest
#
# What the billing_digest command emails the Treasurer each week: events ready
# to bill, bills the client has not answered, ISDs not yet approved, and events
# ready to close.
# How long is too long is set in Finance configuration. The digest only says
# who is due a reminder. Emailing a client again stays a button the Treasurer
# presses, because the Treasurer confirms every worktag personally.
# ---------------------------------------------------------------------------

#: How many of the events ready to close the digest lists. Years of them can be waiting, so the rest are counted.
DIGEST_TO_CLOSE = 10


def digest():
    """
    What the weekly billing digest lists, as a dict:

    * ``ready_to_bill``: everything at *Ready to bill*, however long it has
      been there: reviewed events with no bill, and bills made but not sent;
    * ``waiting_on_client``: bills the client has not answered at least
      ``client_days`` days after they were last sent (14 to start);
    * ``waiting_on_approval``: ISDs still waiting at least ``approval_days``
      days after the day each was created in Workday (21 to start);
    * ``to_close``: the newest :data:`DIGEST_TO_CLOSE` events that are paid,
      or need no bill, and are still open, newest event first, with how many
      older ones there are in ``to_close_older``. Each item's
      ``close_refusal`` says why the Billing page will not close it, if it
      will not.

    The other lists are longest-waiting first, and every item past *Ready to bill* has what has been
    filed against its bill (:func:`attach_payments`). Every fiscal year
    counts: a bill does not stop needing work when the year turns. Test
    events are left out.
    """
    config = finance_settings()
    items = billing_items()
    prefetch_related_objects([event for item in items for event in item.events], 'kind')
    items = [item for item in items if any(event.kind.counts_in_stats for event in item.events)]
    stages = by_stage(items)
    client = [item for item in stages[WAITING_ON_CLIENT]
              if item.days is not None and item.days >= config.digest_client_days]
    approval = [item for item in stages[WAITING_ON_APPROVAL]
                if item.days is not None and item.days >= config.digest_approval_days]
    every_open = sorted(stages[PAID] + stages[NO_BILL_NEEDED], key=lambda item: item.date, reverse=True)
    to_close = every_open[:DIGEST_TO_CLOSE]
    load_shown(stages[READY] + client + approval + to_close)
    attach_payments(client + approval, paid=True)
    attach_closing(to_close)
    return {'ready_to_bill': stages[READY],
            'waiting_on_client': client, 'waiting_on_approval': approval, 'to_close': to_close,
            'to_close_older': len(every_open) - len(to_close),
            'client_days': config.digest_client_days, 'approval_days': config.digest_approval_days}
