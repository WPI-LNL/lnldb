"""Put clients in their categories from a private file, so a list of real clients never goes in the repository.

    python manage.py load_analytics_choices choices.json --dry-run

The file has ``client_types``: a list of ``{"client": exact name, "type": what it counts as}``, where the type is
Student organization, Department, External, LNL's own or Can't be placed. Each client goes in the first category that
counts as that. A client that already has a category is left alone, since a person may have chosen it, unless
``--replace`` says otherwise. Safe to run twice.
"""
import json

import reversion
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from events.models import ClientCategory, Organization

#: What the file calls each type, and what a category counts as. The last says nothing, so its clients are left alone.
TYPES = {'Student organization': 'student_org', 'Department': 'department', 'External': 'external',
         "LNL's own": 'internal', "Can't be placed": None}


class Command(BaseCommand):
    help = "Put clients in their categories from a private file."

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--dry-run', action='store_true', help='say what would change, and change nothing')
        parser.add_argument('--replace', action='store_true', help='change clients that already have a category too')

    def handle(self, *args, **options):
        try:
            with open(options['file'], encoding='utf-8') as f:
                rows = json.load(f)['client_types']
        except (OSError, ValueError, KeyError) as error:
            raise CommandError("Couldn't read client_types from %s: %s" % (options['file'], error))
        unknown = sorted({row['type'] for row in rows} - set(TYPES))
        if unknown:
            raise CommandError('No such type: %s. Use %s.' % (', '.join(unknown), ', '.join(TYPES)))
        categories = {}
        for category in ClientCategory.objects.exclude(counts_as=''):
            categories.setdefault(category.counts_as, category)
        done, kept, missing = 0, [], []
        with transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Category loaded from a file')
            for row in rows:
                category = categories.get(TYPES[row['type']])
                client = Organization.objects.filter(name=row['client']).first()
                if client is None:
                    missing.append(row['client'])
                elif category is None or client.category_id == category.pk:
                    continue
                elif client.category_id and not options['replace']:
                    kept.append('%s is a %s, not changed to %s' % (client, client.category, category))
                else:
                    client.category = category
                    client.save()
                    done += 1
            if options['dry_run']:
                transaction.set_rollback(True)
        self.stdout.write('%d %s put in a category%s.' % (done, 'client' if done == 1 else 'clients',
                                                          ' (nothing saved)' if options['dry_run'] else ''))
        for line in kept:
            self.stdout.write('Kept: %s' % line)
        for name in missing:
            self.stdout.write('No client called: %s' % name)
