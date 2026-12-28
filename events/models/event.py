"""
The event itself: ``BaseEvent`` and its two subclasses, programs and groups, the status log, and
the filters that say which events are films.
"""
import datetime
import decimal
import hashlib

from django.conf import settings
from django.db import models
from django.db.models import Count, Q, prefetch_related_objects
from django.urls.base import reverse
from django.utils import timezone
from polymorphic.models import PolymorphicModel
import reversion

from data.images import PrivatePictureField
from data.storage import delete_files_with_rows, random_file_name
from events.models.basics import fund_name, get_host, loaded, OptimizedEventManager, rows_of
from events.models.kinds import EventKind, EventSubtype
from events.states import AGREED, LOCKED, OFF, PATH, SETTLED, UNDECIDED, State
from events.visibility import Visibility


@reversion.register()
class Program(models.Model):
    """A set of groups and events that belong together, such as New Student Orientation or a term's films. It only holds
    them: it is never staffed, billed, reviewed or checked in to, and has no status of its own (``events/groups.py``)."""
    name = models.CharField(max_length=128)
    lnl_contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    verbose_name="LNL contact", related_name='programs')
    default_payer = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='+', help_text='Filled in on new events under it.')
    notes = models.TextField(blank=True)
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_on', 'name']
        verbose_name = 'event program'  # beside "event group" in the admin

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('events:program', args=[self.pk])


def picture_name(instance, filename):
    """Where an event's or a group's picture is stored, for crew chief calls and the GBM slides:
    ``eventuploads/pictures/<random name>``, among the private folders ``manage.py private_files`` moves."""
    return '/'.join(['eventuploads', 'pictures', random_file_name(filename)])


@reversion.register()
class EventGroup(models.Model):
    """Events that share a payer, and usually a place, rig and crew: the shows of one weekend, with their setup and
    strike. They are reviewed together and billed on one multi-bill. Shared costs go on one of its events, because a
    group has no charges of its own. ``events/groups.py`` has the rules."""
    name = models.CharField(max_length=128)
    program = models.ForeignKey(Program, on_delete=models.PROTECT, null=True, blank=True, related_name='groups')
    payer = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                              help_text="Pays for every event in the group. A show with another payer goes elsewhere.")
    lnl_own = models.BooleanField("LNL's own events", default=False, help_text="Nobody is billed for any of them.")
    location = models.ForeignKey('Location', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                 help_text="Where its events are, unless one says otherwise.")
    notes = models.TextField(blank=True)
    reviewed_on = models.DateTimeField(null=True, blank=True, editable=False)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    editable=False, related_name='+')
    created_on = models.DateTimeField(auto_now_add=True)
    picture = PrivatePictureField(upload_to=picture_name, blank=True,
                               help_text="Shown on its crew chief call card and its GBM slide.")
    one_survey = models.BooleanField(
        "One survey for the whole group", default=True,
        help_text="Each requester gets one survey about all its events, once the last is over, instead of one for each.")
    survey_sent = models.BooleanField(default=False, editable=False,
                                      help_text="The group's one survey has been sent (events.surveys).")

    class Meta:
        ordering = ['-created_on', 'name']

    def __str__(self):
        return self.name

    @property
    def full_name(self):
        """"Program: Group", or only the group's name when it has no program, for where a group is named away from its
        program. Load ``program`` with a list of them."""
        return f"{self.program}: {self.name}" if self.program_id else self.name

    def get_absolute_url(self):
        return reverse('events:group', args=[self.pk])

    file_name = 'Picture'  # what a form calls the kept picture, whose stored name is random

    def private_file_url(self):
        return reverse('events:group-picture', args=[self.pk])

    @property
    def is_billed(self):
        """Whether a multi-bill covers any of its events."""
        return self.events.filter(multibillings__isnull=False).exists()

    def forget_review(self):
        """It has to be reviewed again, because an event's review was undone or an event joined. Returns whether it had
        been."""
        had = self.reviewed_on is not None
        if had:
            self.reviewed_on = self.reviewed_by = None
            self.save()
        return had


