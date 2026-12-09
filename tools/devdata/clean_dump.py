"""
Make a dumpdata export loadable when it refers to models the loading code
does not have.

Some rows point at a model by its content type: edit history
(django-reversion's Version), the admin's log, and polymorphic events. A model
deleted long ago can still be named there, and ``loaddata`` cannot resolve it,
so it stops. For each such link this script either empties it, when the field
may be empty (the admin log keeps the entry, without its link), or leaves the
row out, when it may not (history of a model that no longer exists is of no
use). Groups and users likewise lose any permission the code does not define.
It reports every change. Everything else is copied as it is.

Run it from the folder of the code that will load the export, with that
code's virtualenv:

    python <lnldb>/tools/devdata/clean_dump.py prod.json prod-clean.json
"""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lnldb.settings')

import django  # noqa: E402

django.setup()

from django.apps import apps  # noqa: E402
from django.contrib.contenttypes.models import ContentType  # noqa: E402


def known(natural_key):
    """ Whether a natural-key content type, ``[app label, model]``, names a model here. """
    if not isinstance(natural_key, list) or len(natural_key) != 2:
        return True
    try:
        apps.get_model(natural_key[0], natural_key[1])
        return True
    except LookupError:
        return False


def content_type_fields(label, cache={}):
    """ The model's foreign keys to ContentType, as ``[(name, may be empty)]``. """
    if label not in cache:
        model = apps.get_model(label)
        cache[label] = [(field.name, field.null) for field in model._meta.fields
                        if field.is_relation and field.related_model is ContentType]
    return cache[label]


def defined_permissions():
    """
    Every permission this code defines, as natural keys ``(codename, app, model)``.

    Read from the models rather than a database, because the database the
    export will load into may not have been migrated yet. A group or user can
    still hold a permission the production database kept for a model or a
    ``Meta.permissions`` entry long gone (``change_officerimg``, say), and
    loaddata cannot resolve it.
    """
    from django.contrib.auth.management import _get_all_permissions
    keys = set()
    for model in apps.get_models():
        opts = model._meta
        for codename, _name in _get_all_permissions(opts):
            keys.add((codename, opts.app_label, opts.model_name))
    return keys


def main(source, target):
    with open(source, encoding='utf-8') as handle:
        rows = json.load(handle)
    kept, dropped, emptied = [], Counter(), Counter()
    permissions = defined_permissions()
    stale_permissions = Counter()
    for row in rows:
        for name in ('permissions', 'user_permissions'):
            held = row['fields'].get(name)
            if row['model'] in ('auth.group', 'accounts.user') and isinstance(held, list):
                still = [key for key in held if tuple(key) in permissions]
                for key in held:
                    if tuple(key) not in permissions:
                        stale_permissions['.'.join(key[1:]) + ':' + key[0]] += 1
                row['fields'][name] = still
        keep = True
        for name, nullable in content_type_fields(row['model']):
            value = row['fields'].get(name)
            if value is None or known(value):
                continue
            missing = '.'.join(value)
            if nullable:
                row['fields'][name] = None
                emptied[(row['model'], missing)] += 1
            else:
                dropped[(row['model'], missing)] += 1
                keep = False
                break
        if keep:
            kept.append(row)
    with open(target, 'w', encoding='utf-8') as handle:
        json.dump(kept, handle)
    print('Kept %d of %d rows.' % (len(kept), len(rows)))
    for (model, missing), count in sorted(dropped.items()):
        print('Left out %d %s rows about %s, which this code does not have.'
              % (count, model, missing))
    for (model, missing), count in sorted(emptied.items()):
        print('Kept %d %s rows about %s without their link to it.' % (count, model, missing))
    for permission, count in sorted(stale_permissions.items()):
        print('Took %s, which this code does not define, from %d group(s) or user(s).'
              % (permission, count))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
