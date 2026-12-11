"""Events: what LNL is asked to do, and everything recorded about doing it.

An event is a ``BaseEvent`` row with one of two subclasses, through django-polymorphic:

- ``Event2019`` is every event made since the 2019 price list. Its services are ``ServiceInstance`` rows, and it is
  priced from a ``Pricelist`` with extras, fees, discounts and rentals.
- ``Event`` (shown as "2012 Event") is the model before that. It is kept only so old events still open; nothing makes
  new ones. Its services are three fixed foreign keys (``lighting``, ``sound``, ``projection``).

``BaseEvent.objects`` returns the subclass, so code that reads an event usually doesn't need to know which one it has.
Code that only works for one (pricing, the Workday fields, check-in) checks ``isinstance(event, Event2019)``.

Around the event: clients (``Organization``), places (``Building``, ``Location``), crew chiefs (``EventCCInstance``),
hours (``Hours``), check-in (``CrewAttendanceRecord``), crew chief reports (``CCReport``), attachments, quotes,
the post-event survey, and officers' office hours. Bills are in ``finance`` (``finance.models``), which reads these
models; see ``docs/plans/events-overhaul-dependencies.md`` before changing them.
"""
import datetime
import decimal
import hashlib
import os

from django import forms
# noinspection PyUnresolvedReferences
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator
from django.db import models, transaction
from django.db.models import Count, Q, Sum
from django.urls.base import reverse
from django.utils import timezone
from polymorphic.models import PolymorphicManager, PolymorphicModel
import reversion

from data.storage import PrivateFileField, delete_files_with_rows, random_file_name
from events.states import State, from_old_fields, set_old_fields
from events.visibility import LISTED, Visibility

PROJECTIONS = (
    ('16', '16mm'),
    ('35', '35mm'),
    ('70', '70mm'),
)

AGREEMENT_CHOICES = (
    (-1, 'Not applicable'),
    (0, 'Strongly disagree'),
    (1, 'Disagree'),
    (2, 'Neither agree nor disagree'),
    (3, 'Agree'),
    (4, 'Strongly agree'),
)

EXCELLENCE_CHOICES = (
    (-1, 'Not applicable'),
    (0, 'Poor'),
    (1, 'Fair'),
    (2, 'Good'),
    (3, 'Very good'),
    (4, 'Excellent'),
)


def get_host():
    """The site's address (``https://`` plus the first allowed host), for links in calendar files and emails."""
    out = ''
    if settings.SECURE_SSL_REDIRECT:
        out += 'https://'
    else:
        out += 'http://'
    out += settings.ALLOWED_HOSTS[0]
    return out


def get_level_object(level, etype):
    """The 2012 service for a level number and service type (0 lighting, 1 sound, 2 projection).

    Unused: it belonged to the old workorder wizard, which was removed.
    """
    lo = None
    if etype == 0:  # lighting
        lo = Lighting.objects.get(shortname__endswith=str(level))
    elif etype == 1:  # sound
        lo = Sound.objects.get(shortname__endswith=str(level))
    elif etype == 2:  # projection
        lo = Projection.objects.get(shortname=str(level))

    return lo


def consume_event_method(emethod, methodname):
    """Take the level and requirements out of one service step of the old workorder wizard. Unused."""
    level = emethod.pop(methodname)
    reqs = emethod.pop('requirements')

    return level, reqs


class EventManager(models.Manager):
    """Turned the old multi-step workorder wizard's answers into a 2012 ``Event``.

    Unused since the wizard's back end was removed (the new workorder comes with the events overhaul). It stays
    attached to ``Event`` as ``event_mg`` until the 2012 model goes.
    """

    def consume_workorder_formwiz(self, form_fields, wiz):
        # Each wizard step's cleaned data, in step order.
        form_fields = [form.cleaned_data for form in form_fields]
        contact_fields = form_fields[0]
        org_fields = form_fields[1]
        event_details = form_fields[2]
        event_method_details = form_fields[3:]
        event_schedule = form_fields[-1]

        # Contact details.
        contact_email = contact_fields['email']
        contact_phone = contact_fields['phone']
        person_name = contact_fields['name']
        person_name_first, person_name_last = person_name.split(' ', 1)

        # The client.
        group = org_fields['group']

        # Service levels, left empty for services that weren't asked for.
        lighting = None
        sound = None
        projection = None

        # What the client wrote for each service.
        lighting_reqs = None
        sound_reqs = None
        proj_reqs = None

        # Other services.
        otherservices_l = []
        otherdescription = None

        # Extras, one list per service.
        lighting_extras = []
        sound_extras = []
        projection_extras = []

        event_methods = event_details['eventtypes']
        event_name = event_details['eventname']
        location = event_details['location']
        general_description = event_details['general_description']
        event_location = location

        # One wizard step per chosen service, in the order the services were picked.
        for emethod, details in zip(event_methods, event_method_details):
            # Each extra's field name is its ID with a two-character prefix, so k[2:] is the extra's ID.
            if emethod == '0':  # lighting
                level, lighting_reqs = consume_event_method(details, 'lighting')
                for k in details:
                    lighting_extras.append((k[2:], details[k]))
                lighting = level

            elif emethod == '1':  # sound
                level, sound_reqs = consume_event_method(details, 'sound')
                for k in details:
                    sound_extras.append((k[2:], details[k]))
                sound = level

            elif emethod == '2':  # projection
                level, proj_reqs = consume_event_method(details, 'projection')
                projection = level

                for k in details:
                    projection_extras.append((k[2:], details[k]))

            elif emethod == '3':  # other
                otherservices_l = details.pop('services')
                otherdescription = details.pop('otherservice_reqs')

        # The person filling in the form becomes the contact, and their account takes the details they typed.
        u = wiz.request.user
        u.email = contact_email
        u.first_name = person_name_first
        u.last_name = person_name_last
        u.phone = contact_phone
        u.save()

        # Times.
        # setup_start = event_schedule['setup_start']
        setup_complete = event_schedule['setup_complete']
        event_start = event_schedule['event_start']
        event_end = event_schedule['event_end']

        event = self.create(
            submitted_by=wiz.request.user,
            contact=wiz.request.user,
            submitted_ip=wiz.request.META['REMOTE_ADDR'],
            event_name=event_name,

            # datetime_setup_start = setup_start,
            datetime_setup_complete=setup_complete,
            datetime_start=event_start,
            datetime_end=event_end,

            location=event_location,
            description=general_description,

            lighting=lighting,
            sound=sound,
            projection=projection,

            lighting_reqs=lighting_reqs,
            sound_reqs=sound_reqs,
            proj_reqs=proj_reqs,

            # otherservices = otherservices_l,
            # otherservice_reqs = otherdescription

        )
        event.org.add(group)
        if otherservices_l:
            event.otherservices.add(*otherservices_l)
            event.otherservice_reqs = otherdescription

        # Each extra's answer is (quantity, ticked). A ticked checkbox extra is one of it; otherwise the quantity
        # counts.
        for e in lighting_extras:
            if hasattr(e[1], "__getitem__") and e[1][1]:  # for checkbox
                event.extrainstance_set.create(extra_id=int(e[0]), quant=1)
            elif hasattr(e[1], "__getitem__") and e[1][0]:
                event.extrainstance_set.create(extra_id=int(e[0]), quant=int(e[1][0]))

        for e in sound_extras:
            if hasattr(e[1], "__getitem__") and e[1][1]:  # for checkbox
                event.extrainstance_set.create(extra_id=int(e[0]), quant=1)
            if hasattr(e[1], "__getitem__") and e[1][0]:
                event.extrainstance_set.create(extra_id=int(e[0]), quant=int(e[1][0]))
        for e in projection_extras:
            if hasattr(e[1], "__getitem__") and e[1][0]:
                event.extrainstance_set.create(extra_id=int(e[0]), quant=int(e[1][0]))
        event.save()
        return event


class OptimizedEventManager(PolymorphicManager):
    """``Event.objects``: loads the three 2012 service levels in the same query."""

    def get_queryset(self):
        return super(OptimizedEventManager, self).get_queryset()\
                                                 .select_related('lighting')\
                                                 .select_related('sound')\
                                                 .select_related('projection')