@reversion.register(follow=['extrainstance_set', 'arbitraryfees'])
class BaseEvent(PolymorphicModel):
    """What every event has, whichever model it is: name, client, contact, place, times, flags and status.

    ``Event2019`` and the 2012 ``Event`` both inherit it. It holds the parts of the 2012 model that the 2019 model
    kept; what the 2019 model dropped stays on ``Event``. Everything that points at an event (crew chiefs, hours,
    reports, attachments, bills) points at ``BaseEvent``, so it works for both.

    ``state`` is where the event stands (``events/states.py``), and only ``events.workflow.move`` changes it.
    ``approved``, ``reviewed``, ``closed`` and ``cancelled`` answer from it, and ``status`` is the word pages show, which
    also says where the bill is. Who changed it and when is in the status log (``StatusChange``). Subclasses must
    implement ``eventservices``, ``categories`` and ``eventcount``.

    ``kind`` and ``visibility`` say what it is and who can see it (``events/visibility.py``).
    """
    kind = models.ForeignKey(EventKind, on_delete=models.PROTECT, related_name='events')
    subtype = models.ForeignKey(EventSubtype, on_delete=models.PROTECT, null=True, blank=True, related_name='events')
    visibility = models.CharField(max_length=10, choices=Visibility.choices, default=Visibility.OFFICERS, db_index=True,
                                  help_text="Who can see the event, besides the people working on it and its client.")
    visibility_by_hand = models.BooleanField(
        default=False, editable=False,
        help_text="An officer chose the visibility, so confirming the event doesn't change it.")

    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='submitter')
    submitted_ip = models.GenericIPAddressField(max_length=16)
    submitted_on = models.DateTimeField(auto_now_add=True, db_index=True)

    event_name = models.CharField(max_length=128, db_index=True)
    group = models.ForeignKey(EventGroup, on_delete=models.PROTECT, null=True, blank=True, related_name='events')
    program = models.ForeignKey(Program, on_delete=models.PROTECT, null=True, blank=True, related_name='events',
                                help_text="For an event in a group, the group's.")
    copied_from = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
                                    related_name='copies')
    rescheduled = models.BooleanField(default=False, editable=False,
                                      help_text="It replaces the event it was copied from, which was called off.")
    description = models.TextField(null=True, blank=True)
    location = models.ForeignKey('Location', on_delete=models.PROTECT)
    # Pages call these three the requester (a person), the clients and the payer.
    contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, verbose_name="Requester", related_name="contact")
    lnl_contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, verbose_name="LNL contact", related_name="lnl_contact")
    org = models.ManyToManyField('Organization', blank=True, verbose_name="Client", related_name='events')
    billing_org = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True, verbose_name="Payer", related_name="billedevents")
    category_override = models.ForeignKey(
        'ClientCategory', on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name='+',
        verbose_name='counts as', help_text="The category this one event counts under, over its client's.")
    category_reason = models.CharField(max_length=200, blank=True, editable=False, verbose_name='why it counts as that')
    lnl_own = models.BooleanField(
        "LNL's own event", default=False,
        help_text="LNL is putting this on itself, so nobody is billed, whatever client it is on.")

    datetime_setup_complete = models.DateTimeField(
        "setup complete by", null=True, blank=True, help_text="Only when the client gave a real deadline.")
    datetime_start = models.DateTimeField(db_index=True)
    datetime_end = models.DateTimeField()
    time_unknown = models.BooleanField(
        "time not known yet", default=False,
        help_text="The date is known but the times aren't. The start and end are then the whole day.")
    # Posting for stagehands is never needed: anyone can sign up on any event (docs/plans/crew-posting.md, P7)
    wants_stagehands = models.BooleanField(
        "post for stagehands", default=False,
        help_text="Lists the event under Stagehands wanted on Crew wanted.")
    stagehands_wanted = models.PositiveSmallIntegerField(
        "how many", null=True, blank=True,
        help_text="It comes off Crew wanted once this many have signed up. Leave it empty for any number.")

    internal_notes = models.TextField(null=True, blank=True, help_text="Notes that the client and general body should never see.")
    billed_in_bulk = models.BooleanField(default=False, db_index=True,
            help_text='Billed later with other events, on one invoice.')

    state = models.CharField("status", max_length=10, choices=State.choices, default=State.REQUESTED, db_index=True,
                             editable=False)
    costs_billed = models.BooleanField(
        default=False, editable=False,
        help_text="Canceled, but some costs are still owed, so it was reviewed and billed. It still counts as "
                  "canceled everywhere but in billing.")

    cancelled_reason = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.event_name

    def get_absolute_url(self):
        return reverse('events:detail', args=[self.pk])

    @property
    def default_visibility(self):
        """Who can see the event once it is confirmed, unless an officer chooses: its sub-type's setting, or its
        kind's."""
        return (self.subtype.default_visibility if self.subtype else '') or self.kind.default_visibility

    def set_visibility(self, visibility):
        """An officer choosing who can see the event. It stays that way when the event is confirmed."""
        self.visibility = visibility
        self.visibility_by_hand = True

    def publish(self):
        """Move to the default visibility, as confirming does, unless an officer chose one."""
        if not self.visibility_by_hand:
            self.visibility = self.default_visibility

    def follow_kind(self, was=None):
        """Who can see it after its kind or sub-type changed, unless an officer chose. One LNL isn't doing shows to whoever
        its kind says whatever its status, so that it reaches the calendar. Any other waits until it is confirmed, and so
        does one that turns out to be LNL's after all (``was`` is the kind it had)."""
        if self.approved or self.kind.purpose == EventKind.Purpose.NOT_OURS:
            self.publish()
        elif was is not None and was.purpose == EventKind.Purpose.NOT_OURS and not self.visibility_by_hand:
            self.visibility = Visibility.OFFICERS

    def _settle_times(self):
        """While the times aren't known, the stored ones are the whole day, so the date and the times can't disagree and
        every filter by date still finds the event."""
        if self.time_unknown:
            start, end = timezone.localtime(self.datetime_start), timezone.localtime(self.datetime_end)
            self.datetime_start = start.replace(hour=0, minute=0, second=0, microsecond=0)
            self.datetime_end = end.replace(hour=23, minute=59, second=0, microsecond=0)

    def _settle_group(self):
        """An event in a group always has the group's program and payer. One that is closed or called off keeps the payer it
        had then."""
        if self.group_id:
            self.program_id = self.group.program_id
            if self.state not in SETTLED and (self.group.payer_id or self.group.lnl_own):
                self.billing_org_id = self.group.payer_id

    def save(self, *args, **kwargs):
        self._settle_times()
        self._settle_group()
        if self.kind_id is None:
            self.kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = {*kwargs['update_fields'], 'program', 'billing_org'}
        super().save(*args, **kwargs)

    # The status in the words pages ask for. They can't be set: ``events.workflow.move`` changes the status.
    @property
    def approved(self):
        """LNL has agreed to do it, or did."""
        return self.state in AGREED

    @property
    def reviewed(self):
        """Reviewed for billing, whether or not it has closed since."""
        return self.state in (State.REVIEWED, State.CLOSED)

    @property
    def closed(self):
        """Takes no more changes, except hours and reports."""
        return self.state in LOCKED

    @property
    def cancelled(self):
        """Called off, including one whose costs were billed anyway."""
        return self.state in OFF or self.costs_billed

    def change_to(self, *states):
        """The status log's latest entry that brought the event forward to one of these statuses, for who did it and when,
        or None. Going back to one, such as reopening a closed event, isn't it. Prefetch ``status_changes`` to ask many
        events."""
        def forward(change):
            if change.to_state in OFF:
                # Undoing the review of a canceled event's costs puts it back, and isn't calling it off
                return change.from_state != State.REVIEWED
            return not (change.from_state in PATH and change.to_state in PATH
                        and PATH.index(change.from_state) >= PATH.index(change.to_state))
        return next((change for change in self.status_changes.all()
                     if change.to_state in states and change.from_state != change.to_state and forward(change)), None)

    @property
    def confirmed_change(self):
        return self.change_to(State.CONFIRMED)

    @property
    def reviewed_change(self):
        return self.change_to(State.REVIEWED)

    @property
    def closed_change(self):
        return self.change_to(State.CLOSED)

    @property
    def called_off_change(self):
        return self.change_to(*OFF)

    @property
    def not_ours(self):
        """LNL turned out not to be doing it, and it is only kept for the calendar (``workflow.not_ours``)."""
        return self.kind.purpose == EventKind.Purpose.NOT_OURS and self.state in UNDECIDED

    @property
    def is_test(self):
        """True for a test or a joke."""
        return self.kind.purpose == EventKind.Purpose.TEST

    # The cal_* methods are what events/cal.py reads to write a calendar entry. EventOccurrence (one part of a
    # multi-part event) has the same set, so the feed treats both alike. ``cal_kind`` is which of cal.KINDS it is.
    cal_kind = 'event'

    def cal_name(self):
        """Title on calendars. One that is off says so, since it stays on members' calendars."""
        return 'Canceled: %s' % self.event_name if self.cancelled else self.event_name

    def cal_desc(self):
        """Calendar description: the clients, the crew chiefs and their departments, and the first 50 characters of
        the description."""
        desc = ""
        orgs = self.org.all()
        if orgs:
            desc += "Requested by %s.\n" % ", ".join(org.name for org in orgs)
        chiefs = self.chiefs
        if chiefs:
            if loaded(self.positions) is None:
                # One event's invite or file: the chiefs' departments at once, not twice for each chief
                models.prefetch_related_objects(chiefs, 'areas__category')
            desc += "Crew Chiefs: %s.\n" % ", ".join(
                chief.person.get_full_name() + (" [%s]" % chief.departments if chief.areas.all() else "")
                for chief in chiefs)
        if self.description:
            desc += self.description[0:50] + "..." if (len(self.description) > 50) else self.description
            desc += "\n"
        return desc

    def cal_location(self):
        """Place name on calendars."""
        return self.location.name

    def cal_start(self):
        """Start time on calendars, or only the date while the times aren't known, which makes an all-day entry."""
        return timezone.localdate(self.datetime_start) if self.time_unknown else self.datetime_start

    def cal_end(self):
        """End time on calendars. An all-day entry ends on the day after its last one."""
        if self.time_unknown:
            return timezone.localdate(self.datetime_end) + datetime.timedelta(days=1)
        return self.datetime_end

    def cal_link(self):
        """Link back to the event's page."""
        return get_host() + self.get_absolute_url()

    def cal_guid(self):
        """Calendar ID, so a calendar app updates the entry instead of adding a second one."""
        return "event" + str(self.id) + "@lnldb"

    @property
    def chiefs(self):
        """The event's crew chiefs: the chief rows that have a person. Prefetch ``positions__person`` and
        ``positions__areas__category`` to show them for many events."""
        return [position for position in rows_of(self.positions, 'person') if position.person_id and position.is_chief]

    @property
    def crew_needing_reports(self):
        """The crew chiefs who still owe this event a report."""
        from events.reports import missing_on
        return missing_on(self)

    @property
    def submitted_reports(self):
        """The reports that have been handed in, and its group's. Drafts are only for their authors."""
        from events.models.crew import CCReport  # that module imports this one
        return CCReport.objects.filter(
            models.Q(event=self) | models.Q(group=self.group_id, group__isnull=False), draft=False) \
            .select_related('crew_chief', 'group')

    @property
    def num_crew_needing_reports(self):
        """How many crew chief reports are still missing."""
        return len(self.crew_needing_reports)

    @property
    def status(self):
        """The one word pages and calendars show for where the event stands: its status, and once it is reviewed, where
        its bill is (To be billed, Awaiting payment, Paid or No bill needed). A page that shows it for many events loads
        their bills first (``with_bills``), or each reviewed one asks for its own."""
        if self.state == State.REVIEWED and self.kind.billable:
            if self.billings.all() or self.multibillings.all():
                return "Paid" if self.paid else "Awaiting payment"
            return "No bill needed" if hasattr(self, 'no_bill_needed') else "To be billed"
        return self.get_state_display()

    @property
    def paid(self):
        """True if the bill that stands for this event is marked paid: its latest one, by the rule finance measures
        payment against (``finance.calculators.latest_bill``). A correction billed after a payment is unpaid until it is
        paid too."""
        from finance.calculators import latest_bill  # finance imports the events models
        bill = latest_bill(self)
        return bill is not None and bill.date_paid is not None

    @property
    def over(self):
        """True once the event has ended."""
        return self.datetime_end < datetime.datetime.now(datetime.timezone.utc)

    @property
    def late(self):
        """True if the request came in less than two weeks before it starts."""
        return self.datetime_start - self.submitted_on < datetime.timedelta(weeks=2)

    @property
    def oneoffs(self):
        """The event's one-off charges (``EventArbitrary``)."""
        return self.arbitraryfees.all()

    @property
    def oneoff_total(self):
        """The one-off charges added up. Credits are negative, so they come off."""
        return sum([x.totalcost for x in self.oneoffs])

    @property
    def org_to_be_billed(self):
        """The client the bill goes to: ``billing_org`` if set, otherwise the first client on the event."""
        return self.billing_org or next(iter(self.org.all()), None)

    @property
    def last_bill(self):
        """The newest bill of the event's own (multi-bills not included)."""
        return max(self.billings.all(), key=lambda bill: (bill.date_billed, bill.pk), default=None)

    @property
    def term(self):
        """The WPI term it counts in, from its start (``events/terms.py``): a ``Period``, shown as its code, such as B26,
        or None when no term typed in covers it."""
        from events.terms import term_for
        return term_for(self.datetime_start)

    @property
    def term_note(self):
        """"before classes" or "after classes" when it falls in a break its term takes in, else ''."""
        term = self.term
        return term.break_label(timezone.localtime(self.datetime_start).date()) if term else ''

    @property
    def datetime_nice(self):
        """Start to end as one short range, the way the rest of the site writes dates. Only the day, and "time TBD",
        while the times aren't known."""
        return self.range_words()

    @property
    def datetime_short(self):
        """``datetime_nice`` for an email or a Slack message, without the year when it is this one."""
        return self.range_words(short=True)

    def range_words(self, short=False):
        from data.templatetags.lnldb_tags import format_range, when
        if not self.time_unknown:
            return format_range(self.datetime_start, self.datetime_end, short)
        first, last = timezone.localdate(self.datetime_start), timezone.localdate(self.datetime_end)
        return '%s · time TBD' % (when(first, short) if first == last else '%s – %s' % (when(first, short), when(last, short)))

    @property
    def is_film(self):
        """Whether its kind is a film. Every film is projection, whether or not a service is booked (one with no title
        yet may book none), and nothing else is."""
        return self.kind.purpose == EventKind.Purpose.FILM

    @property
    def has_projection(self):
        """Whether it is on Projection's side: a film, whatever services it books (``HAS_PROJECTION``)."""
        return self.is_film

    @property
    def eventservices(self):
        raise NotImplementedError('You did not implement eventservices in your subclass!')

    @property
    def categories(self):
        raise NotImplementedError('You did not implement categories in your subclass!')

    @property
    def service_categories(self):
        """The kinds of service booked, in the categories' own order, for example ``Lighting, Sound``. This is what
        pages and emails show; a service's short name is never shown."""
        return ", ".join(category.name for category in sorted(self.categories, key=lambda c: (c.order, c.name)))

    @property
    def eventcount(self):
        raise NotImplementedError('You did not implement eventcount in your subclass!')

    class Meta:
        verbose_name = 'event'
        permissions = (
            ("view_events", "Show an event that isn't hidden"),
            ("add_raw_event", "Use the editor to create an event"),
            ("event_images", "Upload images to an event"),
            ("view_hidden_event", "Show hidden events"),
            ("edit_event_visibility", "Choose who can see an event"),
            ("cancel_event", "Declare an event to be canceled"),
            ("event_attachments", "Add files to an event"),
            ("edit_event_times", "Modify the dates for an event"),
            ("add_event_report", "Add reports about the event"),
            ("edit_event_fund", "Change where money for an event comes from"),
            ("view_event_billing", "See financial info for event"),
            ("view_event_reports", "See reports for event"),
            ("edit_event_text", "Update any event descriptions"),
            ("edit_event_status", "Change the status for an event"),
            ("adjust_event_owner", "Change the event contact and organization"),
            ("edit_event_hours", "Modify the time sheets"),
            ("edit_event_flags", "Add flags to an event"),
            ("edit_event_lnl_contact", "Change the LNL contact for an event"),
            ("event_view_sensitive", "Show internal notes and other metadata marked as not public"),
            ("approve_event", "Confirm an event"),
            ("accept_event", "Accept an event: say LNL will do it"),
            ("call_rain_plan", "Move an event to its rain location, and back"),
            ("edit_event_groups", "Make programs and groups, and put events in them"),
            ("assign_positions", "Assign crew chiefs and other crew positions"),
            ("see_crew_interest", "See who is interested in open positions"),
            ("decline_event", "Decline an event"),
            ("can_chief_event", "Can crew chief an event"),
            ("review_event", "Review an event for billing"),
            ("send_event_documents", "Send quotes and estimates, and record that a quote was accepted"),
            ("adjust_event_charges", "Add charges and change event type"),
            ("bill_event", "Send bills and mark event paid"),
            ("close_event", "Lock an event after everything is done."),
            ("view_test_event", "Show events for testing"),
            ("event_view_granular", "See debug data like ip addresses"),
            ("event_view_debug", "See debug events"),
            ("reopen_event", "Reopen a closed, declined, or canceled event"),
        )
        ordering = ['-datetime_start']


