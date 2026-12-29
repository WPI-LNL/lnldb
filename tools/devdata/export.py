"""
Write each app's ``reference.json``, the club's lists that ``manage.py
load_reference`` loads, from a copy of production.

What it takes is the allow-list below: per model, the fields that find a row
(its key), the fields taken, which rows, and the tier. What it doesn't name is
never read. People, accounts, clients, events, bills, prices, price lists,
sessions and history are never named.

Then it checks for leaks: every string it would write is compared with the
names, usernames, email addresses and phone numbers of the people in the
database it read, and the names, addresses and worktags of the clients, word
by word (words of 4 or more letters). It lists each hit as "model, key: the
text", never which person or client matched, and writes nothing while a hit is
not accepted. A hit that is public (a room named after someone, a common word
that is also someone's name) is accepted by adding the text, with each line
break written as \\n (and \\r), as a line of ``tools/devdata/accepted.txt``.

The maintainer runs it on a SQLite copy made from a dump, from the lnldb
folder, with the virtualenv. It opens the file read-only:

    python tools/devdata/export.py runtime/lnldb.db

Read the files' diff before committing them.
"""
import json
import os
import re
import sys
from collections import namedtuple
from pathlib import Path

# The tests import the allow-list, under Django already set up.
if __name__ == '__main__':
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        sys.exit(__doc__)
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lnldb.settings')
    os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.abspath(sys.argv[1]).replace('\\', '/')

    import django

    django.setup()

from django.apps import apps  # noqa: E402
from django.contrib.auth.management import _get_all_permissions  # noqa: E402
from django.core.serializers.json import DjangoJSONEncoder  # noqa: E402
from django.db import connection  # noqa: E402
from django.db.models import Q  # noqa: E402

from data.reference import APPS, EVERYWHERE, INSTALLS, ROOT  # noqa: E402

#: ``rows`` is a filter for the rows taken (all when None); ``links`` filters a many-to-many field's targets; ``fixed``
#: holds values written in every row instead of the database's, for a field that must have one; ``skip_clients``
#: leaves out a row whose key names a client.
Spec = namedtuple('Spec', 'model key fields tier rows links fill_empty note fixed skip_clients',
                  defaults=(None, None, False, None, None, False))

#: Home sections today's migrations make on every database; the others are made only beside an officer position.
SEEDED_SECTIONS = ('checkin', 'owed', 'next', 'meeting', 'chief', 'approve', 'requests', 'money', 'term', 'soon',
                   'radios')
#: The grants accounts 0028 gives Repeater Manager on every database. Production's other grants come with installs.
REPEATER_GRANTS = Q(codename__in=('use_radio', 'edit_mdc', 'view_member'))
SURVEY = ['text', 'short_label', 'type', 'choices', 'area', 'skip_if_free', 'active', 'order', 'old_field']
KIND = ['name', 'order', 'active', 'purpose', 'billable', 'needs_crew', 'client_facing', 'checkin_allowed',
        'counts_for_activity', 'times_required', 'counts_in_stats', 'needs_cc_report', 'priced_by_gear',
        'subtype_required', 'quote_terms', 'default_visibility', 'default_start', 'default_end', 'default_lnl_own']
CLUB = ['chiefs_needed_lists', 'phone', 'care_of', 'street', 'city', 'zip_code', 'repeater_guidelines_url',
        'privacy_url', 'opt_out_url', 'photos_url', 'slack_url', 'callers_note', 'stage_note']
SECTION = ['key', 'active', 'order', 'groups', 'role_groups', 'positions']