class EventKind(models.Model):
    """What sort of calendar item an event is: Event, Movie, Rental, Internal, Placeholder, Test / Joke.

    The list is edited in the admin, so code reads the boxes and never a kind's name. Where code has to pick a kind
    itself, it asks for the one with the right ``purpose``.
    """
    class Purpose(models.TextChoices):
        DEFAULT = 'default', 'New events start as this kind'
        MOVIE = 'movie', "The bulk movie form makes these, and they count as movies shown"
        NOT_OURS = 'not-ours', "Events LNL turned out not to be doing become this kind"
        TEST = 'test', "Tests and jokes. Editing one notifies nobody"

    name = models.CharField(max_length=32, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    active = models.BooleanField(default=True, help_text="Offered for new events. Untick a kind instead of deleting it.")
    purpose = models.CharField(max_length=16, choices=Purpose.choices, blank=True,
                               help_text="What the site itself uses this kind for, if anything. One kind for each.")

    billable = models.BooleanField(default=True, help_text="Can have charges, quotes and invoices.")
    needs_crew = models.BooleanField(default=True, help_text="Listed where crew chiefs are found and assigned.")
    client_facing = models.BooleanField(default=True, help_text="The client gets emails about it, and the survey.")
    checkin_allowed = models.BooleanField(default=True, help_text="Crew can check in to it.")
    counts_for_activity = models.BooleanField(default=True, help_text="Its hours count toward member activation.")
    times_required = models.BooleanField(default=True, help_text="Confirming one without its times warns.")
    counts_in_stats = models.BooleanField(default=True, help_text="Counts in finance's figures and the club's stats.")
    needs_cc_report = models.BooleanField(default=True, help_text="Its crew chiefs owe a report.")
    default_visibility = models.CharField(
        max_length=10, choices=Visibility.choices, default=Visibility.MEMBERS,
        help_text="Who can see one of these once it is confirmed, unless an officer chooses otherwise.")

    default_location = models.ForeignKey('Location', on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='+', help_text="Filled in on a new event of this kind.")
    default_start = models.TimeField(null=True, blank=True, help_text="Filled in on a new event of this kind.")
    default_end = models.TimeField(null=True, blank=True, help_text="Filled in on a new event of this kind.")
    default_payer = models.ForeignKey('Organization', on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+', help_text="Filled in on a new event of this kind.")
    default_lnl_own = models.BooleanField(
        default=False, verbose_name="Starts as LNL's own event",
        help_text="New events of this kind start with \"LNL's own event\" ticked.")
    default_lnl_contact_position = models.ForeignKey(
        'accounts.Officer', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Default LNL contact",
        help_text="Whoever holds this position, or stands in for it, becomes the LNL contact on a new event of this "
                  "kind.")

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    def clean(self):
        if self.purpose and EventKind.objects.filter(purpose=self.purpose).exclude(pk=self.pk).exists():
            raise ValidationError({'purpose': 'Another kind is already used for this.'})

    @classmethod
    def for_purpose(cls, purpose):
        """The kind the site uses for something, or None if the admin has none marked for it."""
        return cls.objects.filter(purpose=purpose).first()

    def default_lnl_contact(self):
        """Who a new event of this kind is given to, or None."""
        return self.default_lnl_contact_position.acting() if self.default_lnl_contact_position else None

    @property
    def stands_out(self):
        """True for any kind but the ordinary one, so lists can name it."""
        return self.purpose != self.Purpose.DEFAULT


class EventSubtype(models.Model):
    """A finer sort within a kind, such as training, setup or strike for an internal event. Edited in the admin."""
    kind = models.ForeignKey(EventKind, on_delete=models.CASCADE, related_name='subtypes')
    name = models.CharField(max_length=32)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    active = models.BooleanField(default=True, help_text="Offered for new events.")
    default_visibility = models.CharField(
        max_length=10, choices=Visibility.choices, blank=True,
        help_text="Who can see one of these once it is confirmed. Empty follows the kind.")

    class Meta:
        ordering = ['kind__order', 'order', 'name']
        constraints = [models.UniqueConstraint(fields=['kind', 'name'], name='unique_subtype_name_per_kind')]

    def __str__(self):
        return self.name


class CalendarNote(models.Model):
    """Something for calendars that isn't an event, such as a WPI academic day. It is never in an event list, the
    stats or finance. Typed in by hand in the admin, which can copy a year's notes forward."""
    title = models.CharField(max_length=128)
    start = models.DateField()
    end = models.DateField(help_text="The last day, the same as the first for a single day.")
    audience = models.CharField(
        max_length=10, default=Visibility.PUBLIC,
        choices=[(value, label) for value, label in Visibility.choices if value != Visibility.INVOLVED])

    class Meta:
        ordering = ['start', 'title']

    def __str__(self):
        return self.title

    def clean(self):
        if self.start and self.end and self.end < self.start:
            raise ValidationError({'end': "The last day can't be before the first."})

    @classmethod
    def for_user(cls, user):
        """The notes this person sees on calendars."""
        return cls.objects.all() if user.has_perm('events.view_hidden_event') \
            else cls.objects.filter(audience__in=LISTED)

    # What events/cal.py reads (see BaseEvent's cal_* methods). Plain dates make an all-day entry, whose end is the
    # day after the last one.
    def cal_name(self):
        return self.title

    def cal_desc(self):
        return ''

    def cal_location(self):
        return ''

    def cal_start(self):
        return self.start

    def cal_end(self):
        return self.end + datetime.timedelta(days=1)

    def cal_link(self):
        return get_host()

    def cal_guid(self):
        return 'calendarnote' + str(self.id) + '@lnldb'


@reversion.register()
class Program(models.Model):
    """A set of groups and events that belong together, such as New Student Orientation or a term's films. It only holds
    them: it is never staffed, billed, reviewed or checked in to, and has no status of its own (``events/groups.py``)."""
    name = models.CharField(max_length=128)
    lnl_contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    verbose_name="LNL contact", related_name='programs')
    default_payer = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='+', help_text="Filled in on a new event straight under it.")
    funding_request = models.CharField(max_length=64, blank=True, help_text="The SGA request that pays for it, if any.")
    notes = models.TextField(blank=True)
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_on', 'name']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('events:program', args=[self.pk])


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

    class Meta:
        ordering = ['-created_on', 'name']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('events:group', args=[self.pk])

    @property
    def is_billed(self):
        """Whether a multi-bill covers any of its events."""
        return self.events.filter(multibillings__isnull=False).exists()


