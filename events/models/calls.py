"""
Calls for crew chief interest, with their cards, questions and answers, and the GBM slide decks.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls.base import reverse
from django.utils import timezone
import reversion

from data.images import PrivatePictureField
from data.storage import delete_files_with_rows, random_file_name
from events.models.event import BaseEvent, EventGroup
from events.models.services import Category, Service


def call_picture_name(instance, filename):
    """Unused: where a card's picture was stored before pictures moved to the event (migration 0097 still names it)."""
    return '/'.join(['eventuploads', 'calls', str(instance.call_id), random_file_name(filename)])


@reversion.register()
class CrewCall(models.Model):
    """A call for crew chief interest: events and groups exec picks, which members say they would chief, answering the
    call's questions (``events/calls.py``, ``docs/plans/cc-interest.md``). The site sends nothing about a call; exec
    announces it."""
    DRAFT, PUBLISHED, OPEN, CLOSED = 'draft', 'published', 'open', 'closed'
    STATUSES = ((DRAFT, 'Draft'), (PUBLISHED, 'Published'), (OPEN, 'Open'), (CLOSED, 'Closed'))
    title = models.CharField(max_length=128)
    intro = models.TextField("Introduction", blank=True, help_text="Shown above the events, for members.")
    status = models.CharField(max_length=16, choices=STATUSES, default=DRAFT, editable=False)
    closes = models.DateTimeField(null=True, blank=True, help_text="Answers stop at this time. Leave it empty to close "
                                                                   "it by hand.")
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                editable=False, related_name='+')
    made_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-made_on']
        permissions = (('make_crew_calls', 'Make calls for crew chief interest'),)

    def __str__(self):
        return self.title

    @property
    def state(self):
        """The status, counting an open call past its closing time as closed."""
        if self.status == self.OPEN and self.closes and self.closes <= timezone.now():
            return self.CLOSED
        return self.status

    def get_state_display(self):
        return dict(self.STATUSES)[self.state]

    def get_absolute_url(self):
        return reverse('events:call', args=[self.pk])


@reversion.register()
class CallOption(models.Model):
    """One event or one group in a call, shown as a card. A group is one option for all its days: its crew chiefs go on
    the group's crew."""
    call = models.ForeignKey(CrewCall, on_delete=models.CASCADE, related_name='options')
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='call_options')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='call_options')
    order = models.PositiveSmallIntegerField(default=100, help_text="Where it comes in the call. Lowest first.")
    services = models.ManyToManyField(Service, blank=True, related_name='+', help_text="The services the card shows.")
    added_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.CheckConstraint(condition=Q(event__isnull=True, group__isnull=False) |
                                   Q(event__isnull=False, group__isnull=True), name='call_option_event_or_group'),
            models.UniqueConstraint(fields=['call', 'event'], name='call_option_event_once'),
            models.UniqueConstraint(fields=['call', 'group'], name='call_option_group_once'),
        ]

    def __str__(self):
        return str(self.event or self.group)


@reversion.register()
class CallChoice(models.Model):
    """What members tick on an option: crew chief of a department, with an optional role ("Sound (Monitors)"). The
    pitch says what is special about it on this event."""
    option = models.ForeignKey(CallOption, on_delete=models.CASCADE, related_name='choices')
    department = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='+')
    role = models.CharField(max_length=64, blank=True, help_text="Splits a department, such as FOH or Monitors. It "
                                                                 "fills in the crew chief's role.")
    pitch = models.TextField(blank=True)
    order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return '%s (%s)' % (self.department, self.role) if self.role else str(self.department)


@reversion.register()
class CallQuestion(models.Model):
    """A question in calls. With neither a call nor an option it is a standard question, edited in the admin and
    copied into calls, so changing it never changes a call already made: onto each event put in a call
    (``per_event``), or into the call once. On a call it is asked once in that call; on an option, only about that event
    or group, of those who tick something on it."""
    SHORT, LONG, TICKS, DEPARTMENTS = 'short', 'long', 'ticks', 'departments'
    KINDS = ((SHORT, 'Short answer'), (LONG, 'Long answer'), (TICKS, 'Tick boxes'),
             (DEPARTMENTS, 'Tick boxes of the departments'))
    call = models.ForeignKey(CrewCall, on_delete=models.CASCADE, null=True, blank=True, related_name='questions')
    option = models.ForeignKey(CallOption, on_delete=models.CASCADE, null=True, blank=True, related_name='questions')
    text = models.CharField(max_length=255)
    kind = models.CharField(max_length=16, choices=KINDS, default=SHORT)
    choices = models.TextField(blank=True, help_text="For tick boxes: one per line.")
    required = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")
    active = models.BooleanField(default=True, help_text="A standard question that is ticked is copied into new calls.")
    per_event = models.BooleanField(
        "Ask about each event", default=True,
        help_text="A standard question: ticked, it is copied onto each event put in a call, and members see it once they "
                  "tick something on that event; unticked, it is asked once in the call.")

    class Meta:
        ordering = ['order', 'pk']
        verbose_name = 'crew chief call question'

    def __str__(self):
        return self.text

    @property
    def choice_list(self):
        """What a tick box question offers."""
        if self.kind == self.DEPARTMENTS:
            return [str(department) for department in Category.objects.all()]
        return [line.strip() for line in self.choices.splitlines() if line.strip()] if self.kind == self.TICKS else []


