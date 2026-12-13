"""
Load the choices people made about real clients, events and charges from a private file.

Real names never go in a migration: the repository is public. The Treasurer's choices from the spreadsheet the
analysis started as are kept in a JSON file outside git (``runtime/`` on a developer's machine), and this command applies
them once to a database. It is safe to run twice, it never overwrites a choice made by hand on a page, and it reports
everything it skipped. The file, with invented rows::

    {
      "client_types": [
        {"client": "Chess Club", "type": "Student organization"},
        {"client": "Office of Examples", "type": "Department"}
      ],
      "exclusions": [
        {"event": 101, "name": "Exactly the event's name", "reason": "A pricing worksheet, not an event"}
      ],
      "rules": [
        {"priority": 30, "match_on": "event", "pattern": "example wedding", "applies_to": "any",
         "kind": "LNL gear rented out", "notes": "Gear rented out for a wedding"}
      ]
    }

A client is found by its exact name, an exclusion by its event's id and exact name together (so another copy of the
database never leaves out the wrong event), and a rule's kind and equipment type by name. A rule already there with the
same pattern, field and kind is left alone.
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from analytics.models import ChargeKind, ClassificationRule, EquipmentType, EventExclusion
from events.models import BaseEvent, ClientType, Organization

RULE_FIELDS = ('priority', 'match_on', 'pattern', 'min_value', 'max_value', 'applies_to', 'collect', 'notes')


class Command(BaseCommand):
    help = "Load client types, events to leave out and rules that name something real, from a private JSON file."

    def add_arguments(self, parser):
        parser.add_argument('file', help="The JSON file. Keep it out of git.")
        parser.add_argument('--dry-run', action='store_true', help="Say what would change, and change nothing.")

    def handle(self, *args, **options):
        try:
            with open(options['file'], encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError) as problem:
            raise CommandError("Couldn't read %s: %s" % (options['file'], problem))
        self.done, self.skipped = [], []
        with transaction.atomic():
            self.client_types(data.get('client_types', []))
            self.exclusions(data.get('exclusions', []))
            self.rules(data.get('rules', []))
            if options['dry_run']:
                transaction.set_rollback(True)
        for line in self.done:
            self.stdout.write(line)
        for line in self.skipped:
            self.stdout.write('Skipped: %s' % line)
        self.stdout.write('%s %s, skipped %s.' % ('Would load' if options['dry_run'] else 'Loaded', len(self.done),
                                                  len(self.skipped)))

    def client_types(self, rows):
        types = {row.name: row for row in ClientType.objects.all()}
        for row in rows:
            name, wanted = row.get('client', ''), types.get(row.get('type', ''))
            org = Organization.objects.filter(name=name).first()
            if org is None:
                self.skipped.append('no client named %r' % name)
            elif wanted is None:
                self.skipped.append('%s: no client type named %r' % (name, row.get('type')))
            elif org.client_type_source == Organization.TYPE_SET_BY_HAND:
                self.skipped.append('%s: its type was set by hand' % name)
            elif org.client_type_id == wanted.pk:
                continue
            else:
                org.set_client_type(wanted, Organization.TYPE_LOADED)
                self.done.append('%s is %s' % (name, wanted))

    def exclusions(self, rows):
        for row in rows:
            event = BaseEvent.objects.filter(pk=row.get('event'), event_name=row.get('name', '')).first()
            if event is None:
                self.skipped.append('no event %s named %r' % (row.get('event'), row.get('name')))
            elif not row.get('reason'):
                self.skipped.append('%s: no reason given' % event.event_name)
            elif EventExclusion.objects.filter(event=event).exists():
                continue
            else:
                EventExclusion.objects.create(event=event, reason=row['reason'])
                self.done.append('%s is left out' % event.event_name)

    def rules(self, rows):
        for row in rows:
            kind = ChargeKind.objects.filter(name=row.get('kind', '')).first() if row.get('kind') else None
            kind_type = (EquipmentType.objects.filter(name=row.get('equipment_type', '')).first()
                         if row.get('equipment_type') else None)
            if (row.get('kind') and kind is None) or (row.get('equipment_type') and kind_type is None) \
                    or not (kind or kind_type):
                self.skipped.append('rule %r: its kind or equipment type is not on the lists' % row.get('pattern'))
                continue
            values = {name: row[name] for name in RULE_FIELDS if name in row}
            values.setdefault('notes', 'Loaded from a private file')
            if ClassificationRule.objects.filter(pattern=values.get('pattern', ''),
                                                 match_on=values.get('match_on', ClassificationRule.ITEM),
                                                 kind=kind, equipment_type=kind_type).exists():
                continue
            rule = ClassificationRule(kind=kind, equipment_type=kind_type, **values)
            try:
                rule.full_clean()
            except Exception as problem:
                self.skipped.append('rule %r: %s' % (row.get('pattern'), problem))
                continue
            rule.save()
            self.done.append('a rule for %r' % rule.pattern)