@reversion.register(follow=['extrainstance_set', 'arbitraryfees'])
class BaseEvent(PolymorphicModel):
    """What every event has, whichever model it is: name, client, contact, place, times, flags and status.

    ``Event2019`` and the 2012 ``Event`` both inherit it. It holds the parts of the 2012 model that the 2019 model
    kept; what the 2019 model dropped stays on ``Event``. Everything that points at an event (crew chiefs, hours,
    reports, attachments, bills) points at ``BaseEvent``, so it works for both.

    ``state`` is where the event stands (``events/states.py``), and only ``events.workflow.move`` changes it.
    ``approved``, ``reviewed``, ``closed`` and ``cancelled``, each with who set it and when, and ``event_status`` are
    what it replaced. They follow it until every reader has moved. ``status`` is the word pages show, which also says
    where the bill is. Subclasses must implement
    ``has_projection``, ``eventservices``, ``categories`` and ``eventcount``.

    ``kind`` and ``visibility`` say what it is and who can see it (``events/visibility.py``). ``sensitive`` and
    ``test_event`` are the flags they replaced, kept in step by ``save`` until they are removed.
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
    event_status = models.CharField(max_length=20, choices=settings.EVENT_STATUSES, default='Prospective')
    description = models.TextField(null=True, blank=True)
    location = models.ForeignKey('Location', on_delete=models.PROTECT)
    # Pages call these three the requester (a person), the clients and the payer.
    contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, verbose_name="Requester", related_name="contact")
    lnl_contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, verbose_name="LNL Contact", related_name="lnl_contact")
    org = models.ManyToManyField('Organization', blank=True, verbose_name="Client", related_name='events')
    billing_org = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True, verbose_name="Payer", related_name="billedevents")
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

    internal_notes = models.TextField(null=True, blank=True, help_text="Notes that the client and general body should never see.")
    billed_in_bulk = models.BooleanField(default=False, db_index=True, help_text="Check if billing of this event will be deferred so that it can be combined with other events in a single invoice")
    # Replaced by visibility and kind, which decide; these only follow them.
    sensitive = models.BooleanField(default=False, editable=False)
    test_event = models.BooleanField(default=False, editable=False)

    state = models.CharField("status", max_length=10, choices=State.choices, default=State.REQUESTED, db_index=True,
                             editable=False)
    costs_billed = models.BooleanField(
        default=False, editable=False,
        help_text="Cancelled, but some costs are still owed, so it was reviewed and billed. It still counts as "
                  "cancelled everywhere but in billing.")

    # The old status flags. They follow state; see events/workflow.py.
    approved = models.BooleanField(default=False)
    approved_on = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="eventapprovals", null=True, blank=True)

    reviewed = models.BooleanField(default=False)
    reviewed_on = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="eventbillingreview", null=True, blank=True)

    closed = models.BooleanField(default=False)
    closed_on = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="eventclosings", null=True, blank=True)

    cancelled = models.BooleanField(default=False)
    cancelled_on = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="eventcancellations", null=True, blank=True)
    cancelled_reason = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.event_name

    #: What ``save`` compares with the row as it was read, to tell which side of an old and new pair was changed.
    OLD_STATUS = ('approved', 'reviewed', 'closed', 'cancelled', 'event_status')
    WATCHED = ('kind_id', 'visibility', 'sensitive', 'test_event', 'state', *OLD_STATUS)

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._remember()
        return instance

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._remember()

    def _remember(self):
        self._as_read = {name: self.__dict__[name] for name in self.WATCHED if name in self.__dict__}

    def _changed(self, name):
        """Whether a field differs from the row as it was read, or from a new event's defaults."""
        before = getattr(self, '_as_read', None)
        if before is None:
            before = {field: self._meta.get_field(field).get_default() for field in self.WATCHED}
        return name in before and name in self.__dict__ and self.__dict__[name] != before[name]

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

    def _settle_kind_and_visibility(self):
        """Fill in the kind, and keep the old flags in step with it and the visibility.

        Nothing in the site sets the old flags any more, but commands and older code that do still work: a flag that
        was changed while its new field wasn't is carried over first."""
        carried = False
        if self._changed('test_event') and not self._changed('kind_id'):
            carried = True
            self.kind = EventKind.for_purpose(
                EventKind.Purpose.TEST if self.test_event else EventKind.Purpose.DEFAULT)
            if self.test_event:
                self.set_visibility(Visibility.OFFICERS)
            else:
                self.visibility, self.visibility_by_hand = Visibility.OFFICERS, False
        elif self.kind_id is None:
            self.kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
        if self._changed('sensitive') and not self._changed('visibility'):
            carried = True
            if self.sensitive:
                self.set_visibility(Visibility.INVOLVED)
            else:
                self.visibility, self.visibility_by_hand = Visibility.OFFICERS, False
        just_approved = self._changed('approved') and not self._changed('visibility')
        if self.approved and self.visibility == Visibility.OFFICERS and (carried or just_approved):
            self.publish()
        self.sensitive = self.visibility == Visibility.INVOLVED
        self.test_event = self.is_test

    def _settle_status(self):
        """Keep the status and the old flags in step, whichever one was changed. ``workflow.move`` changes both, so this
        only has work to do for the admin, commands and older code. Returns the status before, if that code changed
        it."""
        before = getattr(self, '_as_read', {}).get('state')
        old_changed = any(self._changed(name) for name in self.OLD_STATUS)
        if self._changed('state'):
            if not old_changed:
                set_old_fields(self, self.state, None, timezone.now())
        elif old_changed:
            self.state = from_old_fields(self, ended=self.datetime_end < timezone.now())
            if before and before != self.state:
                return before
        return None

    def _settle_times(self):
        """While the times aren't known, the stored ones are the whole day, so the date and the times can't disagree and
        every filter by date still finds the event."""
        if self.time_unknown:
            start, end = timezone.localtime(self.datetime_start), timezone.localtime(self.datetime_end)
            self.datetime_start = start.replace(hour=0, minute=0, second=0, microsecond=0)
            self.datetime_end = end.replace(hour=23, minute=59, second=0, microsecond=0)

    def _settle_group(self):
        """An event in a group always has the group's payer and program."""
        if self.group_id:
            self.program_id = self.group.program_id
            if self.group.payer_id or self.group.lnl_own:
                self.billing_org_id = self.group.payer_id

    def save(self, *args, **kwargs):
        self._settle_times()
        self._settle_group()
        moved_from = self._settle_status()
        self._settle_kind_and_visibility()
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = {*kwargs['update_fields'], 'kind', 'visibility', 'visibility_by_hand',
                                       'sensitive', 'test_event', 'state', *self.OLD_STATUS, 'program',
                                       'billing_org'}
        super().save(*args, **kwargs)
        self._remember()
        if moved_from:
            StatusChange.objects.create(event=self, from_state=moved_from, to_state=self.state,
                                        note='Changed outside the event page.')

    @property
    def is_test(self):
        """True for a test or a joke."""
        return self.kind.purpose == EventKind.Purpose.TEST

    # The cal_* methods are what events/cal.py reads to write a calendar entry. EventCCInstance (a chief's setup)
    # and EventOccurrence (one part of a multi-part event) have the same set, so the feed treats all three alike.
    def cal_name(self):
        """Title on calendars."""
        return self.event_name

    def cal_desc(self):
        """Calendar description: the clients, the crew chiefs and their services, and the first 50 characters of
        the description."""
        desc = ""
        desc += "Requested by "
        orgs = self.org.all()
        if len(orgs) > 0:
            for org in orgs:
                desc += org.name + ", "
            desc = desc[:-2] + ".\n"  # replaces the last ", " with a full stop
        ccs = self.ccinstances.all()
        if len(ccs) > 0:
            desc += "Crew Chiefs: "
            for cc in ccs:
                desc += cc.crew_chief.get_full_name() + " [" + cc.category.name + "], "
            desc = desc[:-2] + ".\n"  # replaces the last ", " with a full stop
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
        return get_host() + reverse('events:detail', args=[self.id])

    def cal_guid(self):
        """Calendar ID, so a calendar app updates the entry instead of adding a second one."""
        return "event" + str(self.id) + "@lnldb"

    @property
    def chiefs_by_setup(self):
        """The crew chief assignments, earliest setup first, then those with no setup time of their own."""
        return sorted(self.ccinstances.all(),
                      key=lambda cc: (cc.setup_start is None, cc.setup_start or self.datetime_start, cc.pk))

    @property
    def crew_needing_reports(self):
        """The lead positions whose person still owes this event a report."""
        from events.reports import missing_on
        return missing_on(self)

    @property
    def submitted_reports(self):
        """The reports that have been handed in, and its group's. Drafts are only for their authors."""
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
        its bill is (To Be Billed, Awaiting Payment or Paid)."""
        if self.state == State.REVIEWED and self.kind.billable:
            return "Paid" if self.paid else "Awaiting Payment" if self.unpaid else "To Be Billed"
        return self.get_state_display()

    @property
    def unpaid(self):
        """True if a bill or multi-bill covering this event was sent and isn't paid."""
        return self.billings.filter(date_paid__isnull=True, date_billed__isnull=False).exists() \
            or self.multibillings.filter(date_paid__isnull=True, date_billed__isnull=False).exists()

    @property
    def paid(self):
        """True if any bill or multi-bill covering this event is marked paid. Finance measures payment against the
        latest bill (``latest_bill`` there); this older check only asks whether any is paid."""
        return self.billings.filter(date_paid__isnull=False).exists() \
            or self.multibillings.filter(date_paid__isnull=False).exists()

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
        if not self.billing_org:
            return self.org.all()[0] if self.org.exists() else None
        else:
            return self.billing_org

    @property
    def last_billed(self):
        """Date of the newest bill, or of the newest multi-bill if the event has no bill of its own."""
        if self.billings.exists():
            return self.billings.order_by('-date_billed').first().date_billed
        elif self.multibillings.exists():
            return self.multibillings.order_by('-date_billed').first().date_billed

    @property
    def last_bill(self):
        """The newest bill of the event's own (multi-bills not included)."""
        return self.billings.order_by('-date_billed').first()

    @property
    def times_billed(self):
        """Bills plus multi-bills that include this event."""
        return self.billings.count() + self.multibillings.count()

    @property
    def last_paid(self):
        """Date the newest paid bill was paid, falling back to multi-bills."""
        paid_bills = self.billings.filter(date_paid__isnull=False)
        if paid_bills.exists():
            return paid_bills.order_by('-date_paid').first().date_paid
        paid_multibills = self.multibillings.filter(date_paid__isnull=False)
        if paid_multibills.exists():
            return paid_multibills.order_by('-date_paid').first().date_paid

    @property
    def datetime_nice(self):
        """Start to end as one short range, the way the rest of the site writes dates. Only the day, and "time TBD",
        while the times aren't known."""
        from data.templatetags.lnldb_tags import format_range, when
        if not self.time_unknown:
            return format_range(self.datetime_start, self.datetime_end)
        first, last = timezone.localdate(self.datetime_start), timezone.localdate(self.datetime_end)
        return '%s · time TBD' % (when(first) if first == last else '%s – %s' % (when(first), when(last)))

    @property
    def has_projection(self):
        assert False, 'You did not implement has_projection in your subclass!'

    @property
    def eventservices(self):
        assert False, 'You did not implement eventservices in your subclass!'

    @property
    def categories(self):
        assert False, 'You did not implement categories in your subclass!'

    @property
    def service_categories(self):
        """The kinds of service booked, in the categories' own order, for example ``Lighting, Sound``. This is what
        pages and emails show; a service's short name is never shown."""
        return ", ".join(category.name for category in sorted(self.categories, key=lambda c: (c.order, c.name)))

    @property
    def eventcount(self):
        assert False, 'You did not implement eventcount in your subclass!'

    class Meta:
        verbose_name = 'Event'
        permissions = (
            ("view_events", "Show an event that isn't hidden"),
            ("add_raw_event", "Use the editor to create an event"),
            ("event_images", "Upload images to an event"),
            ("view_hidden_event", "Show hidden events"),
            ("edit_event_visibility", "Choose who can see an event"),
            ("cancel_event", "Declare an event to be cancelled"),
            ("event_attachments", "Upload attachments to an event"),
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
            ("reopen_event", "Reopen a closed, declined, or cancelled event"),
        )
        ordering = ['-datetime_start']


#: Events with a projection service, whatever else is booked on them.
HAS_PROJECTION = Q(serviceinstance__service__category__is_projection=True) | Q(Event___projection__isnull=False)
#: Events with any service that isn't projection.
HAS_OTHER_SERVICE = (Q(serviceinstance__service__category__is_projection=False) | Q(Event___lighting__isnull=False)
                     | Q(Event___sound__isnull=False) | Q(Event___otherservices__category__is_projection=False))


def projection_filter(events, choice):
    """The partition switch on event lists and calendars. ``hide`` (Event Production) leaves out events that are only
    projection, and ``only`` (Projection) keeps every event with a projection service. Anything else keeps all."""
    with_projection = BaseEvent.objects.filter(HAS_PROJECTION)
    if choice == 'only':
        return events.filter(pk__in=with_projection.values('pk'))
    if choice == 'hide':
        mixed = BaseEvent.objects.filter(HAS_OTHER_SERVICE)
        return events.exclude(Q(pk__in=with_projection.values('pk')) & ~Q(pk__in=mixed.values('pk')))
    return events


def events_with_projection(event_ids):
    """Of these events, the ids of those with a projection service, whatever else is booked on them. One query for a
    whole list, where ``has_projection`` asks about one event at a time."""
    if not event_ids:
        return set()
    return set(BaseEvent.objects.filter(pk__in=event_ids).filter(HAS_PROJECTION).values_list('pk', flat=True))


