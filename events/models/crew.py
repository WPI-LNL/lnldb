"""
The crew: positions and their departments, sign-ups, invites and calendar follows, check-in, hours, crew chief
reports, crew notes and report reminders.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator
from django.db import models
from django.utils import timezone
from django.utils.formats import time_format
import reversion

from events.models.event import BaseEvent, Event2019, EventGroup
from events.models.services import Category


class ReportPrompt(models.Model):
    """One suggestion of what to put in a crew chief report, listed above the box on the page every report is written
    on. Edited in the admin; the list is in ``events/reference.json``."""
    text = models.CharField(max_length=200)
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.text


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

    class Meta:
        verbose_name = 'crew chief report'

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
    def departments(self):
        """What its author was crew chief of on the event, as words ("Lighting, Sound"), so a reader knows which
        service a report is about. Empty for a group's report, and for an author who is no longer a crew chief on it.
        A page that prints several reports loads them all at once with ``events.reports.with_departments``."""
        if self.event_id is None:
            return ''
        if hasattr(self, 'loaded_departments'):
            return self.loaded_departments
        return ', '.join(dict.fromkeys(
            str(area.category) for area in PositionArea.objects.filter(
                position__event=self.event_id, position__person=self.crew_chief_id, position__tier=Position.CHIEF
            ).select_related('category')))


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
        verbose_name = 'hours'
        verbose_name_plural = 'hours'
        unique_together = ('event', 'user', 'service')
        ordering = ('event',)


@reversion.register(follow=['areas'])
class Position(models.Model):
    """One person in one department of an event's crew, or one still wanted (``events/crew.py``). A **crew chief** is in
    charge: they owe a report and can change the event and its crew. They are usually an active member, alumni or an
    officer (``crew.may_be_chief``), and anyone else takes a tick to save. **Assigned crew** are anyone expected to show
    up for a job. Each row covers exactly one department (its one ``PositionArea``), with a role typed as free text, and
    a chief can be marked as the department's lead, which is only a label. Someone in two departments has two rows; one
    person has one row per department, which the form and ``interest.assign`` keep, since the department is in a table of
    its own.
    Stagehands have no row: they sign up (``CrewSignup``) or just check in.

    On a group instead of an event, it is copied onto each of the group's events, and ``from_group`` is what it was
    copied from."""
    CHIEF = 'chief'
    ASSIGNED = 'assigned'
    TIERS = ((CHIEF, 'Crew chief'), (ASSIGNED, 'Assigned crew'))

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='positions')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='positions')
    tier = models.CharField(max_length=8, choices=TIERS, default=ASSIGNED)
    role = models.CharField(max_length=64, blank=True,
                            help_text="Their job, if any, such as LD or A1.")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                               related_name='positions', help_text="Leave empty while somebody is still wanted.")
    call_time = models.DateTimeField(null=True, blank=True,
                                     help_text="When to arrive, if they were given a time. Hours don't depend on it.")
    occurrences = models.ManyToManyField('EventOccurrence', blank=True, related_name='positions',
                                         help_text="The occurrences they are called for. None means the whole event.")
    from_group = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
                                   related_name='copies')

    class Meta:
        ordering = ['-tier', 'pk']  # crew chiefs first: 'chief' sorts after 'assigned'

    def __str__(self):
        return '%s: %s' % (self.job, self.person or 'wanted')

    @property
    def is_chief(self):
        return self.tier == self.CHIEF

    @property
    def job(self):
        """What they are, in a few words: "Crew chief", "Crew chief, LD", "A2" or "Assigned crew"."""
        if self.is_chief:
            return ', '.join(part for part in ('Crew chief', self.role) if part)
        return self.role or 'Assigned crew'

    @property
    def department(self):
        """The department the row covers, or None for one saved before it had one. Prefetch ``areas__category``."""
        area = next(iter(self.areas.all()), None)
        return area.category if area else None

    @property
    def is_lead(self):
        """Whether they lead their department. A label only. Prefetch ``areas__category``."""
        return any(area.is_lead for area in self.areas.all())

    @property
    def departments(self):
        """Their departments as words, the leads marked: "Lighting (lead), Sound". Prefetch ``areas__category``."""
        return ', '.join('%s%s' % (area.category, ' (lead)' if area.is_lead else '') for area in self.areas.all())

    @property
    def lead_label(self):
        """The departments they lead, as "Lighting lead", or "" when none. Prefetch ``areas__category``."""
        return ', '.join('%s lead' % area.category for area in self.areas.all() if area.is_lead)

    def save(self, *args, **kwargs):
        """Once somebody has it, nobody is waiting for it. A row made just now has nobody waiting yet."""
        new = self._state.adding
        super().save(*args, **kwargs)
        if self.person_id and not new:
            self.interests.all().delete()


class CrewInvite(models.Model):
    """One calendar entry sent to someone on an event's crew, as it was sent, so the invite job (``events/invites.py``)
    sends only what changed: an update with the next ``sequence``, or a cancellation. It keeps what a cancellation
    needs, so one still goes if the event is deleted. Not in the history: it is a record of emails."""
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='crew_invites')
    event = models.ForeignKey(BaseEvent, on_delete=models.SET_NULL, null=True, blank=True, related_name='crew_invites')
    uid = models.CharField(max_length=128, unique=True)
    sequence = models.PositiveIntegerField(default=0)
    summary = models.CharField(max_length=255)
    start = models.DateTimeField()
    end = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    sent = models.CharField(max_length=64, help_text="A digest of what was sent, to tell when it changes.")
    canceled = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return '%s for %s' % (self.summary, self.person)


class CalendarFollow(models.Model):
    """Someone who asked for an event in their calendar (*Add to my calendar*, or the box on a stagehand sign-up). The
    invite job keeps it there while they can see it (``events/invites.py``). Leaving the sign-up removes it."""
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='calendar_follows')
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='followers')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['person', 'event'], name='one_follow_per_person_and_event')]


@reversion.register()
class PositionArea(models.Model):
    """The department a crew row covers, and whether they are its lead: one per row (``Position``). Being lead only
    tells people who is in charge of that department; it changes nothing else."""
    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name='areas')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='crew_areas')
    is_lead = models.BooleanField(default=False, verbose_name="Lead",
                                  help_text="In charge of this department. A label only.")

    class Meta:
        ordering = ['category__order', 'category__name']
        constraints = [models.UniqueConstraint(fields=['position', 'category'], name='one_area_per_crew_row_and_category')]

    def __str__(self):
        return '%s%s' % (self.category, ' (lead)' if self.is_lead else '')


class PositionInterest(models.Model):
    """A member asking for an open position (``events/interest.py``). Deleted once somebody has it."""
    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name='interests')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='position_interests')
    note = models.CharField(max_length=255, blank=True)
    asked_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['asked_on']
        unique_together = ('position', 'person')

    def __str__(self):
        return '%s would like to be %s' % (self.person, self.position)


class CrewSignup(models.Model):
    """Someone who said they are coming to crew an event, so its crew chiefs know who to expect. Not binding. A
    stagehand can say they'll be late (``arrives``) or have to leave early (``leaves``); either left empty means from
    the start, or to the end. Only a plan: hours still come from checking in and out."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='signups')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='crew_signups')
    occurrences = models.ManyToManyField('EventOccurrence', blank=True, related_name='signups')
    note = models.CharField(max_length=128, blank=True)
    arrives = models.DateTimeField(null=True, blank=True, help_text="When they'll get there, if late. Empty: from the start.")
    leaves = models.DateTimeField(null=True, blank=True, help_text="When they have to leave, if early. Empty: to the end.")
    signed_up_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['signed_up_on']
        constraints = [models.UniqueConstraint(fields=['event', 'person'], name='one_signup_per_person_and_event')]

    def __str__(self):
        return '%s for %s' % (self.person, self.event)

    @property
    def hours_text(self):
        """Their times in a few words: "from 7:00 PM", "until 9:30 PM", "7:00 PM to 9:30 PM", or "" for the whole
        time."""
        def at(moment):
            return time_format(timezone.localtime(moment), 'TIME_FORMAT')
        if self.arrives and self.leaves:
            return '%s to %s' % (at(self.arrives), at(self.leaves))
        if self.arrives:
            return 'from %s' % at(self.arrives)
        if self.leaves:
            return 'until %s' % at(self.leaves)
        return ''


class ReportReminder(models.Model):
    """A log of the reminders about reports and hours, for an event or a group. The email is built from this row."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True,
                              related_name="ccreportreminders")
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    crew_chief = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ccreportreminders")
    sent = models.DateTimeField(auto_now_add=True)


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
