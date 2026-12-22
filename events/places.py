"""The rain plan. An event can have a rain location (``EventLocation``), and calling the plan moves the event there.

``BaseEvent.location`` is always where the event is now, so every page, calendar and email follows without knowing
about rain. Switching back puts it where it was.
"""
from django.db import transaction

from events.models import EventLocation, LocationRole, StatusChange, rows_of


def _place(event, purpose):
    return next((place for place in rows_of(event.places, 'location', 'role') if place.role.purpose == purpose), None)


def rain_place(event):
    """The event's rain location (an ``EventLocation``), or None. ``active`` while the plan is called."""
    return _place(event, LocationRole.Purpose.RAIN)


def call_rain_plan(event, user, on):
    """Move the event to its rain location, or back to its own, and log it. Returns the place it is at now."""
    rain = rain_place(event)
    if rain is None or rain.active == on:
        return event.location
    with transaction.atomic():
        main = _place(event, LocationRole.Purpose.MAIN)
        if main is None:
            role = LocationRole.objects.filter(purpose=LocationRole.Purpose.MAIN).first()
            main = EventLocation(event=event, role=role, location=event.location)
        if on:
            main.location = event.location  # it may have been changed on the event since the plan was made
        main.active, rain.active = not on, on
        main.save()
        rain.save()
        event.location = (rain if on else main).location
        event.save()
        StatusChange.objects.create(
            event=event, by=user, from_state=event.state, to_state=event.state,
            note='%s: now in %s.' % ('Rain plan called' if on else 'Rain plan called off', event.location))
    return event.location
