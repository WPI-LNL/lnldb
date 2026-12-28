"""
Card access: WPI's access levels for LNL and who holds each level, why and until when; the bulk requests to the
Student Activities Office; temp ID requests and their settings; physical temp IDs; and the key rings in the lockbox. Card readers and what is on each ring are kept in the wiki, not here.

Nothing here is seeded: levels, reasons, cards and rings are entered in the admin, so no WPI detail is in the
repository (``docs/plans/access.md``, A1).
"""
import calendar
import datetime

import reversion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from data.storage import PrivateFileField, delete_files_with_rows, random_file_name


class AccessReason(models.Model):
    """Why someone holds a level, such as Current Exec or Passed Practical Projectionist, and how the end date of
    access held for it is suggested. Edited in the admin."""
    GRADUATION, NEXT_YEAR, NEVER, TYPED = 'graduation', 'next-year', 'never', 'typed'
    ENDS = (
        (GRADUATION, "A set day in their graduation year"),
        (NEXT_YEAR, "A set day next year"),
        (NEVER, "Never (no end date)"),
        (TYPED, "Typed in each time"),
    )

    name = models.CharField(max_length=60, unique=True)
    ends = models.CharField(max_length=12, choices=ENDS, default=GRADUATION,
                            help_text="How the end date is suggested. It can always be changed.")
    month = models.PositiveSmallIntegerField(null=True, blank=True,
                                             validators=[MinValueValidator(1), MaxValueValidator(12)],
                                             help_text="For a set day: the month, 1 to 12.")
    day = models.PositiveSmallIntegerField(null=True, blank=True,
                                           validators=[MinValueValidator(1), MaxValueValidator(31)],
                                           help_text="For a set day: the day. 31 means the month's last.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")

    class Meta:
        ordering = ('order', 'name')

    def __str__(self):
        return self.name

    def clean(self):
        if self.ends in (self.GRADUATION, self.NEXT_YEAR) and not self.month:
            # Not on the month's box: the admin's list edits the order without one, and would crash
            raise ValidationError("Give the month, or it can suggest no date.")

    def _set_day(self, year):
        """Its month and day in ``year``."""
        return datetime.date(year, self.month, min(self.day or 31, calendar.monthrange(year, self.month)[1]))

    def suggest_end(self, person, today):
        """The end date this reason suggests for ``person``, or None: never, typed, no month set, no class year to go
        by, or a graduation already past."""
        if not self.month:
            return None
        if self.ends == self.GRADUATION:
            # A class year no date can hold, saved before the forms checked it, suggests nothing
            year = person.class_year if person.class_year and person.class_year <= datetime.MAXYEAR else None
            graduation = self._set_day(year) if year else None
            return graduation if graduation and graduation >= today else None
        return self._set_day(today.year + 1) if self.ends == self.NEXT_YEAR else None


class AccessLevel(models.Model):
    """One of LNL's access levels in WPI's card access system."""
    name = models.CharField(max_length=120, unique=True,
                            help_text="Exactly as WPI's card access system and its reports show it.")
    short_name = models.CharField(max_length=40, help_text="What pages call it, such as Office Group.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")

    class Meta:
        ordering = ('order', 'name')

    def __str__(self):
        return self.short_name


class AccessQuerySet(models.QuerySet):
    """What is held today, the one place that says so for a list (``Access.held`` says it for one row)."""

    def _held(self):
        return models.Q(status__in=Access.HOLDING) & (
            models.Q(ends__isnull=True) | models.Q(ends__gte=timezone.localdate()))

    def held(self):
        """Not removed, and not past its end date."""
        return self.filter(self._held())

    def not_held(self):
        """Ran out on its date, or taken away."""
        return self.exclude(self._held())


