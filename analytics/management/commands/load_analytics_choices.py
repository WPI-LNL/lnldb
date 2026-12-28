"""Load what analytics needs that names real clients or events, from a private file that never goes in the repository.

    python manage.py load_analytics_choices choices.json --dry-run

The file has ``client_types``: a list of ``{"client": exact name, "type": what it counts as}``, where the type is
Student organization, Department, External, LNL's own or Can't be placed. Each client goes in the first category that
counts as that. A client that already has a category is left alone, since a person may have chosen it, unless
``--replace`` says otherwise.

It can also have ``rules``: charge rules that go by a real name, each ``{"priority", "match_on" (item or event), "pattern",
"kind", "notes"}``. A rule with the same pattern is left as it is. Safe to run twice.
"""
import json

import reversion
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from analytics.models import ChargeKind, ChargeRule
from events.models import ClientCategory, Organization

#: What the file calls each type, and what a category counts as. The last says nothing, so its clients are left alone.
TYPES = {'Student organization': 'student_org', 'Department': 'department', 'External': 'external',
         "LNL's own": 'internal', "Can't be placed": None}
#: What older files call two kinds of charge, by the purpose of the kind they mean, so a kind renamed in the admin still
#: matches. Any other kind is found by its name.
KINDS = {'Rented in': ChargeKind.Purpose.HIRED, 'Hired in': ChargeKind.Purpose.HIRED,
         'LNL gear rented out': ChargeKind.Purpose.OWN_GEAR}


class Command(BaseCommand):
    help = "Load clients' categories and charge rules that go by a real name from a private file."

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--dry-run', action='store_true', help='say what would change, and change nothing')
        parser.add_argument('--replace', action='store_true', help='change clients that already have a category too')

    @staticmethod
    def read(path):
        """What the file holds: ``(all of it, its (client, type) rows, the types those rows name)``."""
        try:
            with open(path, encoding='utf-8') as f:
                loaded = json.load(f)
                rows = [(row['client'], row['type']) for row in loaded['client_types']]
                return loaded, rows, {given_type for _, given_type in rows}
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CommandError("Couldn't read client_types from %s: %r" % (path, error))

    @staticmethod
    def categories_for(given):
        """The first category that counts as each thing, by what it counts as. It stops at a type the file names that
        nobody knows, or that no category counts as."""
        unknown = sorted(str(name) for name in given - set(TYPES))
        if unknown:
            raise CommandError('No such type: %s. Use %s.' % (', '.join(unknown), ', '.join(TYPES)))
        categories = {}
        for category in ClientCategory.objects.exclude(counts_as=''):
            categories.setdefault(category.counts_as, category)
        nowhere = sorted(name for name in given if TYPES[name] and TYPES[name] not in categories)
        if nowhere:
            raise CommandError('No client category counts as: %s. Set one in the admin.' % ', '.join(nowhere))
        return categories

    def handle(self, *args, **options):
        loaded, rows, given = self.read(options['file'])
        categories = self.categories_for(given)
        done, kept, missing = 0, [], []
        with transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Category loaded from a file')
            for name, given_type in rows:
                category = categories.get(TYPES[given_type])
                client = Organization.objects.filter(name=name).first()
                if client is None:
                    missing.append(name)
                elif category is None or client.category_id == category.pk:
                    continue
                elif client.category_id and not options['replace']:
                    kept.append('%s is a %s, not changed to %s' % (client, client.category, category))
                else:
                    client.category = category
                    client.save()
                    done += 1
            rules = sum(self.add_rule(row) for row in loaded.get('rules', ()))
            if options['dry_run']:
                transaction.set_rollback(True)
        self.stdout.write('%d %s put in a category%s.' % (done, 'client' if done == 1 else 'clients',
                                                          ' (nothing saved)' if options['dry_run'] else ''))
        if rules:
            self.stdout.write('%d charge %s added.' % (rules, 'rule' if rules == 1 else 'rules'))
        for line in kept:
            self.stdout.write('Kept: %s' % line)
        for name in missing:
            self.stdout.write('No client called: %s' % name)

    @staticmethod
    def add_rule(row):
        """Add a rule unless there is one with its pattern. Returns whether it did. It is checked as the admin checks one,
        because a pattern that can't be read would stop every page that places charges."""
        column = 'event_pattern' if row.get('match_on') == 'event' else 'pattern'
        if ChargeRule.objects.filter(**{column: row['pattern']}).exists():
            return False
        if row['kind'] in KINDS:
            kind = ChargeKind.objects.filter(purpose=KINDS[row['kind']]).first()
        else:
            kind = ChargeKind.objects.filter(name=row['kind']).first()
        if kind is None:
            raise CommandError('No such kind of charge: %s.' % row['kind'])
        rule = ChargeRule(order=row.get('priority', 100), kind=kind, notes=row.get('notes', '')[:200],
                          **{column: row['pattern']})
        try:
            rule.full_clean()
        except ValidationError as error:
            raise CommandError("Couldn't add the rule %s: %s" % (row['pattern'], ' '.join(error.messages)))
        rule.save()
        return True