def projection_only_events(event_ids):
    """Of these events, the ids of those whose every service is projection, as a movie's is."""
    if not event_ids:
        return set()
    mixed = BaseEvent.objects.filter(pk__in=event_ids).filter(HAS_OTHER_SERVICE).values_list('pk', flat=True)
    return events_with_projection(event_ids) - set(mixed)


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
    event_mg = EventManager()

    person_name = models.CharField(max_length=128, null=True, blank=True, verbose_name="Contact_name")  # DEPRECATED
    contact_email = models.CharField(max_length=180, null=True, blank=True)  # DEPRECATED
    contact_addr = models.TextField(null=True, blank=True)  # DEPRECATED
    contact_phone = models.CharField(max_length=32, null=True, blank=True)  # DEPRECATED

    # Dates & Times
    datetime_setup_start = models.DateTimeField(null=True, blank=True, db_index=True)  # DEPRECATED

    # service levels
    lighting = models.ForeignKey('Lighting', on_delete=models.PROTECT, null=True, blank=True, related_name='lighting')
    sound = models.ForeignKey('Sound', on_delete=models.PROTECT, null=True, blank=True, related_name='sound')
    projection = models.ForeignKey('Projection', on_delete=models.PROTECT, null=True, blank=True, related_name='projection')

    lighting_reqs = models.TextField(null=True, blank=True)
    sound_reqs = models.TextField(null=True, blank=True)
    proj_reqs = models.TextField(null=True, blank=True)

    # Not shown on any page.
    otherservices = models.ManyToManyField('Service', blank=True)
    otherservice_reqs = models.TextField(null=True, blank=True)
    setup_location = models.ForeignKey('Location', on_delete=models.PROTECT, related_name="setuplocation", null=True, blank=True)  # DEPRECATED

    payment_amount = models.IntegerField(blank=True, null=True, default=None)

    # Crew, before EventCCInstance and Hours took over.
    crew_chief = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='crewchiefx')
    crew = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='crewx')
    # How many services the event has, stored on save so lists can filter on it in SQL.
    ccs_needed = models.PositiveIntegerField(default=0, db_index=True)

    # The contact's details, read from their account. These replace the DEPRECATED columns above.

    @property
    def person_name(self):
        return self.contact_name

    @property
    def contact_name(self):
        if self.contact:
            return str(self.contact)

    @property
    def contact_phone(self):
        if self.contact:
            return self.contact.phone

    @property
    def contact_email(self):
        if self.contact:
            return self.contact.email

    @property
    def contact_addr(self):
        if self.contact:
            return self.contact.addr

            # def clean(self):
            # if self.datetime_start > self.datetime_end:
            # raise ValidationError('You cannot start after you finish')
            # if self.datetime_setup_complete > self.datetime_start:
            # raise ValidationError('You cannot setup after you finish')
            # if self.datetime_setup_complete < datetime.datetime.now(datetime.timezone.utc):
            # raise ValidationError('Stop trying to time travel')

    def save(self, force_insert=False, force_update=False, using=None,
             update_fields=None):
        """Store ``ccs_needed`` (the number of services) before saving."""
        self.ccs_needed = self.eventcount
        if update_fields is not None:
            update_fields = {*update_fields, 'ccs_needed'}
        super(Event, self).save(force_insert=force_insert, force_update=force_update, using=using,
                                update_fields=update_fields)

    def firstorg(self):
        return self.org.first()

    def ccreport_url(self):
        return reverse("my:report", args=(self.id,))

    def usercanseeevent(self, user):
        """Old visibility check: crew, crew chiefs, and the people in charge of or associated with the client.
        Permissions now come from ``events/perms.py``."""
        if user in self.crew_chief.all():
            return True
        elif user in self.crew.all():
            return True
        else:
            eventorgs = self.return_orgs_and_associates()
            for org in eventorgs:
                if org.user_in_charge == user:
                    return True
                elif user in org.associated_users.all():
                    return True

            instances = self.ccinstances.all()
            for i in instances:
                if user == i.crew_chief:
                    return True
        return False

    def return_orgs_and_associates(self):
        """The event's clients and every client associated with them."""
        out = []
        orgs = self.org.all()
        out.extend(orgs)
        for org in orgs:
            out.extend(org.associated_orgs.all())

        return out

    @property
    def allservices(self):
        """An icon and a name for each kind of service booked, for templates."""
        foo = []
        if self.lighting:
            foo.append({"i": "bi bi-fire", "title": "lighting"})
        if self.sound:
            foo.append({"i": "bi bi-volume-up", "title": "sound"})
        if self.projection:
            foo.append({"i": "bi bi-film", "title": "projection"})
        if self.otherservices:
            foo.append({"i": "bi bi-list-task", "title": "other services"})
        return foo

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

    # Pricing. Each service has extras (by category name) and a total of base cost plus extras.
    @property
    def extras_lighting(self):
        return self.extrainstance_set.filter(extra__category__name="Lighting")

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
        return self.extrainstance_set.filter(extra__category__name="Sound")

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
        return self.extrainstance_set.filter(extra__category__name="Projection")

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
        return self.extrainstance_set.filter(extra__category__name="Misc")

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

    # Whether an attachment is tagged for each service, so a page can mark that service "attachment available".
    @property
    def attachment_for_lighting(self):
        if self.lighting:
            for a in self.attachments.all():
                if self.lighting.service_ptr in a.for_service.all():
                    return True
        return False

    @property
    def attachment_for_sound(self):
        if self.sound:
            for a in self.attachments.all():
                if self.sound.service_ptr in a.for_service.all():
                    return True
        return False

    @property
    def attachment_for_projection(self):
        if self.projection:
            for a in self.attachments.all():
                if self.projection.service_ptr in a.for_service.all():
                    return True
        return False

    @property
    def categories(self):
        return {service.category for service in self.eventservices}

    @property
    def has_projection(self):
        return self.projection is not None

    class Meta:
        verbose_name = '2012 Event'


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
    - one-off charges (``EventArbitrary``).

    ``is_sga_funded`` charges the client only for rentals and one-offs: LNL's own services come to $0. Finance's
    billing reads ``cost_total`` and its parts, so a change to any of these changes bills.
    """

    # Where the client pays from in Workday. Billing confirms these with the client for every event.
    workday_fund = models.IntegerField(null=True, blank=True, choices=(
        (810, 'Student Organization (810-FD)'),
        (110, 'Operating (110-FD)'),
        (220, 'Gift (220-FD)'),
        (250, 'Gift (250-FD)'),
        (500, 'Gift (500-FD)'),
        (210, 'Grant (210-FD)'),
        (900, 'Project (900-FD)'),
        (120, 'Designated (120-FD)'),
    ))
    worktag = models.CharField(max_length=10, null=True, blank=True)
    workday_form_comments = models.TextField(null=True, blank=True)
    workday_entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                           related_name="workdayentries", null=True, blank=True)
    entered_into_workday = models.BooleanField(
        default=False,
        help_text='Checked when the Treasurer has created an Internal Service Delivery in Workday for this event'
    )

    # Post-event survey
    send_survey = models.BooleanField(
        default=True, help_text='Check if the event contact should be emailed the post-event survey after the event'
    )
    survey_sent = models.BooleanField(default=False, help_text='The post-event survey has been sent to the client')

    # The event's booking in 25Live, the university's room scheduler.
    reference_code = models.CharField(max_length=12, null=True, blank=True,
                                      help_text="The 25Live reference code, found on the event page")
    event_id = models.IntegerField(null=True, blank=True,
                                   help_text="The 25Live event ID. If not provided, it will be generated from the reference code.")

    # With no price list, each service and extra is charged at its own base price.
    pricelist = models.ForeignKey("Pricelist", null=True, blank=True, on_delete=models.PROTECT, help_text="Which pricelist this event will be billed using.")

    uses_new_discounts = models.BooleanField(default=False, help_text="Whether or not this event uses the new discount system.")
    applied_fees = models.ManyToManyField("Fee", through='EventFee', blank=True, help_text="Which fees will be applied to this event.")
    applied_discounts = models.ManyToManyField("Discount", through='EventDiscount', blank=True, help_text="Which discounts will be applied to this event.")

    # Set when a quote is sent or the event is billed (events/pricing.py).
    prices_frozen_on = models.DateTimeField(null=True, blank=True, editable=False)
    frozen_rental_fee_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                                    editable=False)

    is_sga_funded = models.BooleanField(default=False, verbose_name="Is SGA-funded", help_text="Whether or not this event is fully funded by SGA and the client should be charged $0.")

    @property
    def has_projection(self):
        """True if a Projection service is booked."""
        return self.serviceinstance_set.filter(service__category__is_projection=True).exists()

    @property
    def eventservices(self):
        """The booked services, as ``Service`` rows."""
        return Service.objects.filter(serviceinstance__in=self.serviceinstance_set.order_by())

    @property
    def categories(self):
        """The service categories booked. A list that shows them prefetches
        ``serviceinstance_set__service__category``."""
        return {instance.service.category for instance in self.serviceinstance_set.all()}

    @property
    def eventcount(self):
        """How many service categories are booked (lighting and sound is 2, however many services each has)."""
        return self.serviceinstance_set.aggregate(Count('service__category', distinct=True))['service__category__count']

    @property
    def services_total(self):
        """The booked services at this event's prices."""
        return sum(si.cost for si in self.serviceinstance_set.all())

    @property
    def extras_total(self):
        """The extras at this event's prices, times their quantities."""
        return sum(ei.totalcost for ei in self.extrainstance_set.all())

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
        applicable_total = sum(decimal.Decimal(rental.totalcost) for rental in self.rentals.filter(rental_fee_applied=True))
        total = applicable_total * decimal.Decimal(percent) / decimal.Decimal("100")
        return total.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)

    @property
    def rentals_total(self):
        """Rentals plus the rental fee."""
        return sum(rental.totalcost for rental in self.rentals.all()) + self.rental_fee_total

    @property
    def cost_total_pre_discount(self):
        """Services, extras and one-offs, before discounts and fees. Rentals are not included."""
        return self.services_total + self.extras_total + self.oneoff_total

    def category_subtotal(self, category):
        """One category's services and extras, less its discounts and plus its fees (new discount system only)."""
        return sum(si.cost for si in self.serviceinstance_set.filter(service__category=category)) + \
               sum(ei.totalcost for ei in self.extrainstance_set.filter(extra__category=category)) - \
               sum(self.get_discount_values(category=category).values()) + \
               sum(self.get_fee_values(category=category).values())

    @property
    def discount_applied(self):
        """True when the old 15% discount applies: old discount system, and lighting and sound both booked."""
        if self.uses_new_discounts:
            return False

        categories = ['Lighting', 'Sound']
        return all(self.serviceinstance_set.filter(service__category__name=category).exists() for category in categories)

    @property
    def discount_value(self):
        """The old discount: 15% of lighting, sound, rigging and power services plus all extras, rounded down."""
        if self.discount_applied:
            category_names = ['Lighting', 'Sound', 'Rigging', 'Power']
            categories = Category.objects.filter(name__in=category_names)
            discountable_total = sum(decimal.Decimal(si.cost) for si in self.serviceinstance_set.filter(service__category__in=categories)) + self.extras_total
            discount = discountable_total * decimal.Decimal(".15")
            return discount.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)
        else:
            return decimal.Decimal("0.0")

    def _percentages_of(self, rows, category=None):
        """What each of the event's discounts or fees comes to, keyed by ``(item, percent)``, optionally for one category
        only. ``rows`` are its ``EventDiscount`` or ``EventFee`` rows. One with no percentage, or that comes to $0, is
        left out; ``pricing.problems`` is what says a percentage is missing."""
        if not self.uses_new_discounts:
            return {}
        values = {}
        for row in rows:
            percent = row.percent
            if percent is None:
                continue
            covered = row.item.categories.all()
            services = self.serviceinstance_set.filter(service__category__in=covered)
            extras = self.extrainstance_set.filter(extra__category__in=covered)
            if category:
                services, extras = services.filter(service__category=category), extras.filter(extra__category=category)
            total = sum(decimal.Decimal(line.cost) for line in services) \
                + sum(decimal.Decimal(line.totalcost) for line in extras)
            if total:
                amount = total * decimal.Decimal(percent) / decimal.Decimal("100")
                values[(row.item, percent)] = amount.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)
        return values

    def get_discount_values(self, category=None):
        """Each applied discount's amount, keyed by ``(discount, percent)``. Empty under the old discount system."""
        return self._percentages_of(self.discount_rows.select_related('discount'), category)
    discount_values = property(get_discount_values)

    def get_fee_values(self, category=None):
        """Each applied fee's amount, keyed by ``(fee, percent)``."""
        return self._percentages_of(self.fee_rows.select_related('fee'), category)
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

        An SGA-funded event pays only for rentals (without the fee) and one-offs. On the old discount system rentals
        and their fee were never in the total, so it pays only for one-offs.
        """
        if not self.is_sga_funded:
            return self.cost_total_pre_sga
        total = self.cost_total_pre_sga - self.lnl_services_subtotal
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

    @property
    def allservices(self):
        """An icon and a name for each kind of service booked, for templates."""
        icons = {'Lighting': 'bi bi-fire', 'Sound': 'bi bi-volume-up'}
        return [{'i': 'bi bi-film' if category.is_projection else icons.get(category.name, 'bi bi-list-task'),
                 'title': category.name.lower()}
                for category in sorted(self.categories, key=lambda c: (c.order, c.name))]

    class Meta:
        verbose_name = '2019 Event'


class StatusChange(models.Model):
    """One change of an event's status: who, when, from what, to what, and why. ``events.workflow.move`` writes them, and
    Reopen and Unreview read them to know what to go back to. ``by`` is empty for a scheduled job. ``from_state`` is
    empty on the entry the migration to statuses gave each event."""
    CLIENT, LNL = 'client', 'lnl'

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

    def __str__(self):
        return '%s: %s to %s' % (self.event, self.get_from_state_display() or 'nothing', self.get_to_state_display())


class Building(models.Model):
    """A campus building. Groups locations in pickers."""

    name = models.CharField(max_length=128)
    shortname = models.CharField(max_length=4)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']


class Location(models.Model):
    """A room or space where an event, a setup or a meeting happens.

    The flags decide which pickers offer it: ``show_in_wo_form`` for event locations, ``setup_only`` for places used
    only to set up, ``available_for_meetings`` for meetings, and ``holds_equipment`` for where gear is kept.
    """
    name = models.CharField(max_length=64)
    setup_only = models.BooleanField(default=False)
    show_in_wo_form = models.BooleanField(default=True, verbose_name="Event Location")
    available_for_meetings = models.BooleanField(default=False)
    holds_equipment = models.BooleanField(default=False)

    building = models.ForeignKey(Building, on_delete=models.CASCADE)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['building', 'name']


class LocationRole(models.Model):
    """What a place is to an event: the main one, the rain one, an alternate, load-in or storage. Edited in the admin.
    Code reads ``purpose``, never the name."""
    class Purpose(models.TextChoices):
        MAIN = 'main', 'Where the event happens'
        RAIN = 'rain', 'Where it moves when the rain plan is called'

    name = models.CharField(max_length=32, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    purpose = models.CharField(max_length=8, choices=Purpose.choices, blank=True,
                               help_text="What the site itself does with it, if anything.")

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


@reversion.register()
class EventLocation(models.Model):
    """Another place an event uses, and what for. ``BaseEvent.location`` is always where the event is now: calling the rain
    plan (``events/places.py``) moves it there, and ``active`` says which of the main and rain places that is."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='places')
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='event_places')
    role = models.ForeignKey(LocationRole, on_delete=models.PROTECT, related_name='+')
    active = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['role__order', 'pk']

    def __str__(self):
        return '%s: %s' % (self.role, self.location)