class Access(models.Model):
    """One person on one level: why, until when, and where the change stands with WPI.

    The status follows a change through the Student Activities Office: *to request*, *requested*, *active*, or for
    taking it away early *to remove*, *removal requested*, *removed*, which is only for someone who leaves their
    position early or misuses their access. Otherwise access simply ends on its date (``ended``); nothing changes the
    row for that."""
    TO_REQUEST, REQUESTED, ACTIVE = 'to-request', 'requested', 'active'
    TO_REMOVE, REMOVAL_REQUESTED, REMOVED = 'to-remove', 'removal-requested', 'removed'
    STATUSES = (
        (TO_REQUEST, "To request"),
        (REQUESTED, "Requested"),
        (ACTIVE, "Active"),
        (TO_REMOVE, "To remove"),
        (REMOVAL_REQUESTED, "Removal requested"),
        (REMOVED, "Removed"),
    )
    #: What still has the access, or soon will.
    HOLDING = (TO_REQUEST, REQUESTED, ACTIVE, TO_REMOVE, REMOVAL_REQUESTED)

    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='card_access')
    level = models.ForeignKey(AccessLevel, on_delete=models.PROTECT, related_name='holders')
    reasons = models.ManyToManyField(AccessReason, related_name='+')
    ends = models.DateField(null=True, blank=True, verbose_name="End date",
                            help_text="Blank only when a reason never ends.")
    status = models.CharField(max_length=20, choices=STATUSES, default=TO_REQUEST)
    # What WPI's system has, kept apart from the date LNL asks for, so a new end date WPI refuses loses nothing. Set by
    # save(): active access is in WPI's system until its end date, removed access isn't in it.
    in_wpi = models.BooleanField(default=False, verbose_name="In WPI's system")
    wpi_ends = models.DateField(null=True, blank=True, verbose_name="WPI's end date",
                                help_text="The end date WPI's system has. Blank with In WPI's system: it never ends.")
    note = models.TextField(blank=True)
    changed = models.DateTimeField(auto_now=True)

    objects = AccessQuerySet.as_manager()

    class Meta:
        ordering = ('level', 'person__last_name', 'person__first_name')
        constraints = [models.UniqueConstraint(fields=('person', 'level'), name='access_one_row_per_level')]
        verbose_name_plural = 'access'

    def __str__(self):
        return '%s: %s' % (self.person, self.level)

    def save(self, *args, **kwargs):
        """Active access is in WPI's system until its end date, and removed access isn't, so what WPI has follows."""
        if self.status == self.ACTIVE:
            self.in_wpi, self.wpi_ends = True, self.ends
        elif self.status == self.REMOVED:
            self.in_wpi, self.wpi_ends = False, None
        super().save(*args, **kwargs)

    @property
    def held(self):
        """Held today: not removed, and not past its end date. ``AccessQuerySet.held`` is the same for a list."""
        return self.status in self.HOLDING and (self.ends is None or self.ends >= timezone.localdate())

    def add_note(self, text):
        """Put ``text`` on a new line of the note. Not saved."""
        self.note = ('%s\n%s' % (self.note, text)).strip() if self.note else text

    def back_to_wpi(self):
        """Active again with the end date WPI's system has, dropping a change that never reached it. Not saved."""
        self.status, self.ends = self.ACTIVE, self.wpi_ends

    @property
    def held_in_wpi(self):
        """WPI's system has it today."""
        return self.in_wpi and (self.wpi_ends is None or self.wpi_ends >= timezone.localdate())

    @property
    def new_date_waiting(self):
        """A new end date is waiting to go to WPI, or for its answer, while WPI's system still has the old one."""
        return self.in_wpi and self.status in (self.TO_REQUEST, self.REQUESTED) and self.wpi_ends != self.ends

    @property
    def ended(self):
        """Ran out on its end date (not taken away)."""
        return self.status != self.REMOVED and self.ends is not None and self.ends < timezone.localdate()


def suggest_end(reasons, person, today):
    """The end date for access held for all of ``reasons``: none if any never ends, else the latest suggested, or
    None when none can be suggested (typed in, no class year, or graduated)."""
    if any(reason.ends == AccessReason.NEVER for reason in reasons):
        return None
    dates = [d for d in (reason.suggest_end(person, today) for reason in reasons) if d]
    return max(dates) if dates else None