@reversion.register()
class CallAnswer(models.Model):
    """One member's answer to a call: their replies to its questions, and what they ticked on each card
    (``OptionAnswer``). They change it until the call closes. Only exec and AVPs read it (``events.see_crew_interest``);
    it is kept for good."""
    call = models.ForeignKey(CrewCall, on_delete=models.CASCADE, related_name='answers')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='call_answers')
    answered_on = models.DateTimeField(auto_now_add=True)
    changed_on = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['answered_on']
        constraints = [models.UniqueConstraint(fields=['call', 'person'], name='call_answer_once')]

    def __str__(self):
        return '%s on %s' % (self.person, self.call)


@reversion.register()
class CallReply(models.Model):
    """A reply to one question, of the call or of a card. Ticked boxes are one per line."""
    answer = models.ForeignKey(CallAnswer, on_delete=models.CASCADE, related_name='replies')
    question = models.ForeignKey(CallQuestion, on_delete=models.CASCADE, related_name='replies')
    text = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['answer', 'question'], name='call_reply_once')]


@reversion.register()
class OptionAnswer(models.Model):
    """What a member ticked on one card. A card they ticked nothing on has none: they aren't interested. Their replies
    to its questions are ``CallReply`` rows."""
    answer = models.ForeignKey(CallAnswer, on_delete=models.CASCADE, related_name='options')
    option = models.ForeignKey(CallOption, on_delete=models.CASCADE, related_name='answers')
    choices = models.ManyToManyField(CallChoice, blank=True, related_name='answers')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['answer', 'option'], name='option_answer_once')]


def slide_picture_name(instance, filename):
    """Where a slide's own picture is stored: ``eventuploads/slides/<deck id>/<random name>``."""
    return '/'.join(['eventuploads', 'slides', str(instance.deck_id), random_file_name(filename)])


@reversion.register()
class SlideDeck(models.Model):
    """The slides for one general body meeting (``docs/plans/gbm-slides.md``): events and groups in an order, each drawn
    from the event every time (``events/decks.py``). Exec makes them (``events.make_slide_decks``); members see them
    once shared. Old ones stay until exec deletes them."""
    title = models.CharField(max_length=128)
    shared = models.BooleanField(default=False, editable=False)
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                editable=False, related_name='+')
    made_on = models.DateTimeField(auto_now_add=True)
    changed_on = models.DateTimeField(auto_now=True)
    downloaded_on = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['-made_on', '-pk']
        verbose_name = 'GBM slide deck'
        permissions = (('make_slide_decks', 'Make the GBM slide decks'),)

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('events:deck', args=[self.pk])


@reversion.register()
class DeckSlide(models.Model):
    """One event's or group's slide in a deck: where it comes, the VP's own line, and the overrides. An override
    replaces what the event says until it is cleared. A slide whose event or group was deleted keeps its row, with
    neither, so the deck can say one went."""
    deck = models.ForeignKey(SlideDeck, on_delete=models.CASCADE, related_name='slides')
    event = models.ForeignKey(BaseEvent, on_delete=models.SET_NULL, null=True, blank=True, related_name='deck_slides')
    group = models.ForeignKey(EventGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='deck_slides')
    order = models.PositiveSmallIntegerField(default=100)
    line = models.CharField("Your line", max_length=200, blank=True,
                            help_text="Shown under the event's details, such as Load-in at 4 PM.")
    list_parts = models.BooleanField("List its parts", default=False,
                                     help_text="Each part on the calendar, or each event of a group, with its time.")
    title = models.CharField(max_length=128, blank=True, help_text="Instead of the event's name.")
    when = models.CharField(max_length=128, blank=True, help_text="Instead of the event's day and time.")
    where = models.CharField(max_length=128, blank=True, help_text="Instead of the event's place and client.")
    picture = PrivatePictureField(upload_to=slide_picture_name, blank=True, help_text="Instead of the event's picture.")
    hide_picture = models.BooleanField(default=False)
    hide_pitches = models.BooleanField(default=False)
    hide_services = models.BooleanField(default=False)
    hidden_departments = models.ManyToManyField(Category, blank=True, related_name='+')
    #: A department's chief line written by hand, by the department's id, such as {"3": "Sam and Alex"}.
    chief_lines = models.JSONField(default=dict, blank=True)
    #: What the event said when each override was written (``decks.plain``), to notice an override hiding a change.
    override_basis = models.JSONField(default=dict, blank=True, editable=False)
    #: What the slide said when it was last downloaded (``decks.fingerprint``), to notice it changing since.
    downloaded = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.CheckConstraint(condition=Q(event__isnull=True) | Q(group__isnull=True),
                                   name='deck_slide_event_or_group'),
        ]

    def __str__(self):
        return str(self.event or self.group or 'A deleted event')

    file_name = 'Picture'  # what a form calls the kept picture, whose stored name is random

    def private_file_url(self):
        return reverse('events:deck-slide-picture', args=[self.pk])


delete_files_with_rows(DeckSlide, 'picture')