class EventFee(models.Model):
    """A fee on an event, with its percentage once the event's prices are frozen."""
    event = models.ForeignKey(Event2019, on_delete=models.CASCADE, db_column='event2019_id', related_name='fee_rows')
    fee = models.ForeignKey('Fee', on_delete=models.CASCADE)
    frozen_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)

    class Meta:
        db_table = 'events_event2019_applied_fees'
        unique_together = ('event', 'fee')

    def __str__(self):
        return '%s on %s' % (self.fee, self.event)

    @property
    def item(self):
        return self.fee

    @property
    def percent(self):
        """The percentage that applies: the frozen one, else the event's price list's, else None."""
        return self.frozen_percent if self.frozen_percent is not None else FeePrice.objects.filter(
            fee=self.fee_id, pricelist=self.event.pricelist_id).values_list('percent', flat=True).first()


class EventDiscount(models.Model):
    """A discount on an event, with its percentage once the event's prices are frozen. ``automatic`` ones came from what
    is booked, and go when it no longer earns them (``pricing.apply_automatic_discounts``)."""
    event = models.ForeignKey(Event2019, on_delete=models.CASCADE, db_column='event2019_id',
                              related_name='discount_rows')
    discount = models.ForeignKey('Discount', on_delete=models.CASCADE)
    frozen_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)
    automatic = models.BooleanField(default=False, editable=False)

    class Meta:
        db_table = 'events_event2019_applied_discounts'
        unique_together = ('event', 'discount')

    def __str__(self):
        return '%s on %s' % (self.discount, self.event)

    @property
    def item(self):
        return self.discount

    @property
    def percent(self):
        """The percentage that applies: the frozen one, else the event's price list's, else None."""
        return self.frozen_percent if self.frozen_percent is not None else DiscountPrice.objects.filter(
            discount=self.discount_id, pricelist=self.event.pricelist_id).values_list('percent', flat=True).first()


@reversion.register()
class ExtraInstance(models.Model):
    """An extra booked on an event, with how many. On a 2019 event whose prices are frozen it keeps its own price."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE)
    extra = models.ForeignKey('Extra', on_delete=models.PROTECT)
    quant = models.PositiveIntegerField()
    order = models.PositiveIntegerField(default=0, editable=False)
    frozen_unit_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)

    class Meta:
        ordering = ['order', 'pk']

    def save(self, *args, **kwargs):
        """Changing the extra or how many reads its price again."""
        if self.pk and self.frozen_unit_price is not None and not ExtraInstance.objects.filter(
                pk=self.pk, extra=self.extra_id, quant=self.quant).exists():
            self.frozen_unit_price = None
        super().save(*args, **kwargs)

    @property
    def totalcost(self):
        """Price times quantity."""
        return self.quant * self.cost

    @property
    def cost(self):
        """The price for one: the frozen price, else the event's price list's, else the extra's own."""
        if self.frozen_unit_price is not None:
            return self.frozen_unit_price
        if isinstance(self.event, Event2019) and self.event.pricelist and ExtraPrice.objects.filter(extra=self.extra, pricelist=self.event.pricelist).exists():
            return ExtraPrice.objects.get(extra=self.extra, pricelist=self.event.pricelist).cost
        return self.extra.cost

    def __str__(self):
        return "%s ($%s)" % (self.extra.name, self.cost)


class Extra(models.Model):
    """Something a client can add to a service at a price, for example a mirror ball or an extra microphone.

    ``disappear`` hides a retired extra from forms instead of showing it disabled. ``checkbox`` asks yes or no
    instead of a quantity.
    """
    name = models.CharField(max_length=64)
    cost = models.DecimalField(max_digits=8, decimal_places=2)
    desc = models.TextField()
    services = models.ManyToManyField('Service')
    category = models.ForeignKey('Category', on_delete=models.PROTECT)
    disappear = models.BooleanField(default=False, help_text="Disappear this extra instead of disable")
    checkbox = models.BooleanField(default=False, help_text="Use a checkbox instead of an integer entry")

    def __str__(self):
        return self.name

    @property
    def formfield(self):
        """The form field to ask for this extra with (a tuple of one field)."""
        if self.checkbox:
            return forms.BooleanField(),
        else:
            return forms.IntegerField(min_value=0, ),


class Vendor(models.Model):
    """A company LNL hires gear or gets film rights from. Edited in the admin."""
    name = models.CharField(max_length=64, unique=True)
    notes = models.TextField(blank=True, help_text="Who to call, account numbers, what they're good for.")
    active = models.BooleanField(default=True, help_text="Untick to stop offering it. Rentals already from it keep it.")

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Rental(models.Model):
    """Gear LNL hires from outside for an event and passes on to the client. ``rental_fee_applied`` adds the price
    list's rental fee to it."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="rentals")
    name = models.CharField(max_length=64)
    cost = models.DecimalField(max_digits=8, decimal_places=2)
    quantity = models.PositiveSmallIntegerField(default=1)
    rental_fee_applied = models.BooleanField(default=True)
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, null=True, blank=True, related_name='rentals')

    @property
    def totalcost(self):
        return self.cost * self.quantity

    def __str__(self):
        return f'{self.name} rental for {self.event}'


class Category(models.Model):
    """A kind of service: Lighting, Sound, Projection, Rigging, Power, Misc.

    Code looks some of these up by name (the old discount, the service icons, crew chief and hours rows), so renaming
    one in the admin changes prices and pages.
    """
    name = models.CharField(max_length=16)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists of categories. "
                                                                    "Lowest first.")
    required_for_activation = models.BooleanField(
        default=False, help_text="Someone needs hours on at least one event in this category, in the term, to be "
                                 "suggested for activation.")
    is_projection = models.BooleanField(
        default=False, help_text="Services here are film projection: their events carry the purple mark, and the Head "
                                 "Projectionist hears about changes to them.")

    class Meta:
        ordering = ['order', 'name']
        verbose_name_plural = 'categories'

    def __str__(self):
        return self.name


class Service(models.Model):
    """Something LNL charges for, at a level: for example lighting, level 2.

    ``base_cost`` is the price when the event has no price list, or its list has no price for this service.
    ``shortname`` is an old code (L2, S1) that nothing shows any more.
    """
    shortname = models.CharField(max_length=2)
    longname = models.CharField(max_length=64)
    base_cost = models.DecimalField(max_digits=8, decimal_places=2)
    addtl_cost = models.DecimalField(max_digits=8, decimal_places=2)
    category = models.ForeignKey('Category', models.PROTECT)

    # What the service includes, shown to clients when they choose services.
    help_desc = models.TextField("What it includes", null=True, blank=True, help_text="For clients, in plain words.")

    # Which event models can book it.
    enabled_event2012 = models.BooleanField(default=False, verbose_name='Enabled for 2012 Events')
    enabled_event2019 = models.BooleanField(default=True, verbose_name='Enabled for 2019 Events')

    def __str__(self):
        return self.longname


class ServicePrompt(models.Model):
    """A question to ask whoever books a service, such as "How many microphones?". Edited on the service in the admin."""
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='prompts')
    question = models.CharField(max_length=128)
    order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True, help_text="Untick to stop asking. Answers already given stay.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.question


class Fee(models.Model):
    """A percentage added to some categories' services and extras, for example a short-notice fee. Its percentage
    comes from the price list (``FeePrice``). New discount system only."""
    name = models.CharField(max_length=64)
    categories = models.ManyToManyField(Category, help_text="Which categories of services this fee will apply to")

    def __str__(self):
        return self.name


class Discount(models.Model):
    """A percentage taken off some categories' services and extras. Its percentage comes from the price list
    (``DiscountPrice``). When an event on the new system is saved with every one of ``required_categories``
    booked, the discount is added to it, and it goes again when they no longer are
    (``events.pricing.apply_automatic_discounts``)."""
    name = models.CharField(max_length=64)
    categories = models.ManyToManyField(Category, related_name="possible_discounts", help_text="Which categories this discount applies to")
    required_categories = models.ManyToManyField(Category, blank=True, related_name="discounts_that_require_this_category", help_text="Which categories must exist in an event for this discount to automatically apply")

    def __str__(self):
        return self.name


class Pricelist(models.Model):
    """A set of prices for services, extras, fees and discounts, chosen per event.

    Only one list is the default (``is_default_pricelist``); saving a new default turns the old one off.
    """
    name = models.CharField(max_length=20)
    services = models.ManyToManyField(Service, through="ServicePrice", related_name="pricelists")
    fees = models.ManyToManyField(Fee, through="FeePrice", related_name="pricelists")
    discounts = models.ManyToManyField(Discount, through="DiscountPrice", related_name="pricelists")
    extras = models.ManyToManyField(Extra, through="ExtraPrice", related_name="pricelists")
    rental_fee_percentage = models.DecimalField(default=15, max_digits=8, decimal_places=2)
    is_default_pricelist = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        """Save, and if this list is the default, turn the default off on every other list first."""
        if self.is_default_pricelist:
            with transaction.atomic():
                Pricelist.objects.filter(is_default_pricelist=True).update(is_default_pricelist=False)
                return super(Pricelist, self).save(*args, **kwargs)
        else:
            return super(Pricelist, self).save(*args, **kwargs)

    def __str__(self):
        return self.name


class ServicePrice(models.Model):
    """A service's price on one price list."""
    service = models.ForeignKey("Service", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    cost = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["service", "pricelist"], name="unique_service_pricelist"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.service}'


