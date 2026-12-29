"""Load the club's lists from each app's ``reference.json`` (``data/reference.py``), then WPI's terms and academic
days (``load_terms``). Run it after every ``migrate``::

    python manage.py load_reference --check
    python manage.py load_reference

It only adds: a row already there is kept as it is, and a group only gains grants. ``--check`` changes nothing and
lists each row missing from the database, or whose values differ from the file. ``--tests-only`` takes only the lists
the test database gets.
"""
import reversion
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from data.reference import EVERYWHERE, INSTALLS, load


class Command(BaseCommand):
    help = "Add the club's lists from each app's reference.json that the database doesn't have yet."

    def add_arguments(self, parser):
        parser.add_argument('--check', action='store_true', help='List what is missing or differs, and change nothing.')
        parser.add_argument('--tests-only', action='store_true', help='Only the lists the test database gets.')

    def handle(self, *args, **options):
        check, tier = options['check'], EVERYWHERE if options['tests_only'] else INSTALLS
        with transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Loaded from the reference files (load_reference)')
            loader = load(tier=tier, check=check)
            for line in loader.lines:
                self.stdout.write(line)
            for (model, what), count in sorted(loader.counts.items()):
                self.stdout.write('%s: %d %s' % (model, count, what))
            if not loader.counts:
                self.stdout.write('Nothing missing or different.' if check else 'Nothing to add.')
        # Outside the revision above, so the history says which of the two loaded what.
        if tier == INSTALLS:
            call_command('load_terms', dry_run=check, stdout=self.stdout)
