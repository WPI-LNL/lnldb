"""devdata's projection (``data/devdata.py``): the sample projectionist's license and PIT levels, a PIT request, and a
film showing on the sample film night. The showing has no poster, which the field allows."""
from datetime import timedelta

from events.models import EventKind
from projection.models import FilmShowing, Night, PITLevel, PitRequest, Projectionist


def make(made):
    projectionist, _ = Projectionist.objects.get_or_create(user=made.people['projectionist'], defaults={
        'license_number': 'S-0001', 'license_expiry': made.today + timedelta(days=365)})
    levels = list(PITLevel.objects.order_by('ordering', 'pk'))
    for level in levels[:2]:
        if not projectionist.pitinstances.filter(pit_level=level).exists():
            projectionist.grant(level, made.today - timedelta(days=100))
    if levels[2:] and not PitRequest.objects.filter(projectionist=projectionist).exists():
        PitRequest.objects.create(projectionist=projectionist, level=levels[2])
    showing, _ = FilmShowing.objects.get_or_create(title='The Sample Picture', defaults={
        'year': 2024, 'blurb': 'An invented film for developing on.', 'runtime': 101, 'rating': 'PG'})
    for event in made.events.values():
        if event.kind.purpose == EventKind.Purpose.FILM:
            Night.objects.get_or_create(event=event, defaults={'film_showing': showing})