class ExtraPrice(models.Model):
    """An extra's price on one price list."""
    extra = models.ForeignKey("Extra", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    cost = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["extra", "pricelist"], name="unique_extra_pricelist"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.extra}'


class FeePrice(models.Model):
    """A fee's percentage on one price list."""
    fee = models.ForeignKey("Fee", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    percent = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["fee", "pricelist"], name="unique_service_fee"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.fee}'


class DiscountPrice(models.Model):
    """A discount's percentage on one price list."""
    discount = models.ForeignKey("Discount", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    percent = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["discount", "pricelist"], name="unique_service_discount"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.discount}'


class Lighting(Service):
    """A 2012 lighting level. 2019 events book any ``Service`` instead."""


class Sound(Service):
    """A 2012 sound level. 2019 events book any ``Service`` instead."""


class Projection(Service):
    """A 2012 projection level. 2019 events book any ``Service`` instead."""


class ServiceInstance(models.Model):
    """A service booked on a 2019 event: the client's answers to the service's questions (``ServiceAnswer``), and
    anything else they asked for (``detail``). Once the event's prices are frozen it keeps its own."""
    service = models.ForeignKey('Service', on_delete=models.PROTECT)
    event = models.ForeignKey('BaseEvent', on_delete=models.CASCADE)
    detail = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0, editable=False)
    frozen_unit_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)

    class Meta:
        ordering = ['order', 'pk']

    def save(self, *args, **kwargs):
        """Changing the service reads its price again."""
        if self.pk and self.frozen_unit_price is not None and not ServiceInstance.objects.filter(
                pk=self.pk, service=self.service_id).exists():
            self.frozen_unit_price = None
        super().save(*args, **kwargs)

    @property
    def cost(self):
        """The frozen price, else the event's price list's, else the service's base cost."""
        if self.frozen_unit_price is not None:
            return self.frozen_unit_price
        if isinstance(self.event, Event2019) and self.event.pricelist and ServicePrice.objects.filter(service=self.service, pricelist=self.event.pricelist).exists():
            return ServicePrice.objects.get(service=self.service, pricelist=self.event.pricelist).cost
        return self.service.base_cost

    def __str__(self):
        return '{} for {}'.format(str(self.service), str(self.event))


class ServiceAnswer(models.Model):
    """What the client said to one of a booked service's questions."""
    line = models.ForeignKey(ServiceInstance, on_delete=models.CASCADE, related_name='answers')
    prompt = models.ForeignKey(ServicePrompt, on_delete=models.PROTECT, related_name='answers')
    text = models.CharField(max_length=255)

    class Meta:
        ordering = ['prompt__order', 'prompt']
        unique_together = ('line', 'prompt')

    def __str__(self):
        return '%s: %s' % (self.prompt, self.text)


def document_file_name(instance, filename):
    """Where a sent document is stored: a name nobody can guess."""
    return 'eventdocuments/' + random_file_name(filename)


class Document(models.Model):
    """An estimate, quote or invoice as it was sent, for an event or a whole group. Never changes once made: a revision
    is a new version, and the latest of its kind is the one that counts. ``events/documents.py`` makes them."""
    class Kind(models.TextChoices):
        ESTIMATE = 'estimate', 'Estimate'
        QUOTE = 'quote', 'Quote'
        INVOICE = 'invoice', 'Invoice'

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='documents')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='documents')
    kind = models.CharField(max_length=8, choices=Kind.choices)
    version = models.PositiveIntegerField()
    total = models.DecimalField(max_digits=10, decimal_places=2)
    file = PrivateFileField(upload_to=document_file_name)
    sent_on = models.DateTimeField(default=timezone.now)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                related_name='+')
    sent_to = models.TextField(blank=True, help_text="The addresses it was emailed to. Empty if it was handed over.")

    # When the client said yes to a quote, and who recorded it.
    accepted_on = models.DateTimeField(null=True, blank=True)
    accepted_by = models.CharField(max_length=128, blank=True, help_text="Who said yes for the client.")
    accepted_note = models.CharField(max_length=255, blank=True)
    accepted_recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                             related_name='+')

    class Meta:
        ordering = ['-sent_on', '-pk']

    def __str__(self):
        return '%s %d for %s' % (self.get_kind_display(), self.version, self.about)

    @property
    def about(self):
        """The event or group it is for."""
        return self.event or self.group

    @property
    def is_latest(self):
        return not Document.objects.filter(event=self.event_id, group=self.group_id, kind=self.kind,
                                           version__gt=self.version).exists()

    def private_file_url(self):
        return reverse('events:document', args=[self.pk])


delete_files_with_rows(Document, 'file')


class Quote(models.Model):
    """A quote or invoice from before ``Document``, kept as HTML. Only read; nothing makes new ones."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="quotes")
    date_generated = models.DateTimeField(default=timezone.now)
    html = models.TextField()
    is_invoice = models.BooleanField(default=False)

    def __str__(self):
        return f'Quote for {self.event}'

    class Meta:
        ordering = ("-date_generated",)


class CCReport(models.Model):
    """A crew chief's report on an event, or on a whole group (then ``event`` is empty). ``events/reports.py`` says who owes
    one. While it is a ``draft`` only its author sees it and it counts as not written. It never locks.
    """
    icon = 'chat'
    crew_chief = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True)
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True)
    draft = models.BooleanField(default=False)
    report = models.TextField(validators=[MinLengthValidator(20)])
    created_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)
    for_service_cat = models.ManyToManyField(Category, verbose_name="Services", blank=True)

    def __str__(self):
        return u'%s - %s' % (self.about, self.crew_chief)

    def clean(self):
        if (self.event is None) == (self.group is None):
            raise ValidationError('A report is for an event or for a group.')

    @property
    def about(self):
        """The event or group it is for."""
        return self.event or self.group

    @property
    def pretty_cat_list(self):
        """The report's service categories, comma-separated."""
        return ", ".join([x.name for x in self.for_service_cat.all()])


