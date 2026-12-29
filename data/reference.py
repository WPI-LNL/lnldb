"""The loader of the club's lists: rooms, services, kinds, categories, groups and their grants, and the rest.

Each app with lists has a ``reference.json``: a list of models in load order. Each entry has ``model``
(``app_label.modelname``), ``key`` (the fields that find a row: never a pk, but for a settings row, which is pk 1),
``tier`` and ``rows``, the field values by name. A foreign key is written as the target row's key values, a list in
the target's key order, and a many-to-many as a list of those. A group's permissions are ``app_label.codename``.
One model may have several entries, to give some of its rows, or some of its links, another tier.

The ``everywhere`` tier is loaded for tests too; ``installs`` is loaded only for new installs and production, since
the tests make those rows themselves. ``tools/devdata/export.py`` writes the files.

The load finds each row by its key and makes it, with every value, when it is missing. A row that is there is left
alone, but for many-to-many links, of which it only adds the missing ones (that is how a group gets a new grant),
and, in an entry marked ``fill_empty`` (a settings row), fields that are empty. It never overwrites a value and never
deletes. It works with a migration's historical models too: pass the migration's ``apps``.
"""
import json
from collections import Counter
from pathlib import Path

from django.apps import apps as global_apps
from django.contrib.auth.management import _get_all_permissions
from django.db import transaction

EVERYWHERE, INSTALLS = 'everywhere', 'installs'
#: The apps whose files are loaded, in this order: a list comes after the lists it links to.
APPS = ('events', 'finance', 'analytics', 'meetings', 'projection', 'members', 'accounts', 'data', 'emails')
ROOT = Path(__file__).resolve().parents[1]


def entries(tier=INSTALLS, models=None):
    """The model entries of every file, in load order: only the ``everywhere`` ones for that tier, and only those
    of ``models`` (labels such as ``events.eventkind``) when it is given."""
    for app in APPS:
        path = ROOT / app / 'reference.json'
        if path.exists():
            for entry in json.loads(path.read_text(encoding='utf-8')):
                if (tier == INSTALLS or entry['tier'] == EVERYWHERE) and (not models or entry['model'] in models):
                    yield entry


class Loader:
    def __init__(self, apps, check):
        self.apps, self.check = apps, check
        self.keys = {entry['model']: entry['key'] for entry in entries()}
        #: ``(model, what)`` counted: added, filled, links added; with ``check``, missing and different.
        self.counts = Counter()
        #: With ``check``, one line for each row missing or different.
        self.lines = []

    def find(self, model, values):
        """The row of ``model`` (a model class) whose key fields hold ``values``, or None."""
        key = self.keys[model._meta.label_lower]
        lookup = {}
        for name, value in zip(key, values):
            if name == 'pk':
                lookup['pk'] = value
                continue
            field = model._meta.get_field(name)
            if not field.is_relation:
                lookup[name] = field.to_python(value)
            elif value is None:
                lookup[name + '__isnull'] = True
            else:
                target = self.ref(field.related_model, value)
                if target is None:
                    return None
                lookup[name] = target
        return model._base_manager.filter(**lookup).first()

    def ref(self, model, value):
        """The row a link names: key values, or ``app_label.codename`` for a permission. A permission the code
        defines but the database doesn't have yet is made, unless checking."""
        if model._meta.label_lower != 'auth.permission':
            return self.find(model, value)
        app_label, codename = value.split('.')
        found = model.objects.filter(content_type__app_label=app_label, codename=codename).first()
        if found or self.check:
            return found
        for owner in self.apps.get_app_config(app_label).get_models():
            name = dict(_get_all_permissions(owner._meta)).get(codename)
            if name:
                content_type, _ = self.apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
                    app_label=app_label, model=owner._meta.model_name)
                return model.objects.create(content_type=content_type, codename=codename, name=name)
        raise LookupError('No model in %s defines the permission %s.' % (app_label, value))

    def must(self, model, value):
        found = self.ref(model, value)
        if found is None:
            raise LookupError('%s has no row %r. Load the list it is in first.' % (model._meta.label_lower, value))
        return found

    def value(self, field, value):
        """What a file's value is in the database: a plain value, or for a link the row it names."""
        if not field.is_relation:
            return field.to_python(value)
        if field.many_to_many:
            return [self.must(field.related_model, item) for item in value]
        return None if value is None else self.must(field.related_model, value)

    def load_entry(self, entry):
        label, key = entry['model'], entry['key']
        model = self.apps.get_model(label)
        linked = []
        for row in entry['rows']:
            values = [row[name] for name in key]
            obj = self.find(model, values)
            fields = {name: model._meta.get_field(name) for name in row if name != 'pk'}
            plain = {name: field for name, field in fields.items() if not field.many_to_many}
            if obj is None:
                self.counts[label, 'missing' if self.check else 'added'] += 1
                if self.check:
                    self.lines.append('%s, %s: missing' % (label, values))
                    continue
                obj = model(**{name: self.value(field, row[name]) for name, field in plain.items()},
                            **({'pk': row['pk']} if 'pk' in row else {}))
                obj.save()
            else:
                self.compare(entry, obj, row, plain, values)
            linked.append((obj, row, values))
        # Links come once every row of the entry is there, since a list may link to itself.
        for obj, row, values in linked:
            for name in row:
                if name != 'pk' and model._meta.get_field(name).many_to_many:
                    self.link(label, obj, name, row[name], values)

    def compare(self, entry, obj, row, plain, values):
        """Fill a settings row's empty fields; with ``check``, list the fields that differ from the file."""
        label, differ = entry['model'], []
        for name, field in plain.items():
            if name in entry['key']:
                continue
            current = getattr(obj, field.attname)
            if field.is_relation and row[name] is not None:
                target = (self.ref if self.check else self.must)(field.related_model, row[name])
                if target is None:
                    differ.append(name)
                    continue
                wanted = target.pk
            elif field.is_relation:
                wanted = None
            else:
                wanted = field.to_python(row[name])
            if current == wanted:
                continue
            if self.check:
                differ.append(name)
            elif entry.get('fill_empty') and current in (None, ''):
                setattr(obj, field.attname, wanted)
                self.counts[label, 'filled'] += 1
        if differ:
            self.counts[label, 'different'] += 1
            self.lines.append('%s, %s: differs in %s' % (label, values, ', '.join(differ)))
        elif not self.check and entry.get('fill_empty'):
            obj.save()

    def link(self, label, obj, name, wanted, values):
        """Add the links of ``wanted`` that ``obj`` lacks; with ``check``, list them instead."""
        manager = getattr(obj, name)
        have = set(manager.values_list('pk', flat=True))
        field = obj._meta.get_field(name)
        if self.check:
            missing = [item for item in wanted if (getattr(self.ref(field.related_model, item), 'pk', None)) not in have]
            if missing:
                self.counts[label, 'different'] += 1
                self.lines.append('%s, %s: %s lacks %s' % (label, values, name, missing))
            return
        targets = [target for target in self.value(field, wanted) if target.pk not in have]
        if targets:
            manager.add(*targets)
            self.counts[label, 'links added'] += len(targets)


def load(apps=None, models=None, tier=INSTALLS, check=False):
    """Load the reference files into the database, all in one transaction, and return the loader, whose ``counts``
    say what it did. ``apps`` is a migration's registry (the real one by default), ``models`` limits the load to
    some lists, ``tier=EVERYWHERE`` loads only what tests get, and ``check`` changes nothing and lists what is missing
    or differs."""
    loader = Loader(apps or global_apps, check)
    with transaction.atomic():
        for entry in entries(tier, models):
            loader.load_entry(entry)
    return loader