SPECS = [
    # events
    Spec('events.building', ['name'], ['name', 'shortname'], INSTALLS),
    Spec('events.location', ['building', 'name'],
         ['building', 'name', 'setup_only', 'show_in_wo_form', 'available_for_meetings', 'holds_equipment'], INSTALLS,
         Q(show_in_wo_form=True) | Q(available_for_meetings=True) | Q(holds_equipment=True)),
    Spec('events.category', ['name'], ['name', 'order', 'purpose', 'required_for_activation', 'is_projection'],
         INSTALLS),
    Spec('events.service', ['longname'],
         ['longname', 'category', 'help_desc', 'enabled_event2012', 'enabled_event2019'], INSTALLS,
         Q(enabled_event2019=True)),
    # An extra must have a cost, and prices are never committed: a new install's are 0 until an officer sets them.
    Spec('events.extra', ['name'], ['name', 'category', 'desc', 'checkbox', 'services'], INSTALLS, Q(disappear=False),
         {'services': Q(enabled_event2019=True)}, fixed={'cost': '0.00'}),
    # Their amounts are on each price list (FeePrice, DiscountPrice), which is never committed.
    Spec('events.fee', ['name'], ['name', 'categories'], INSTALLS),
    # A discount named after a client stays out (the maintainer, 2026-12-28).
    Spec('events.discount', ['name'], ['name', 'categories', 'required_categories'], INSTALLS, skip_clients=True),
    Spec('events.eventkind', ['name'], KIND, EVERYWHERE),
    Spec('events.eventsubtype', ['kind', 'name'], ['kind', 'name', 'order', 'active', 'default_visibility'],
         EVERYWHERE),
    Spec('events.locationrole', ['name'], ['name', 'order', 'purpose'], EVERYWHERE),
    Spec('events.clientcategory', ['name'], ['name', 'order', 'expects_sga_funding', 'counts_as'], EVERYWHERE),
    Spec('events.surveyquestion', ['old_field'], SURVEY, EVERYWHERE),
    # Categories are installs only, so a question's category is filled in there.
    Spec('events.surveyquestion', ['old_field'], ['old_field', 'category'], INSTALLS, Q(category__isnull=False),
         fill_empty=True),
    Spec('events.reportprompt', ['text'], ['text', 'order'], EVERYWHERE),
    Spec('events.callquestion', ['call', 'option', 'text'],
         ['call', 'option', 'text', 'kind', 'choices', 'required', 'order', 'active', 'per_event'], EVERYWHERE,
         Q(call=None, option=None)),
    Spec('events.eventrules', ['pk'], None, EVERYWHERE, fill_empty=True),
    # finance
    Spec('finance.spendcategory', ['slug'], None, EVERYWHERE),
    Spec('finance.partitioncode', ['code'], None, EVERYWHERE),
    Spec('finance.fundsource', ['slug'], None, EVERYWHERE),
    Spec('finance.revenuesource', ['slug'], None, EVERYWHERE),
    Spec('finance.suggestionrule', ['match_field', 'pattern', 'spend_category'], None, EVERYWHERE),
    Spec('finance.workdayfund', ['number'], None, EVERYWHERE),
    Spec('finance.financesettings', ['pk'], None, EVERYWHERE, fill_empty=True),
    # analytics
    Spec('analytics.chargekind', ['name'], None, EVERYWHERE),
    Spec('analytics.equipmenttype', ['name'], ['name', 'order', 'purpose', 'replace_percent', 'notes', 'goes_with'],
         EVERYWHERE),
    Spec('analytics.chargerule', ['order'], None, EVERYWHERE,
         note='A rule has no name, so it is found by its order. Renumbering the rules makes the load add them again.'),
    # meetings, projection, members
    Spec('meetings.meetingtype', ['name'],
         ['name', 'public_name', 'public_order', 'public_calendar', 'notice_hours', 'is_gbm', 'archived'], INSTALLS),
    Spec('projection.pitlevel', ['name_short'], ['name_short', 'name_long', 'ordering', 'purpose'], INSTALLS),
    Spec('members.trainingtype', ['name'], ['name', 'external', 'description', 'authorizes_above_stage'], INSTALLS),
    # accounts
    Spec('accounts.officer', ['title'], ['title', 'order', 'stands_in_for'], INSTALLS),
    Spec('auth.group', ['name'], ['name', 'permissions'], EVERYWHERE, Q(name='Repeater Manager'),
         {'permissions': REPEATER_GRANTS}),
    Spec('auth.group', ['name'], ['name', 'permissions'], INSTALLS, ~Q(name='test')),
    Spec('accounts.grouprole', ['role', 'group'], ['role', 'group'], EVERYWHERE, Q(group__name='Repeater Manager')),
    Spec('accounts.grouprole', ['role', 'group'], ['role', 'group'], INSTALLS, ~Q(group__name='Repeater Manager')),
    Spec('accounts.membershipsettings', ['pk'], None, INSTALLS, fill_empty=True),
    # data
    Spec('data.quicklink', ['url'], ['name', 'url', 'icon', 'colour', 'order'], EVERYWHERE,
         note='Without "active": the seed hides a link for a group that is missing, as on the test database.'),
    Spec('data.quicklink', ['url'], ['url', 'groups'], INSTALLS, Q(groups__isnull=False)),
    Spec('data.homesection', ['key'], SECTION[:5], EVERYWHERE, Q(key__in=SEEDED_SECTIONS)),
    Spec('data.homesection', ['key'], ['key', 'positions'], INSTALLS,
         Q(key__in=SEEDED_SECTIONS, positions__isnull=False)),
    Spec('data.homesection', ['key'], SECTION, INSTALLS, ~Q(key__in=SEEDED_SECTIONS)),
    Spec('data.clubdetails', ['pk'], CLUB, EVERYWHERE, fill_empty=True,
         note="The club's email addresses are left out: a new install gets the fields' defaults."),
    # emails
    Spec('emails.letter', ['key'], ['key', 'subject', 'body'], EVERYWHERE),
]
KEYS = {spec.model: spec.key for spec in SPECS}
NEVER = re.compile(r'(^|_)(price|cost|user|password|email)(_|$)')