class CrewNote(models.Model):
    """Something a crew member wants remembered about an event: what broke, what to bring next time. Never required."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='crew_notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='crew_notes')
    text = models.TextField()
    written_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['written_on']

    def __str__(self):
        return '%s on %s' % (self.author, self.event)


class Organization(models.Model):
    """A client: a student group, department or person LNL works for. Pages call it a client; the code says
    organization (or org).

    ``user_in_charge`` owns it and ``associated_users`` can act for it. ``workday_fund`` and ``worktag`` are where
    it pays from; finance's billing confirms them with the client for every event. ``personal`` marks a client that
    is one person rather than a group, and ``delinquent`` one that owes LNL money (approving its events warns).
    ``locked`` makes the name and owner read-only on the client form.
    """
    icon = 'mortarboard'
    name = models.CharField(max_length=128, unique=True)
    shortname = models.CharField(max_length=8, null=True, blank=True)
    email = models.EmailField(null=True, blank=True, verbose_name="normal_email_unused")
    exec_email = models.EmailField(null=True, verbose_name="Email")

    email_exec = models.BooleanField(default=True)
    email_normal = models.BooleanField(default=False)
    address = models.TextField(null=True, blank=True)
    phone = models.CharField(max_length=32)

    workday_fund = models.IntegerField(null=True, blank=True, choices=(
        (810, 'Student Organization (810-FD)'),
        (110, 'Operating (110-FD)'),
        (220, 'Gift (220-FD)'),
        (250, 'Gift (250-FD)'),
        (500, 'Gift (500-FD)'),
        (210, 'Grant (210-FD)'),
        (900, 'Project (900-FD)'),
        (120, 'Designated (120-FD)'),
    ))
    worktag = models.CharField(max_length=10, null=True, blank=True)

    user_in_charge = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='orgowner')
    associated_users = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='orgusers')

    associated_orgs = models.ManyToManyField("self", blank=True, verbose_name="Associated Clients")

    notes = models.TextField(null=True, blank=True)
    personal = models.BooleanField(default=False)
    delinquent = models.BooleanField(default=False)

    last_updated = models.DateTimeField(auto_now=True)
    archived = models.BooleanField(default=False)

    locked = models.BooleanField(default=False, blank=True)

    def __str__(self):
        return self.name

    @property
    def eventcount(self):
        """How many events list this client."""
        return self.events.count()

    @property
    def retname(self):
        """The short name if there is one, otherwise the full name."""
        return self.shortname or self.name

    def get_absolute_url(self):
        return reverse('orgs:detail', args=[self.id])

    class Meta:
        ordering = ['name']
        verbose_name = "Client"
        verbose_name_plural = "Clients"
        permissions = (('view_org', 'See an Organization\'s basic properties'),
                       ('list_org_events', 'View an Org\'s non-hidden events'),
                       ('list_org_hidden_events', 'View an Org\'s hidden events'),
                       ('edit_org', 'Edit an Org\'s name and description'),
                       ('show_org_billing', 'See an Org\'s account and billing info'),
                       ('edit_org_billing', 'Modify an Org\'s account and billing info'),
                       ('list_org_members', 'View who is in an Org'),
                       ('edit_org_members', 'Edit who is in an Org'),
                       ('create_org_event', 'Create an event in an Org\'s name'),
                       ('view_verifications', 'Show proofs of Org account ownership'),
                       ('create_verifications', 'Create proofs of Org account ownership'),
                       ('transfer_org_ownership', 'Give an Org a new owner'),
                       ('add_org', 'Create an Organization'),
                       ('deprecate_org', 'Mark an Organization as defunct'),
                       ('view_org_notes', 'View internal notes for an org'))


class OrganizationTransfer(models.Model):
    """A request to hand a client to a new owner. The new owner accepts it from an emailed link (``uuid``) before
    ``expiry``."""
    initiator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="xfer_initiated")
    new_user_in_charge = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="xfer_new")
    old_user_in_charge = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="xfer_old")
    org = models.ForeignKey(Organization, on_delete=models.CASCADE)
    uuid = models.UUIDField()  # the ID in the emailed link
    created = models.DateTimeField(auto_now=True)
    completed_on = models.DateTimeField(null=True, blank=True)
    expiry = models.DateTimeField(null=True, blank=True)
    completed = models.BooleanField(default=False)

    @property
    def is_expired(self):
        """True once the transfer is done or its link has run out."""
        if self.completed:
            return True
        elif datetime.datetime.now(datetime.timezone.utc) > self.expiry:
            return True
        return False


class OrgBillingVerificationEvent(models.Model):
    """A note that someone checked a client's billing details (fund and worktag) on a date."""
    org = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="verifications")
    date = models.DateField()
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    related_name="verification_events")
    note = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ['-date', '-id']
        get_latest_by = 'id'


class Hours(models.Model):
    """The hours one person worked on an event in one category, or in none ("General"). One row per person, event and
    category (or service, on older rows), which ``events.crew.file_hours`` and the hours form see to."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="hours")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, null=True, blank=True, related_name='hours')
    service = models.ForeignKey('Service', on_delete=models.PROTECT, related_name="hours", null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hours")
    hours = models.DecimalField(null=True, max_digits=7, decimal_places=2, blank=True)
    position = models.ForeignKey('Position', on_delete=models.SET_NULL, null=True, blank=True, related_name='hours',
                                 editable=False)
    typed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='+', editable=False,
                                 help_text="Who typed them, when they didn't come from the person's own check-out.")

    def __str__(self):
        return u'%s (%s)' % (self.event, self.user)

    class Meta:
        unique_together = ('event', 'user', 'service')
        ordering = ('event',)


class CrewRole(models.Model):
    """What someone can be on an event: crew chief, LD, A1, rigger. Edited in the admin. Code reads the boxes, never a
    role's name. A lead is in charge of the event: they assign positions, get the lead notices and owe a report."""
    name = models.CharField(max_length=48, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name='crew_roles',
                                 help_text="What their hours count as, and whose files and notes they can edit.")
    is_lead = models.BooleanField(default=False, help_text="In charge of the event, like a crew chief.")
    requires_active = models.BooleanField(default=False, help_text="Giving it to someone who isn't an active member "
                                                                   "asks for a reason.")
    required_training = models.ForeignKey(
        'members.TrainingType', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        help_text="Giving it to someone without this training asks for a reason.")
    active = models.BooleanField(default=True, help_text="Offered for new positions. Untick a role instead of "
                                                         "deleting it, so past events keep it.")

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    @classmethod
    def default_lead(cls):
        return cls.objects.filter(is_lead=True, active=True).first() or cls.objects.filter(is_lead=True).first()


@reversion.register()
class Position(models.Model):
    """One job on an event, and who has it, or nobody while it is open (``events/crew.py``). On a group instead of an
    event, it is copied onto each of the group's events, and ``from_group`` is what it was copied from."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='positions')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='positions')
    role = models.ForeignKey(CrewRole, on_delete=models.PROTECT, related_name='positions')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                               related_name='positions')
    note = models.CharField(max_length=128, blank=True, help_text="For a one-off job, or to tell two apart.")
    call_time = models.DateTimeField(null=True, blank=True, help_text="When to arrive. Hours don't depend on it.")
    occurrences = models.ManyToManyField('EventOccurrence', blank=True, related_name='positions',
                                         help_text="The parts of the event they are called for. None means all of it.")
    override_reason = models.CharField(max_length=255, blank=True,
                                       help_text="Why this person, when the role asks for someone else.")
    from_group = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
                                   related_name='copies')

    class Meta:
        ordering = ['role__order', 'pk']

    def __str__(self):
        return '%s%s: %s' % (self.role, ' (%s)' % self.note if self.note else '', self.person or 'open')

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self._sync_chief()

    def _sync_chief(self):
        """Keep the event's old crew chief rows in step with its leads. Most of the site still reads those."""
        if self.event_id is None:
            return
        chief = EventCCInstance.objects.filter(position=self).first()
        wanted = self.role.is_lead and self.person_id is not None
        if chief is not None and (not wanted or chief.crew_chief_id != self.person_id):
            EventCCInstance.objects.filter(pk=chief.pk).delete()
            chief = None
        if wanted and chief is None:
            category = self.role.category or next(
                iter(sorted(self.event.categories, key=lambda c: (c.order, c.name))), None) or Category.objects.first()
            if category is not None:
                EventCCInstance.objects.create(event=self.event, crew_chief=self.person, category=category,
                                               position=self)


class CrewSignup(models.Model):
    """Someone who said they are coming to crew an event, so its leads know who to expect. Not binding."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='signups')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='crew_signups')
    occurrences = models.ManyToManyField('EventOccurrence', blank=True, related_name='signups')
    note = models.CharField(max_length=128, blank=True)
    signed_up_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['signed_up_on']
        constraints = [models.UniqueConstraint(fields=['event', 'person'], name='one_signup_per_person_and_event')]

    def __str__(self):
        return '%s for %s' % (self.person, self.event)


class EventCCInstance(models.Model):
    """One crew chief on an event: the row each lead ``Position`` had before positions. It follows the position until every
    reader has moved, and code that still makes one gets a position with it.

    Old ones also have a category or service each, and where and when that chief's setup started.
    """
    position = models.OneToOneField(Position, on_delete=models.CASCADE, null=True, blank=True, editable=False,
                                    related_name='chief')
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='ccinstances')
    crew_chief = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ccinstances')

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='ccinstances')
    service = models.ForeignKey(Service, on_delete=models.PROTECT, null=True, related_name='ccinstances')
    # Optional, and empty on most new events: setup is planned as an occurrence named "Setup".
    setup_location = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='ccinstances')
    setup_start = models.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.position_id is None and CrewRole.default_lead() is not None:
            position = Position(event=self.event, role=CrewRole.default_lead(), person=self.crew_chief,
                                note=self.category.name)
            super(Position, position).save()  # not its own save, which would make a second chief
            self.position = position
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        position = self.position
        gone = super().delete(*args, **kwargs)
        if position is not None:
            Position.objects.filter(pk=position.pk).delete()
        return gone

    # Calendar entry for the setup (see BaseEvent's cal_* methods).
    def cal_name(self):
        """Title on calendars: the event, the category and "Setup"."""
        return self.event.event_name + ' ' + self.category.name + ' Setup'

    def cal_desc(self):
        """Calendar description: the clients, the chief and the event's description."""
        desc = ''
        desc += 'Requested by '
        orgs = self.event.org.all()
        for org in orgs:
            desc += org.name + ', '
        desc = desc[:-2] + '.\n'  # replaces the last ", " with a full stop
        desc += 'Crew Chief: ' + self.crew_chief.get_full_name() + '\n'
        if self.event.description:
            desc += self.event.description + '\n'
        return desc

    def cal_location(self):
        """Where the setup happens."""
        return (self.setup_location or self.event.location).name

    def cal_start(self):
        """When the setup starts."""
        return self.setup_start

    def cal_end(self):
        """When setup must be done, or the event's start if that isn't set."""
        return self.event.datetime_setup_complete or self.event.datetime_start

    def cal_link(self):
        """Link to the event's page."""
        return get_host() + reverse('events:detail', args=[self.event.id])

    def cal_guid(self):
        """Calendar ID for the setup entry."""
        return 'setup' + str(self.id) + '@lnldb'

    class Meta:
        ordering = ('-event__datetime_start',)


class ReportReminder(models.Model):
    """A log of the reminders about reports and hours, for an event or a group. The email is built from this row."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True,
                              related_name="ccreportreminders")
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    crew_chief = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ccreportreminders")
    sent = models.DateTimeField(auto_now_add=True)


def attachment_file_name(instance, filename):
    """Where an attachment is stored: ``eventuploads/<event id>/<random name>``. The name it was uploaded under is
    kept in ``original_name``."""
    return '/'.join(['eventuploads', str(instance.event.id), random_file_name(filename)])


class EventAttachment(models.Model):
    """A file on an event, such as a rider, floor plan or audio track, optionally tagged with the services it is
    for. ``externally_uploaded`` marks files the client uploaded from their own workorders page.

    The file is private: ``events:attachment`` sends it, to those who can see the event."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="attachments")
    for_service = models.ManyToManyField(Service, blank=True, related_name="attachments")
    attachment = PrivateFileField(upload_to=attachment_file_name)
    original_name = models.CharField(max_length=255, blank=True, default="", editable=False,
                                     help_text="The file's name when it was uploaded. Empty on older files, which are "
                                               "stored under that name.")
    note = models.TextField(null=True, blank=True, default="")
    externally_uploaded = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        """Remember a new file's name before it is stored under a random one."""
        if self.attachment and not self.attachment._committed:
            self.original_name = os.path.basename(self.attachment.name)[:255]
        super().save(*args, **kwargs)

    @property
    def file_name(self):
        """The name people know the file by."""
        return self.original_name or os.path.basename(self.attachment.name)

    def private_file_url(self):
        return reverse('events:attachment', args=[self.event_id, self.pk])