def request_file_name(instance, filename):
    """Where a bulk request file is kept: a name nobody can guess, in the private store (it holds WPI IDs)."""
    return 'access-requests/' + random_file_name(filename)


class AccessRequest(models.Model):
    """One bulk request file, as made for the Student Activities Office: the access it asks to add or remove, kept
    with who made it and when. Never changes once made; each line is marked done or refused as WPI answers."""
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    made_on = models.DateTimeField(auto_now_add=True)
    file = PrivateFileField(upload_to=request_file_name)

    class Meta:
        ordering = ('-made_on',)

    def __str__(self):
        return 'Request of %s' % timezone.localdate(self.made_on)

    def get_absolute_url(self):
        return reverse('access:request', args=[self.pk])

    def private_file_url(self):
        return reverse('access:request-file', args=[self.pk])

    @property
    def download_name(self):
        return 'LNL card access request %s.xlsx' % timezone.localdate(self.made_on)


class RequestLine(models.Model):
    """One person and level on a bulk request: to add (or extend) it, or to remove it, and what came of it."""
    WAITING, DONE, REFUSED = 'waiting', 'done', 'refused'
    OUTCOMES = ((WAITING, "Waiting"), (DONE, "Done"), (REFUSED, "Refused"))

    request = models.ForeignKey(AccessRequest, on_delete=models.CASCADE, related_name='lines')
    access = models.ForeignKey(Access, on_delete=models.PROTECT, related_name='request_lines')
    removal = models.BooleanField(default=False)
    ends = models.DateField(null=True, blank=True, help_text="The end date as sent.")
    outcome = models.CharField(max_length=10, choices=OUTCOMES, default=WAITING)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ('access__level', 'access__person__last_name', 'access__person__first_name')

    def __str__(self):
        return '%s%s' % ('Remove ' if self.removal else '', self.access)


delete_files_with_rows(AccessRequest, 'file')


class TempIDSettings(models.Model):
    """How temp IDs work, set in the admin: the level and reason a temp ID is, the officer positions told of
    requests, the levels that mean a crew chief needs no reminder, how far around the events the suggested dates
    reach, and when to remind about physical temp IDs. Positions
    rather than people, so it follows elections, and an interim officer standing in for a position is told in its place
    (``Officer.acting``). One row (``load``)."""
    level = models.ForeignKey(AccessLevel, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                              help_text="The level a temp ID puts someone on: Event Card (Loaner).")
    reason = models.ForeignKey(AccessReason, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                               help_text="The reason given for access from a temp ID.")
    told_of_requests = models.ManyToManyField(
        'accounts.Officer', blank=True, related_name='+', verbose_name="Told of new requests",
        help_text="Whoever holds these positions is told of each new request, to approve it.")
    told_to_put_in = models.ManyToManyField(
        'accounts.Officer', blank=True, related_name='+', verbose_name="Told of approved requests",
        help_text="Whoever holds these positions is told of each approved request, to put it into WPI's system.")
    covering = models.ManyToManyField(
        AccessLevel, blank=True, related_name='+', verbose_name="Levels that need no temp ID",
        help_text="A crew chief holding one of these through the event isn't reminded: Current Executive Board.")
    office = models.ForeignKey(
        AccessLevel, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Office level",
        help_text="Said in reminders and on the list of chiefs with no temp ID, since some events only need the "
                  "office: Office Group.")
    days_before = models.PositiveSmallIntegerField(
        default=7, verbose_name="Days before the first event",
        help_text="The suggested start of a temp ID is this many days before the first day of its events.")
    days_after = models.PositiveSmallIntegerField(
        default=2, verbose_name="Days after the last event",
        help_text="The suggested end of a temp ID is this many days after the last day of its events.")
    card_reminder_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Remind about physical temp IDs after (days)",
        help_text="Whoever has a physical temp ID is reminded this many days after their request's end date, and "
                  "again every this many days until it's back. Blank for never.")

    class Meta:
        verbose_name = verbose_name_plural = 'temp ID settings'

    def __str__(self):
        return 'Temp ID settings'

    @classmethod
    def load(cls):
        """The one row, made the first time it is asked for. Its level, reason and office level come with it, since
        nearly every caller reads one of them."""
        return cls.objects.select_related('level', 'reason', 'office').get_or_create(pk=1)[0]