def defined(permission):
    """Whether the code defines this permission, for a model it still has."""
    try:
        model = permission.content_type.model_class()
    except LookupError:
        return False
    return model is not None and permission.codename in dict(_get_all_permissions(model._meta))


def ref(obj):
    """How the file names a row: ``app_label.codename`` for a permission, otherwise its key values."""
    if obj._meta.label_lower == 'auth.permission':
        return '%s.%s' % (obj.content_type.app_label, obj.codename)
    return [obj.pk if name == 'pk' else value(obj, obj._meta.get_field(name)) for name in KEYS[obj._meta.label_lower]]


def value(obj, field, links=None):
    if field.many_to_many:
        targets = getattr(obj, field.name).filter(links or Q())
        if field.related_model._meta.label_lower == 'auth.permission':
            targets = [target for target in targets.select_related('content_type') if defined(target)]
        return sorted((ref(target) for target in targets), key=str)
    if field.is_relation:
        target = getattr(obj, field.name)
        return None if target is None else ref(target)
    return field.value_from_object(obj)


def export(spec, report):
    """The file entry of one spec, and its strings for the leak check as ``(where, text)``."""
    model = apps.get_model(spec.model)
    names = spec.fields or [f.name for f in model._meta.concrete_fields if not f.primary_key]
    assert not any(NEVER.search(name) for name in names), spec.model
    rows, seen, texts = [], {}, []
    query = model._base_manager.filter(spec.rows or Q()).distinct().order_by('pk')
    for obj in query:
        row = {'pk': obj.pk} if spec.key == ['pk'] else {}
        row.update((name, value(obj, model._meta.get_field(name), (spec.links or {}).get(name))) for name in names)
        row.update(spec.fixed or {})
        key = json.dumps([row[name] for name in spec.key], cls=DjangoJSONEncoder, ensure_ascii=False)
        if spec.skip_clients and names_a_client(key):
            report.append('%s: a row naming a client is left out.' % spec.model)
            continue
        if key in seen:
            seen[key] += 1
            continue
        seen[key] = 1
        rows.append(row)
        texts += [('%s, %s' % (spec.model, key), row[name]) for name in names if isinstance(row[name], str)]
    for key, count in seen.items():
        if count > 1:
            report.append('%s, %s: %d rows share this key; written once.' % (spec.model, key, count))
    # A row naming another of its own model comes after it, so the load finds it (one level, as officers' titles).
    self_links = [f.name for f in model._meta.concrete_fields if f.is_relation and f.related_model is model]
    rows.sort(key=lambda row: any(row.get(name) for name in self_links))
    entry = {'model': spec.model, 'key': spec.key, 'tier': spec.tier}
    if spec.fill_empty:
        entry['fill_empty'] = True
    if spec.note:
        entry['note'] = spec.note
    entry['rows'] = rows
    return entry, texts