#: Projection's side of the partition: the films. Every film is projection and nothing else is, whatever services an
#: event books (docs/plans/projection-by-kind.md). The kind's purpose is set in the admin.
HAS_PROJECTION = Q(kind__purpose=EventKind.Purpose.FILM)


#: Events that book a projection service. Not a side of the partition: what the admin's "Looks like another kind" and
#: the cleanup after the deploy look through for events that may be films.
BOOKS_PROJECTION = Q(serviceinstance__service__category__is_projection=True) | Q(Event___projection__isnull=False)


def projection_filter(events, choice):
    """The partition switch on event lists and calendars: ``only`` (Projection) keeps the films and ``hide`` (Event
    Production) everything else, so every event is on one side. Anything else keeps all."""
    side = projection_q(choice)
    return events if side is None else events.filter(side)


def projection_q(choice):
    """The side of the partition a choice of the switch keeps, as a filter on events, or None when it keeps all."""
    return {'only': HAS_PROJECTION, 'hide': ~HAS_PROJECTION}.get(choice)


def with_bills(events):
    """The events with what ``BaseEvent.status`` reads loaded with them: their kind, bills, multi-bills and *No bill
    needed* record. A page that shows many events' statuses (a list, a calendar, search) asks for them this way, so
    finding out where each one's bill is takes three queries for the page rather than up to five for each event."""
    return events.select_related('kind', 'no_bill_needed').prefetch_related('billings', 'multibillings')