class TempIDRequest(models.Model):
    """Someone asking for a temp ID (WPI ID added to the loaner level) for some dates, usually for events they chief.
    Exec approve or decline it; whoever puts it into WPI's system marks it done, which makes or extends their access
    on the level (``tempids.put_in``)."""
    ASKED, APPROVED, DECLINED, DONE, WITHDRAWN = 'asked', 'approved', 'declined', 'done', 'withdrawn'
    STATUSES = ((ASKED, "Waiting for approval"), (APPROVED, "Approved, to put in"), (DECLINED, "Declined"),
                (DONE, "Put in"), (WITHDRAWN, "Withdrawn"))
    #: Not yet answered for good.
    OPEN = (ASKED, APPROVED)

    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='temp_id_requests')
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    asked_on = models.DateTimeField(auto_now_add=True)
    starts = models.DateField()
    ends = models.DateField()
    events = models.ManyToManyField('events.BaseEvent', blank=True, related_name='+')
    why = models.TextField(blank=True)
    physical = models.BooleanField(default=False, verbose_name="I need a physical temp ID",
                                   help_text="For alumni without WPI IDs only.")
    status = models.CharField(max_length=10, choices=STATUSES, default=ASKED)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='+')
    decided_on = models.DateTimeField(null=True, blank=True)
    declined_because = models.TextField(blank=True)
    put_in_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='+')
    put_in_on = models.DateTimeField(null=True, blank=True)
    access = models.ForeignKey(Access, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                               help_text="The access it made or extended.")
    card = models.ForeignKey('TempCard', on_delete=models.PROTECT, null=True, blank=True, related_name='loans',
                             help_text="The physical temp ID handed over for it.")

    class Meta:
        ordering = ('-asked_on',)
        verbose_name = 'temp ID request'
        permissions = (
            ('approve_tempidrequest', 'Approve or decline temp ID requests'),
            ('put_in_tempidrequest', "Mark temp IDs put into WPI's system"),
        )

    def __str__(self):
        return 'Temp ID for %s' % self.person

    @property
    def stage(self):
        """The status in words, which for a physical temp ID says handing over rather than putting in, and then whether it
        came back."""
        if self.physical and self.status == self.APPROVED:
            return "Approved, to hand over"
        if self.physical and self.status == self.DONE:
            return {TempCard.STORED: "Card returned", TempCard.LOST: "Card lost"}.get(
                self._card_since(), "Card handed over")
        return self.get_status_display()

    def _card_since(self):
        """The state its card has been in since it was handed over for this request, until it next went out: from its
        log, since the card itself says only where it is now."""
        state = None
        for entry in reversed(self.card.log.all() if self.card and self.put_in_on else ()):  # the log is newest first
            if entry.state == TempCard.OUT and entry.on > self.put_in_on:
                break  # out again, for someone else's request
            state = entry.state
        return state

    def get_absolute_url(self):
        return reverse('access:temp-id', args=[self.pk])