def names_a_client(text):
    """Whether ``text`` holds a client's name or short name as whole words, case ignored."""
    clients = apps.get_model('events', 'Organization')._base_manager.values_list('name', 'shortname')
    return any(re.search(r'\b%s\b' % re.escape(name), text, re.I) for row in clients for name in row if name)


def private_words():
    """What a string must not hold, lowercase: the words (4 letters or more) of people's names and usernames, the
    names of clients, and every email address, its part before the @, phone number and client worktag."""
    words, names = set(), set()
    people = apps.get_model('accounts', 'User')._base_manager.values_list(
        'first_name', 'last_name', 'nickname', 'username', 'email', 'phone')
    clients = apps.get_model('events', 'Organization')._base_manager.values_list(
        'name', 'shortname', 'email', 'exec_email', 'email_exec', 'email_normal', 'phone', 'worktag')
    for index, row in enumerate(list(people) + list(clients)):
        for column, text in enumerate(row):
            text = str(text or '').lower().strip()
            if index >= len(people) and column < 2:
                # A client's name is matched whole: its words alone ("student", "office") are everywhere.
                names.update([text] if len(text) >= 4 else [])
                continue
            words.update(re.findall(r'[a-z]{4,}', text) if column < 4 and index < len(people) else [])
            for address in re.findall(r'[\w.+-]+@[\w.-]+', text):
                words.update((address, address.split('@')[0]))
            digits = re.sub(r'\D', '', text)
            words.update([digits] if len(digits) >= 7 else [])
            words.update([text] if column == 7 and index >= len(people) and text else [])
    return words, names


def leaks(texts, words, names):
    """The ``(where, text)`` of every exported string, once each, holding one of ``words`` as a whole word or one
    of ``names`` as whole words."""
    pattern = '|'.join(r'(?<!\w)%s(?!\w)' % re.escape(name) for name in sorted(names, key=len, reverse=True))
    whole = re.compile(pattern or '(?!)')
    seen = set()
    for where, text in texts:
        if text in seen:
            continue
        seen.add(text)
        lower = text.lower()
        found = set(re.findall(r'[a-z]{4,}', lower)) | set(re.findall(r'[\w.+-]+@[\w.-]+', lower))
        found |= {re.sub(r'\D', '', run) for run in re.findall(r'\d[\d ().-]{5,}\d', lower)}
        found |= set(re.findall(r'[\w-]+', lower))
        if found & words or whole.search(lower):
            yield where, text


def one_line(text):
    return text.replace('\r', '\\r').replace('\n', '\\n')


def main():
    # Read-only, so the export can never change the copy it reads.
    connection.settings_dict['NAME'] = 'file:%s?mode=ro' % connection.settings_dict['NAME']
    print('Reading %s' % connection.settings_dict['NAME'])
    files, texts, report = {}, [], []
    for spec in SPECS:
        entry, found = export(spec, report)
        # Groups go in accounts' file; every other list in its own app's.
        files.setdefault('accounts' if spec.model.startswith('auth.') else spec.model.split('.')[0], []).append(entry)
        texts += found
    assert set(files) <= set(APPS), set(files) - set(APPS)
    for line in report:
        print(line)
    accepted_file = Path(__file__).with_name('accepted.txt')
    accepted = set(accepted_file.read_text(encoding='utf-8').splitlines()) if accepted_file.exists() else set()
    hits = [(where, text) for where, text in leaks(texts, *private_words())
            if one_line(text) not in accepted]
    for where, text in hits:
        print('%s: %s' % (where, one_line(text)))
    if hits:
        sys.exit('%d strings hold a word of a person or client. Nothing written. Add each one that is public to %s.'
                 % (len(hits), accepted_file))
    for app, entries in files.items():
        path = ROOT / app / 'reference.json'
        path.write_text(json.dumps(entries, cls=DjangoJSONEncoder, ensure_ascii=False, indent=1) + '\n',
                        encoding='utf-8')
        print('Wrote %s: %d rows' % (path.relative_to(ROOT), sum(len(entry['rows']) for entry in entries)))


if __name__ == '__main__':
    main()
