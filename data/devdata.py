"""Invented rows for a development database, which ``manage.py devdata`` makes (``docs/develop/dev-data.rst``).

Each app's part is ``<app>/devdata.py``, with a ``make(made)`` that adds its rows and may read what an earlier app put in
``made``; data's own is ``make`` at the end of this file. Every part finds its rows by a name before making them, so
running the command again adds nothing. Everything is invented: people, clients, events, prices and money. Rooms,
services and kinds come from the reference files.

The command refuses a database holding many people, clients or events it didn't make (``foreign_rows``), so it never
mixes invented rows into a copy of production. A few, such as the developer's own account, are fine."""
from datetime import datetime, time, timedelta
from importlib import import_module

from django.utils import timezone

#: The apps whose ``devdata.py`` runs, in this order: a later one may use what an earlier one made.
APPS = ('accounts', 'events', 'meetings', 'members', 'projection', 'access', 'devices', 'finance', 'analytics',
        'emails', 'data')

#: Written in the notes of each client and event devdata makes, so the refusal can tell its rows from others.
MARKER = 'Invented by manage.py devdata.'

#: Every invented account's password. The command only runs with DEBUG on, on a database of its own rows.
PASSWORD = 'lnl-devdata'

#: Models devdata leaves empty, and why. The tests fail on a model with no rows that isn't here.
NO_ROWS = {
    'accounts.ProfilePhoto': 'a picture file someone uploads',
    'data.StupidCat': 'a log of bad requests',
    'data.GlobalPerms': 'holds only the site-wide permissions, never rows',
    'data.ResizedRedirect': 'redirects for old picture addresses, which only production has',
    'data.JobRun': 'written when a scheduled job runs',
    'data.Picture': 'a picture file someone uploads',
    'events.Event': 'the 2012 event model, which only production has',
    'events.Lighting': 'services of 2012 events',
    'events.Sound': 'services of 2012 events',
    'events.Projection': 'services of 2012 events',
    'events.CrewAttendanceRecord': 'the old crew check-in, kept for its history',
    'events.EventArbitrary': 'old one-off charges, kept for their history',
    'events.OrganizationTransfer': 'a handover link a client opens from an email',
    'events.Document': 'a PDF file the site writes',
    'events.EventAttachment': 'a file someone uploads',
    'events.DeckSlide': 'a picture file someone uploads',
    'events.Quote': 'written when a quote is sent',
    'meetings.MtgAttachment': 'a file someone uploads',
    'meetings.AnnounceSend': 'written when an announcement is sent',
    'meetings.CCNoticeSend': 'written when a crew chief notice is sent',
    'emails.MeetingNoticeMail': 'written when a meeting notice is sent',
    'finance.BillingEmail': 'written when a bill is sent',
    'finance.MultiBillingEmail': 'written when a multi-bill is sent',
    'finance.BooksTransfer': "written when the Treasurer's books are moved",
    'finance.KeptReport': 'a report file the site writes',
    'analytics.KeptReport': 'a report file the site writes',
    'access.AccessRequest': 'a signed form someone uploads',
    'access.RequestLine': 'lines of a signed form someone uploads',
    'devices.LaptopPasswordRetrieval': 'written when someone looks at a password',
}


class Made:
    """What the parts have made so far, for the parts after them: ``people`` by their role in ``accounts.devdata``."""

    def __init__(self):
        self.people = {}
        self.today = timezone.localdate()

    def at(self, days, hour=19):
        """An aware time ``days`` from today (before it when negative), at ``hour`` o'clock."""
        return timezone.make_aware(datetime.combine(self.today + timedelta(days=days), time(hour)))


#: How many people, clients or events of others a development database may hold. A developer's own account and the
#: events they try the site with stay under it; a copy of production holds thousands.
FOREIGN_LIMIT = 50


def foreign_rows():
    """The kinds of row the database holds more than ``FOREIGN_LIMIT`` of that devdata didn't make: people, clients
    or events. An event or client that ``import_real_events`` made counts as its own, since ``devdata
    --public-events`` brings them."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    from accounts.devdata import USERNAMES
    from events.models import BaseEvent, Organization
    from finance.management.commands.import_real_events import IMPORT_MARKER

    ours = Q(internal_notes__contains=MARKER) | Q(internal_notes__contains=IMPORT_MARKER)
    found = []
    for name, others in (
            ('people', get_user_model().objects.exclude(username__in=USERNAMES)),
            ('clients', Organization.objects.exclude(Q(notes__contains=MARKER) | Q(notes__contains=IMPORT_MARKER))),
            ('events', BaseEvent.objects.non_polymorphic().exclude(ours))):
        if others[:FOREIGN_LIMIT + 1].count() > FOREIGN_LIMIT:
            found.append(name)
    return found


def make_all():
    """Run every app's part, in order, and give back what they made."""
    made = Made()
    for app in APPS:
        try:
            part = import_module(app + '.devdata')
        except ModuleNotFoundError as error:
            if error.name != app + '.devdata':
                raise
            continue
        part.make(made)
    return made


def make(made):
    """data's own part: a notice for the club's website, on every page for a month."""
    from data.models import Notification
    Notification.objects.get_or_create(title='Sample notice', defaults=dict(
        message='An invented notice for developing on.', format='alert', type='info', target='All',
        expires=made.at(30)))