def with_2012(events):
    """A page of events as a list, with what a 2012 event keeps on itself loaded for all of them at once: its services
    and its crew chiefs. A queryset can't be told to prefetch these, because 2019 events don't have them."""
    events = list(events)
    prefetch_related_objects([event for event in events if isinstance(event, Event)], 'lighting__category',
                             'sound__category', 'projection__category', 'otherservices__category', 'crew_chief')
    return events


def events_with_projection(event_ids):
    """Of these events, the ids of those on Projection's side, the films (``HAS_PROJECTION``). One query for a whole
    list, where ``has_projection`` asks about one event at a time."""
    if not event_ids:
        return set()
    return set(BaseEvent.objects.filter(pk__in=event_ids).filter(HAS_PROJECTION).values_list('pk', flat=True))


# do not use ignore_duplicates=True because it does not follow relations
@reversion.register(follow=['baseevent_ptr'])
class Event(BaseEvent):
    """A 2012 event: the model before the 2019 price list, kept so old events still open.

    Nothing makes new ones. Its services are three fixed levels (``lighting``, ``sound``, ``projection``) plus
    ``otherservices``, and it is priced from each service's ``base_cost`` with a flat 15% off lighting and sound when
    both are booked. Fields marked DEPRECATED are no longer shown or written.
    """
    icon = 'megaphone'
    objects = OptimizedEventManager()

    # Dates & Times
    datetime_setup_start = models.DateTimeField(null=True, blank=True, db_index=True)  # DEPRECATED

    # service levels
    lighting = models.ForeignKey('Lighting', on_delete=models.PROTECT, null=True, blank=True, related_name='lighting')
    sound = models.ForeignKey('Sound', on_delete=models.PROTECT, null=True, blank=True, related_name='sound')
    projection = models.ForeignKey('Projection', on_delete=models.PROTECT, null=True, blank=True, related_name='projection')

    lighting_reqs = models.TextField(null=True, blank=True)
    sound_reqs = models.TextField(null=True, blank=True)
    proj_reqs = models.TextField(null=True, blank=True)

    # Any other services, and what the client asked for: listed under Services on the event's page.
    otherservices = models.ManyToManyField('Service', blank=True)
    otherservice_reqs = models.TextField(null=True, blank=True)
    setup_location = models.ForeignKey('Location', on_delete=models.PROTECT, related_name="setuplocation", null=True, blank=True)  # DEPRECATED

    payment_amount = models.IntegerField(blank=True, null=True, default=None)

    # Crew, before positions and Hours took over.
    crew_chief = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='crewchiefx')
    crew = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='crewx')
    # How many services the event has, stored on save. Unused: nothing reads it any more.
    ccs_needed = models.PositiveIntegerField(default=0, db_index=True)

    def save(self, force_insert=False, force_update=False, using=None,
             update_fields=None):
        """Store ``ccs_needed`` (the number of services) before saving."""
        self.ccs_needed = self.eventcount
        if update_fields is not None:
            update_fields = {*update_fields, 'ccs_needed'}
        super().save(force_insert=force_insert, force_update=force_update, using=using,
                                update_fields=update_fields)

    @property
    def eventcount(self):
        """How many services are booked."""
        return len(self.eventservices)

    @property
    def eventservices(self):
        """The booked services: the three levels that are set, then the other services."""
        foo = []
        if self.lighting:
            foo.append(self.lighting)
        if self.sound:
            foo.append(self.sound)
        if self.projection:
            foo.append(self.projection)
        try:
            if self.otherservices:
                foo.extend([s for s in self.otherservices.all()])
        except ValueError:
            pass
        return foo

    # Pricing. Each service has extras (by their category's purpose) and a total of base cost plus extras.
    def _extras_in(self, purpose):
        return [line for line in rows_of(self.extrainstance_set, 'extra__category')
                if line.extra.category.purpose == purpose]

    @property
    def extras_lighting(self):
        from events.models.services import Category  # that module imports this one
        return self._extras_in(Category.Purpose.LIGHTING)

    @property
    def cost_lighting_extras(self):
        return sum([x.totalcost for x in self.extras_lighting])

    @property
    def cost_lighting_total(self):
        extras = self.cost_lighting_extras
        if self.lighting:
            servicecost = self.lighting.base_cost
        else:
            servicecost = 0

        return extras + servicecost

    @property
    def extras_sound(self):
        from events.models.services import Category  # that module imports this one
        return self._extras_in(Category.Purpose.SOUND)

    @property
    def cost_sound_extras(self):
        return sum([x.totalcost for x in self.extras_sound])

    @property
    def cost_sound_total(self):
        extras = self.cost_sound_extras
        if self.sound:
            servicecost = self.sound.base_cost
        else:
            servicecost = 0

        return extras + servicecost

    @property
    def extras_projection(self):
        from events.models.services import Category  # that module imports this one
        return self._extras_in(Category.Purpose.PROJECTION)

    @property
    def cost_projection_extras(self):
        return sum([x.totalcost for x in self.extras_projection])

    @property
    def cost_projection_total(self):
        extras = self.cost_projection_extras
        if self.projection:
            servicecost = self.projection.base_cost
        else:
            servicecost = 0

        return extras + servicecost

    @property
    def services_other(self):
        return self.otherservices.all()

    @property
    def cost_other_services(self):
        return sum([x.base_cost for x in self.services_other])

    @property
    def extras_other(self):
        from events.models.services import Category  # that module imports this one
        return self._extras_in(Category.Purpose.MISC)

    @property
    def cost_other_extras(self):
        return sum([x.totalcost for x in self.extras_other])

    @property
    def extras_total(self):
        if self.services_other:
            servicecost = self.cost_other_services
        else:
            servicecost = decimal.Decimal("0.00")
        extrascost = self.cost_other_extras
        return extrascost + servicecost

    @property
    def discount_applied(self):
        """True when both lighting and sound are booked, which takes 15% off their base costs."""
        services = (self.sound, self.lighting)
        service_count = sum([1 for s in services if s])
        if service_count > 1:
            return True
        else:
            return False

    @property
    def cost_total_pre_discount(self):
        return self.cost_projection_total + self.cost_lighting_total + \
            self.cost_sound_total + self.extras_total + self.oneoff_total

    @property
    def discount_value(self):
        if self.discount_applied:
            return decimal.Decimal(self.sound.base_cost + self.lighting.base_cost) * decimal.Decimal(".15")
        else:
            return decimal.Decimal("0.0")

    @property
    def cost_total(self):
        return self.cost_projection_total + self.cost_lighting_total \
            - self.discount_value + self.cost_sound_total + self.extras_total + self.oneoff_total

    @property
    def categories(self):
        return {service.category for service in self.eventservices}

    class Meta:
        verbose_name = '2012 event'