delete_files_with_rows(EventAttachment, 'attachment')


@reversion.register()
class EventArbitrary(models.Model):
    """A one-off charge on an event, with a name, unit price and quantity. A negative price is a credit.

    Finance calls these one-offs. An SGA-funded event still pays them.
    """
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="arbitraryfees")
    key_name = models.CharField(max_length=64)
    key_value = models.DecimalField(max_digits=8, decimal_places=2)
    key_quantity = models.PositiveSmallIntegerField(default=1)

    @property
    def totalcost(self):
        """Unit price times quantity."""
        return self.key_value * self.key_quantity

    @property
    def negative(self):
        """True for a credit (or a $0 line)."""
        if self.totalcost > 0:
            return False
        return True

    @property
    def abs_cost(self):
        """The total without its sign, for showing credits."""
        return abs(self.totalcost)


class EventOccurrence(models.Model):
    """One part of an event that has several, such as a rehearsal or a second night, with its own times and its own
    calendar entry (unless ``display_on_cal`` is off)."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='occurrences')
    name = models.CharField(max_length=64)
    start = models.DateTimeField()
    end = models.DateTimeField()
    location = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                 help_text="Only if it isn't where the event is.")
    display_on_cal = models.BooleanField(default=True)

    # Calendar entry for this part (see BaseEvent's cal_* methods).
    def cal_name(self):
        """Title on calendars: the part's name and the event's."""
        return f'{self.name} for {self.event.event_name}'

    def cal_desc(self):
        """The event's calendar description."""
        return self.event.cal_desc()

    def cal_location(self):
        """Its own location, or the event's."""
        return self.location or self.event.location

    def cal_start(self):
        """When this part starts."""
        return self.start

    def cal_end(self):
        """When this part ends."""
        return self.end

    def cal_link(self):
        """Link to the event's page."""
        return get_host() + reverse('events:detail', args=[self.event.id])

    def cal_guid(self):
        """Calendar ID for this part."""
        return 'eventoccurrence' + str(self.id) + '@lnldb'

    def __str__(self):
        return f'{self.name} for {self.event.event_name}'

    class Meta:
        ordering = ('start',)


class SurveyQuestion(models.Model):
    """One question on the post-event survey (``events/surveys.py``), edited in the admin.

    Once someone has answered a question its wording is fixed, so old answers keep meaning what they did: untick it and
    add a new one instead."""
    class Type(models.TextChoices):
        RATING = 'rating', 'Rating, Poor to Excellent'
        AGREEMENT = 'agreement', 'Agreement, Strongly disagree to Strongly agree'
        CHOICE = 'choice', 'Pick one from a list'
        TEXT = 'text', 'Written answer'

    class Area(models.TextChoices):
        VP = 'vp', 'VP'
        CREW = 'crew', 'Crew'
        PRICELIST = 'pricelist', 'Price list'
        OVERALL = 'overall', 'LNL'

    text = models.CharField(max_length=255)
    short_label = models.CharField(max_length=40, help_text="What the dashboard's charts call it.")
    type = models.CharField(max_length=10, choices=Type.choices)
    choices = models.TextField(blank=True, help_text="For a list to pick from: one choice on each line.")
    area = models.CharField(max_length=10, choices=Area.choices, blank=True,
                            help_text="Which of the dashboard's scores a rating counts towards.")
    category = models.ForeignKey('Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                 help_text="Only asked when the event has this kind of service.")
    skip_if_free = models.BooleanField(default=False, help_text="Not asked when the client pays nothing.")
    active = models.BooleanField(default=True, help_text="Asked from now on. Untick to retire a question.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")
    old_field = models.CharField(max_length=40, blank=True, editable=False,
                                 help_text="The PostEventSurvey column with the earlier answers to this question.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.text

    @property
    def is_rating(self):
        return self.type in (self.Type.RATING, self.Type.AGREEMENT)

    @property
    def options(self):
        """The answers offered, as a form field wants them."""
        if self.type == self.Type.RATING:
            return EXCELLENCE_CHOICES
        if self.type == self.Type.AGREEMENT:
            return AGREEMENT_CHOICES
        return [(line.strip(), line.strip()) for line in self.choices.splitlines() if line.strip()]

    def clean(self):
        if self.type == self.Type.CHOICE and len(self.options) < 2:
            raise ValidationError({'choices': "List at least two choices, one on each line."})
        if self.area and not self.is_rating:
            raise ValidationError({'area': "Only a rating can count towards a score."})


class SurveyResponse(models.Model):
    """One person's answers about one event."""
    event = models.ForeignKey(BaseEvent, on_delete=models.PROTECT, related_name='survey_responses')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='survey_responses')
    submitted_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['event', 'person']
        constraints = [models.UniqueConstraint(fields=['event', 'person'], name='one_survey_per_person_and_event')]

    def __str__(self):
        return '%s by %s' % (self.event, self.person)


class SurveyAnswer(models.Model):
    """One answer. A rating is in ``score``, where -1 is "Not applicable"; anything else is in ``text``."""
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(SurveyQuestion, on_delete=models.PROTECT, related_name='answers')
    score = models.SmallIntegerField(null=True, blank=True)
    text = models.TextField(blank=True)

    class Meta:
        ordering = ['question__order', 'pk']

    def __str__(self):
        return '%s: %s' % (self.question, self.text if self.score is None else self.score)


class PostEventSurvey(models.Model):
    """Answers to the post-event survey from before its questions were rows. Only read now, by ``events/surveys.py``; new
    answers are ``SurveyResponse`` and ``SurveyAnswer``."""
    event = models.ForeignKey(BaseEvent, on_delete=models.PROTECT, related_name="surveys")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='surveys')

    # Rating questions (Poor to Excellent).
    services_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES,
        verbose_name='Please rate the overall quality of the services Lens and Lights provided.'
    )
    lighting_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How satisfied were you with the lighting?'
    )
    sound_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How satisfied were you with the sound system?'
    )
    work_order_method = models.IntegerField(choices=(
        (None, 'Please select...'),
        (1, 'Via the website at lnl.wpi.edu/workorder'),
        (2, 'Emailed lnl@wpi.edu'),
        (3, 'Emailed an LNL representative directly'),
        (4, 'By phone'),
        (5, 'In person'),
        (0, 'Other'),
        (-1, 'I don\'t know')
    ), verbose_name='How did you submit the workorder?')
    work_order_experience = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How would you rate your overall experience using the workorder tool?',
        null=True, blank=True, default=-1
    )
    work_order_ease = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How would you rate the workorder tool\'s clarity and ease of use?',
        null=True, blank=True, default=-1
    )
    work_order_comments = models.TextField(
        blank=True,
        verbose_name="Please provide any additional comments you may have regarding your experience with the workorder "
                     "tool. Is there anything you would like to see us improve?"
    )

    # Agreement questions (Strongly disagree to Strongly agree).
    communication_responsiveness = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='Lens and Lights was responsive to my communications.'
    )
    pricelist_ux = models.IntegerField(
        choices=AGREEMENT_CHOICES,
        verbose_name='It was easy to determine which services to request and I had no problem finding what I needed.'
    )
    setup_on_time = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='My event was set up and the crew was ready on time.'
    )
    crew_respectfulness = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='When interacting with the crew, they were helpful and respectful.'
    )
    price_appropriate = models.IntegerField(
        choices=AGREEMENT_CHOICES,
        verbose_name='The price quoted for the event matched my expectations and was appropriate for the services provided.'
    )
    customer_would_return = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='I would use Lens and Lights in the future.'
    )

    comments = models.TextField(blank=True, verbose_name='Please use this area to provide any additional feedback you '
                                                         'may have about your event.')

    def __str__(self):
        return 'Post-event survey for {} by {}'.format(self.event, self.person)

    class Meta:
        permissions = (
            ("view_posteventsurveyresults", "View post-event survey results"),
        )
        ordering = ['event', 'person']


DAYS_OF_WEEK = (
    (0, 'Sunday'),
    (1, 'Monday'),
    (2, 'Tuesday'),
    (3, 'Wednesday'),
    (4, 'Thursday'),
    (5, 'Friday'),
    (6, 'Saturday')
)


class OfficeHour(models.Model):
    """One weekly office hours slot for an officer. The club's website reads these through the API."""
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.IntegerField(choices=DAYS_OF_WEEK)
    hour_start = models.TimeField(auto_now=False, auto_now_add=False, verbose_name="Start Time")
    hour_end = models.TimeField(auto_now=False, auto_now_add=False, verbose_name="End Time")
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="office_hours")

    def __str__(self):
        return self.officer.first_name + " " + self.officer.last_name + " - " + self.get_day_display()

    @property
    def get_day(self):
        """The day's name, for example Monday."""
        return self.get_day_display()

    class Meta:
        permissions = (
            ('manage_hours', 'Manage Office Hours'),
        )
        verbose_name = "Office Hour"


class CrewAttendanceRecord(models.Model):
    """One crew member's check-in to an event, and their check-out once they leave. ``active`` is true while they
    are checked in. ``forgot`` marks one nobody checked out of; until someone says when they left, it has no
    ``checkout`` and gave no hours."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="event_records")
    event = models.ForeignKey(Event2019, on_delete=models.SET_NULL, null=True, related_name="crew_attendance")
    checkin = models.DateTimeField(default=timezone.now)
    checkout = models.DateTimeField(blank=True, null=True)
    active = models.BooleanField(default=True)
    position = models.ForeignKey('Position', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                 editable=False)
    forgot = models.BooleanField(default=False, editable=False)

    def __str__(self):
        return '%s - %s' % (self.user.name, self.event.event_name if self.event else 'a deleted event')
