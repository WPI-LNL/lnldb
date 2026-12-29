"""Fill a development database with the club's lists and invented people, clients, events and books
(``data/devdata.py``)::

    python manage.py migrate
    python manage.py devdata
    python manage.py devdata --public-events    # and real public events, from the live site's API

It runs ``load_reference`` first. Running it again adds only what is missing. It refuses with ``DEBUG`` off, and on a
database holding many people, clients or events it didn't make, such as a copy of production.
"""
import reversion
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test.utils import override_settings

from data.devdata import PASSWORD, foreign_rows, make_all


class Command(BaseCommand):
    help = 'Fill a development database with the reference lists and invented people, clients, events and books.'

    def add_arguments(self, parser):
        parser.add_argument('--public-events', action='store_true',
                            help="Also import real public events from the live site's API (import_real_events).")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('devdata only runs with DEBUG on: it is for development databases.')
        found = foreign_rows()
        if found:
            raise CommandError('This database holds many %s that devdata did not make, so it looks like a copy of '
                               'production. devdata only fills a development database. Run load_reference for the '
                               "club's lists alone." % ' and '.join(found))
        call_command('load_reference', stdout=self.stdout)
        # The apps' own functions send emails, some once the rows are saved; keep them in memory, so none goes anywhere.
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'), \
                transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Invented rows for development (devdata)')
            made = make_all()
        if options['public_events']:
            call_command('import_real_events', stdout=self.stdout)
        self.stdout.write('Sign in as any of these, with the password %s:' % PASSWORD)
        for key, person in made.people.items():
            self.stdout.write('  %-14s %s' % (key, person.username))
