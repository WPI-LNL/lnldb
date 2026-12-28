"""
Buildings, locations, and the places an event is in.
"""
from django.db import models
import reversion

from events.models.basics import keep_last_purpose
from events.models.event import BaseEvent


class Building(models.Model):
    """A campus building. Groups locations in pickers."""

    name = models.CharField(max_length=128)
    shortname = models.CharField("Short name", max_length=4)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']


class Location(models.Model):
    """A room or space where an event, a setup or a meeting happens.

    The flags decide which pickers offer it: ``show_in_wo_form`` for event locations, ``setup_only`` for LNL's own
    rooms (a part of an event, and office hours), ``available_for_meetings`` for meetings, and ``holds_equipment`` for
    where gear is kept.
    """
    name = models.CharField(max_length=64)
    setup_only = models.BooleanField("LNL's own", default=False, help_text="Offered for office hours and setups.")
    show_in_wo_form = models.BooleanField(default=True, verbose_name="for events", help_text="Offered for events.")
    available_for_meetings = models.BooleanField("for meetings", default=False, help_text="Offered for meetings.")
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

    def clean(self):
        """Calling the rain plan needs a role for each purpose."""
        keep_last_purpose(self)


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