# do not use ignore_duplicates=True because it does not follow relations (and is slow)
@reversion.register(follow=['baseevent_ptr'])
class Event2019(BaseEvent):
    """An event under the 2019 price list: every event made since then.

    Services are ``ServiceInstance`` rows (each with the client's notes for it). The price comes from:

    - each service and extra at the event's ``pricelist`` price, or the item's own price if the list has none. Once
      prices are frozen (``events/pricing.py``), a line keeps its own price and the list no longer matters to it;
    - discounts and fees: the old rule (15% off lighting, sound, rigging and power plus extras when lighting and sound
      are both booked) unless ``uses_new_discounts`` is set, in which case ``applied_discounts`` and
      ``applied_fees`` apply at the price list's percentages to the categories each one names;
    - rentals, with the price list's rental fee on those marked for it;
    - one-off charges (``EventArbitrary``);
    - LNL's gear rented out, on a kind priced item by item: the pull list's lines that have a price.

    ``is_sga_funded`` charges the client only for rentals and one-offs: LNL's own services and gear come to $0. Finance's
    billing reads ``cost_total`` and its parts, so a change to any of these changes bills.
    """

    is_event2019 = True  # for a template, which can't ask the class

    # Where the client pays from in Workday. Billing confirms these with the client for every event.
    workday_fund = models.IntegerField(null=True, blank=True)
    get_workday_fund_display = fund_name
    worktag = models.CharField(max_length=10, null=True, blank=True)
    workday_form_comments = models.TextField(null=True, blank=True)
    workday_entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                           related_name="workdayentries", null=True, blank=True)
    entered_into_workday = models.BooleanField(
        "Entered into Workday", default=False,
        help_text='The Treasurer has created an ISD in Workday for this event.'
    )

    # Post-event survey
    send_survey = models.BooleanField(
        default=True, help_text='Email the requester the survey after the event.'
    )
    survey_sent = models.BooleanField(default=False, help_text='The survey has been sent to the client.')

    # The event's booking in 25Live, the university's room scheduler.
    reference_code = models.CharField(max_length=12, null=True, blank=True,
                                      help_text="From the event's 25Live page.")
    event_id = models.IntegerField(null=True, blank=True,
                                   help_text='The 25Live event ID. Worked out from the reference code if left empty.')

    # With no price list, each service and extra is charged at its own base price.
    pricelist = models.ForeignKey("Pricelist", null=True, blank=True, on_delete=models.PROTECT,
            help_text='The price list it is billed from.')

    uses_new_discounts = models.BooleanField(default=False, help_text='Uses the new discount system.')
    applied_fees = models.ManyToManyField("Fee", through='EventFee', blank=True, help_text='Fees applied to it.')
    applied_discounts = models.ManyToManyField("Discount", through='EventDiscount', blank=True,
            help_text='Discounts applied to it.')

    # Set when a quote is made or the event is billed (events/pricing.py).
    prices_frozen_on = models.DateTimeField(null=True, blank=True, editable=False)
    frozen_rental_fee_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                                    editable=False)

    is_sga_funded = models.BooleanField(default=False, verbose_name="Is SGA-funded",
            help_text="SGA pays for LNL's services and gear. The client still pays sub-rentals, without the fee, "
                      "and one-off charges.")
    picture = PrivatePictureField(upload_to=picture_name, blank=True,
                               help_text="Shown on its crew chief call card and its GBM slide. Duplicate copies it.")

    file_name = 'Picture'  # what a form calls the kept picture, whose stored name is random

    def private_file_url(self):
        return reverse('events:picture', args=[self.pk])

    # The price below is worked out from these rows. A page that shows it calls ``pricing.load`` first, which loads them
    # and the price list once, or each part asks for its own again.
    @property
    def _service_lines(self):
        return rows_of(self.serviceinstance_set, 'service__category')

    @property
    def _extra_lines(self):
        return rows_of(self.extrainstance_set, 'extra__category')

    @property
    def eventservices(self):
        """The booked services, as ``Service`` rows."""
        from events.models.services import Service  # that module imports this one
        return Service.objects.filter(serviceinstance__in=self.serviceinstance_set.order_by())

    @property
    def categories(self):
        """The service categories booked. A list that shows them prefetches
        ``serviceinstance_set__service__category``."""
        return {instance.service.category for instance in self._service_lines}

    @property
    def eventcount(self):
        """How many service categories are booked (lighting and sound is 2, however many services each has)."""
        return self.serviceinstance_set.aggregate(Count('service__category', distinct=True))['service__category__count']

    @property
    def services_total(self):
        """The booked services at this event's prices."""
        return sum(si.cost for si in self._service_lines)

    @property
    def extras_total(self):
        """The extras at this event's prices, times their quantities."""
        return sum(ei.totalcost for ei in self._extra_lines)

    @property
    def rental_fee_percent(self):
        """The rental fee: the frozen one, else the price list's, else 15%."""
        if self.frozen_rental_fee_percent is not None:
            return self.frozen_rental_fee_percent
        return self.pricelist.rental_fee_percentage if self.pricelist else decimal.Decimal(15)

    @property
    def rental_fee_total(self):
        """The rental fee on the rentals marked for it, rounded down to the cent."""
        percent = self.rental_fee_percent
        applicable_total = sum(decimal.Decimal(rental.totalcost) for rental in self.rentals.all()
                               if rental.rental_fee_applied)
        total = applicable_total * decimal.Decimal(percent) / decimal.Decimal("100")
        return total.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)

    @property
    def rentals_total(self):
        """Rentals plus the rental fee."""
        return sum(rental.totalcost for rental in self.rentals.all()) + self.rental_fee_total

    @property
    def gear_lines(self):
        """The priced lines of its pull list: LNL's own gear rented out (``PullItem.charged``)."""
        return [line for line in self.pull_list.all() if line.charged]

    @property
    def gear_total(self):
        """LNL's own gear rented out, added up. It takes no discount or fee, and like LNL's services an SGA-funded event
        doesn't pay it."""
        return sum((line.totalcost for line in self.gear_lines), decimal.Decimal('0.00'))

    @property
    def cost_total_pre_discount(self):
        """Services, extras, one-offs and LNL's gear rented out, before discounts and fees. Sub-rentals are not
        included."""
        return self.services_total + self.extras_total + self.oneoff_total + self.gear_total

    def category_subtotal(self, category):
        """One category's services and extras, less its discounts and plus its fees (new discount system only)."""
        return sum(si.cost for si in self._service_lines if si.priced_category.pk == category.pk) + \
               sum(ei.totalcost for ei in self._extra_lines if ei.priced_category.pk == category.pk) - \
               sum(self.get_discount_values(category=category).values()) + \
               sum(self.get_fee_values(category=category).values())

    @property
    def discount_applied(self):
        """True when the old 15% discount applies: old discount system, and lighting and sound both booked."""
        from events.models.services import Category  # that module imports this one
        if self.uses_new_discounts:
            return False

        return {Category.Purpose.LIGHTING, Category.Purpose.SOUND} <= {
            line.priced_category.purpose for line in self._service_lines}

    @property
    def discount_value(self):
        """The old discount: 15% of lighting, sound, rigging and power services plus all extras, rounded down."""
        from events.models.services import Category  # that module imports this one
        if self.discount_applied:
            discountable_total = sum(decimal.Decimal(si.cost) for si in self._service_lines
                                     if si.priced_category.purpose in Category.OLD_DISCOUNT) + self.extras_total
            discount = discountable_total * decimal.Decimal(".15")
            return discount.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)
        else:
            return decimal.Decimal("0.0")

    def _amounts_of(self, rows, category=None):
        """What each of the event's discounts or fees comes to, as ``(row, percent, amount)``, optionally for one category
        only. ``rows`` are its ``EventDiscount`` or ``EventFee`` rows. One with no percentage, or that comes to $0, is
        left out; ``pricing.problems`` is what says a percentage is missing."""
        if not self.uses_new_discounts:
            return []
        amounts, services, extras = [], self._service_lines, self._extra_lines
        for row in rows:
            percent = row.percent
            if percent is None:
                continue
            covered = set(row.covers)
            if category:
                covered &= {category.pk}
            total = sum(decimal.Decimal(line.cost) for line in services if line.priced_category.pk in covered) \
                + sum(decimal.Decimal(line.totalcost) for line in extras if line.priced_category.pk in covered)
            if total:
                amount = total * decimal.Decimal(percent) / decimal.Decimal("100")
                amounts.append((row, percent, amount.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)))
        return amounts

    def _percentages_of(self, rows, category=None):
        """The amounts of ``_amounts_of``, keyed by ``(item, percent)``."""
        return {(row.item, percent): amount for row, percent, amount in self._amounts_of(rows, category)}

    @property
    def discounts_listed(self):
        """Each applied discount's ``(row, percent, amount)``, for a page that says what it covers (``row.covers``)."""
        return self._amounts_of(rows_of(self.discount_rows, 'discount'))

    @property
    def fees_listed(self):
        """Each applied fee's ``(row, percent, amount)``, as ``discounts_listed``."""
        return self._amounts_of(rows_of(self.fee_rows, 'fee'))

    def get_discount_values(self, category=None):
        """Each applied discount's amount, keyed by ``(discount, percent)``. Empty under the old discount system."""
        return self._percentages_of(rows_of(self.discount_rows, 'discount'), category)
    discount_values = property(get_discount_values)

    def get_fee_values(self, category=None):
        """Each applied fee's amount, keyed by ``(fee, percent)``."""
        return self._percentages_of(rows_of(self.fee_rows, 'fee'), category)
    fee_values = property(get_fee_values)

    @property
    def lnl_services_subtotal(self):
        """What LNL's own work comes to: services and extras after discounts and fees. Rentals and one-offs are not
        included. An SGA-funded event takes this off the total."""
        if self.uses_new_discounts:
            return self.services_total + self.extras_total - sum(self.discount_values.values()) + sum(self.fee_values.values())
        else:
            return self.services_total + self.extras_total - self.discount_value

    @property
    def cost_total_pre_sga(self):
        """The full price before the SGA-funded rule.

        Under the old discount system rentals are not included here; under the new one they are.
        """
        if self.uses_new_discounts:
            return self.cost_total_pre_discount - sum(self.discount_values.values()) + sum(self.fee_values.values()) + self.rentals_total
        else:
            return self.cost_total_pre_discount - self.discount_value

    @property
    def cost_total(self):
        """What the client is charged.

        An SGA-funded event pays only for rentals (without the fee) and one-offs: neither LNL's services nor its own gear
        rented out. On the old discount system rentals and their fee were never in the total, so it pays only for
        one-offs.
        """
        if not self.is_sga_funded:
            return self.cost_total_pre_sga
        total = self.cost_total_pre_sga - self.lnl_services_subtotal - self.gear_total
        if self.uses_new_discounts:
            total -= self.rental_fee_total
        return total

    @property
    def workday_form_hash(self):
        """The token in the client's Workday form link. It changes when the client, fund or worktag changes, so an
        old link stops working."""
        return hashlib.sha1((
            settings.SECRET_KEY +
            type(self).__name__ +
            'workday_form' +
            str(self.pk) +
            str(self.org_to_be_billed.pk if self.org_to_be_billed is not None else None) +
            str(self.workday_fund) +
            str(self.worktag)
        ).encode('utf-8')).hexdigest()

    class Meta:
        verbose_name = '2019 event'