class TempCard(models.Model):
    """A physical temp ID LNL keeps: stored, out with someone (for the request it was handed over for) or lost. Each
    change is logged (``TempCardLog``)."""
    STORED, OUT, LOST = 'stored', 'out', 'lost'
    STATES = ((STORED, "Stored"), (OUT, "Out"), (LOST, "Lost"))

    label = models.CharField(max_length=40, unique=True, help_text="What's written on it, to tell the cards apart.")
    number = models.CharField(max_length=5, blank=True, verbose_name="Card number",
                              validators=[RegexValidator(r'^[0-9]{5}$', "The card number is 5 digits.")],
                              help_text="The card's 5-digit ID, for campus card access. Only officers see it.")
    wpi_id = models.CharField(max_length=9, blank=True, verbose_name="WPI ID",
                              validators=[RegexValidator(r'^[0-9]{9}$', "The WPI ID is 9 digits.")],
                              help_text="The card's 9-digit WPI ID. Only officers see it.")
    state = models.CharField(max_length=10, choices=STATES, default=STORED)
    holder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                               related_name='temp_cards')
    since = models.DateField(null=True, blank=True, help_text="When it went out, or was lost.")
    reminded_on = models.DateField(null=True, blank=True,
                                   help_text="When its holder was last reminded to bring it back.")

    class Meta:
        ordering = ('label',)
        verbose_name = 'physical temp ID'

    def __str__(self):
        return self.label

    @property
    def loan(self):
        """The request it is out for, or None."""
        return self.loans.order_by('-put_in_on').first() if self.state == self.OUT else None


class TempCardLog(models.Model):
    """One change to a physical temp ID: it went out, came back, was lost or was found."""
    card = models.ForeignKey(TempCard, on_delete=models.CASCADE, related_name='log')
    on = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    state = models.CharField(max_length=10, choices=TempCard.STATES)
    holder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                               related_name='+')

    class Meta:
        ordering = ('-on', '-pk')

    def __str__(self):
        return '%s: %s' % (self.card, self.get_state_display())


class KeyRing(models.Model):
    """A ring of keys in the lockbox, belonging to a person; its keys and seal are in the wiki. Nobody holding it means
    it is in the box. Whoever has ``access.use_keyring`` may take one (A11); each move is a ``BoxEvent``. Entered and
    ordered in the admin (A1)."""
    label = models.CharField(max_length=40, unique=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='owned_key_rings',
                              help_text="Who it belongs to: told when it moves, sets its reminder, and reminded "
                                        "who has it when it's out too long.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first, everywhere rings are listed.")
    remind_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Remind after (days)",
        help_text="Remind the owner after it's been out this many days, and again every that many days. Blank for "
                  "never.")
    holder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                               related_name='key_rings')
    since = models.DateField(null=True, blank=True, help_text="When it left the box.")
    reminded_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ('order', 'label')
        verbose_name = 'key ring'
        permissions = (('use_keyring', 'Take key rings out of the lockbox and bring them back'),)

    def __str__(self):
        return self.label


class BoxEvent(models.Model):
    """One ring checked out, checked in or handed off, with the rings ticked as in the box at that moment (not for a
    hand-off, which happens away from the box). Never edited (A11)."""
    OUT, IN, HAND_OFF = 'out', 'in', 'hand-off'
    KINDS = ((OUT, "Checked out"), (IN, "Checked in"), (HAND_OFF, "Handed off"))

    kind = models.CharField(max_length=10, choices=KINDS)
    ring = models.ForeignKey(KeyRing, on_delete=models.PROTECT, related_name='moves')
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                           related_name='+', help_text="Who has the ring after; blank when it went back in the box.")
    on = models.DateTimeField(auto_now_add=True)
    in_box = models.ManyToManyField(KeyRing, blank=True, related_name='+', verbose_name="Rings in the box")
    missing = models.ManyToManyField(KeyRing, blank=True, related_name='+',
                                     help_text="Rings that should have been in the box and weren't ticked.")

    class Meta:
        ordering = ('-on', '-pk')
        verbose_name = 'lockbox log entry'
        verbose_name_plural = 'lockbox log'

    def __str__(self):
        return '%s: %s' % (self.ring, self.get_kind_display())

    @property
    def item(self):
        """The ring, by the name the log table reads (``partials/_move_log.html``, shared with the radio log)."""
        return self.ring


for model in (AccessReason, AccessLevel, Access, AccessRequest, RequestLine, TempIDSettings, TempIDRequest,
              TempCard, TempCardLog, KeyRing, BoxEvent):
    reversion.register(model, follow=('lines',) if model is AccessRequest else ())