class StatusChange(models.Model):
    """One change of an event's status: who, when, from what, to what, and why. ``events.workflow.move`` writes them, and
    Reopen and Unreview read them to know what to go back to. ``by`` is empty for a scheduled job. ``from_state`` is
    empty on the entry the migration to statuses gave each event, unless it was called off: then it is the status it
    had before."""
    CLIENT, LNL = 'client', 'lnl'
    #: How the note of an entry starts when the upgrade to statuses gave the event its status and no day was on record.
    GIVEN = 'Set by migration'

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='status_changes')
    at = models.DateTimeField(default=timezone.now)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                           related_name='+')
    from_state = models.CharField(max_length=10, choices=State.choices, blank=True)
    to_state = models.CharField(max_length=10, choices=State.choices)
    note = models.TextField(blank=True)
    called_off_by = models.CharField(max_length=6, blank=True, choices=((CLIENT, 'The client'), (LNL, 'LNL')))

    class Meta:
        ordering = ['-at', '-pk']

    @property
    def known(self):
        """Whether ``at`` is when it really happened. Events from before statuses have an entry for the one they were given,
        and where nothing recorded the day it has only the day of the upgrade."""
        return not self.note.startswith(self.GIVEN)

    def __str__(self):
        return '%s: %s to %s' % (self.event, self.get_from_state_display() or 'nothing', self.get_to_state_display())


delete_files_with_rows(Event2019, 'picture')


delete_files_with_rows(EventGroup, 'picture')
