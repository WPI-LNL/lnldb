"""Production's events, clients, categories and crew moved into the new columns and tables, before 0023 drops the old
ones. A new database has no rows here, so this does nothing there and makes no reference rows: the club's lists come
from ``manage.py load_reference``. Where a move needs a list's rows (kinds, client categories, terms) it makes them
itself, from copies below of what the reference files held when it was written, so a later change to the files or the
loader can't change what it does.

The steps, each from the migration that first did it before the collapse (``docs/plans/dev-data.md``):

- categories get their order, the activation tick, the projection mark and their purpose, by name (0023, 0025, 0105);
- every event gets a kind and a visibility from its old flags (0025);
- every event gets a status from its old flags and word, with entries in the status log, dated and signed from the old
  columns where they say when and by whom (0028, 0044);
- every old crew chief row becomes a crew chief row of the new shape: one per person and department, with the setup
  time as call time (0036, 0046, 0056, 0061, 0063);
- discounts an event earned by what it booked are marked automatic (0042);
- every client gets a category from its old personal tick and Workday fund, and US phone numbers are written one way
  (0072, 0094);
- office hours of people still on exec go in today's term, and the others are deleted (0081);
- permissions the code renamed get their new names, since Django names a permission only when it makes it (0096,
  0104, 0111).

Going back changes no row: 0023 going back gives the old columns and tables back empty or at their defaults.
"""
import datetime
import re

from django.db import migrations
from django.utils import timezone

BATCH = 500


#: The kinds and client categories as ``events/reference.json`` gave them on 2026-12-29, every field, since the load
#: later finds each by its name and fills nothing in.
_KIND = dict(active=True, billable=True, needs_crew=True, client_facing=True, checkin_allowed=True,
             counts_for_activity=True, times_required=True, counts_in_stats=True, needs_cc_report=True,
             priced_by_gear=False, subtype_required=False, quote_terms='', default_visibility='members',
             default_start=None, default_end=None, default_lnl_own=False)
KINDS = {
    'Event': dict(_KIND, order=10, purpose='default', default_visibility='public'),
    'Film': dict(_KIND, order=20, purpose='film', default_visibility='public', default_start=datetime.time(20),
                 default_end=datetime.time(23), default_lnl_own=True),
    'Rental': dict(_KIND, order=30, purpose='', needs_crew=False, needs_cc_report=False, priced_by_gear=True,
                   quote_terms='The renter is responsible for all equipment from pick-up until it is returned to Lens '
                               'and Lights, and will be charged to repair or replace anything lost, stolen or damaged '
                               'in that time.'),
    'Internal': dict(_KIND, order=40, purpose='', billable=False, client_facing=False, needs_cc_report=False,
                     subtype_required=True),
    'Placeholder': dict(_KIND, order=50, purpose='not-ours', billable=False, needs_crew=False, client_facing=False,
                        checkin_allowed=False, counts_for_activity=False, times_required=False, counts_in_stats=False,
                        needs_cc_report=False),
    'Test / Joke': dict(_KIND, order=60, purpose='test', billable=False, client_facing=False,
                        counts_for_activity=False, times_required=False, counts_in_stats=False, needs_cc_report=False),
}
CLIENT_CATEGORIES = {
    'WPI Student Organization': dict(order=1, expects_sga_funding=True, counts_as='student_org'),
    'WPI Department': dict(order=2, expects_sga_funding=False, counts_as='department'),
    'External': dict(order=3, expects_sga_funding=False, counts_as='external'),
    'Joke/Test': dict(order=4, expects_sga_funding=False, counts_as=''),
    'LNL itself': dict(order=5, expects_sga_funding=False, counts_as='internal'),
}
#: WPI's terms from fall 2026 to spring 2028, from ``events/data/wpi_terms.csv``: one of them is on during the deploy.
TERMS = (
    ('A', 2026, datetime.date(2026, 8, 20), datetime.date(2026, 10, 9)),
    ('B', 2026, datetime.date(2026, 10, 19), datetime.date(2026, 12, 11)),
    ('C', 2027, datetime.date(2027, 1, 13), datetime.date(2027, 3, 5)),
    ('D', 2027, datetime.date(2027, 3, 15), datetime.date(2027, 5, 5)),
    ('A', 2027, datetime.date(2027, 8, 19), datetime.date(2027, 10, 8)),
    ('B', 2027, datetime.date(2027, 10, 18), datetime.date(2027, 12, 10)),
    ('C', 2028, datetime.date(2028, 1, 12), datetime.date(2028, 3, 3)),
    ('D', 2028, datetime.date(2028, 3, 13), datetime.date(2028, 5, 3)),
)


def make_rows(apps, label, rows):
    model = apps.get_model(*label.split('.'))
    for name, values in rows.items():
        model.objects.get_or_create(name=name, defaults=values)


# Categories ------------------------------------------------------------------------------------------------------

ORDER = {'Lighting': 10, 'Sound': 20, 'Projection': 30, 'Rigging': 40, 'Power': 50, 'Misc': 90}
REQUIRED = ('Lighting', 'Sound', 'Projection')
PURPOSES = {'Lighting': 'lighting', 'Sound': 'sound', 'Projection': 'projection', 'Rigging': 'rigging', 'Power': 'power',
            'Misc': 'misc'}


def categories(apps, schema_editor):
    # Compared here, not in the database: MariaDB takes "lighting" for "Lighting", which the code never did.
    for category in apps.get_model('events', 'Category').objects.all():
        name = category.name
        category.order = ORDER.get(name, category.order)
        category.required_for_activation = name in REQUIRED
        category.is_projection = category.is_projection or name == 'Projection'
        category.purpose = PURPOSES.get(name, '')
        category.save(update_fields=['order', 'required_for_activation', 'is_projection', 'purpose'])


# Kinds and visibility --------------------------------------------------------------------------------------------

def films(apps):
    """The ids of events with at least one projection service and no other kind of service."""
    ServiceInstance = apps.get_model('events', 'ServiceInstance')
    Event = apps.get_model('events', 'Event')
    booked = ServiceInstance.objects.values_list('event_id', flat=True)
    current = set(booked.filter(service__category__name='Projection'))
    current -= set(booked.exclude(service__category__name='Projection'))
    old = Event._base_manager.filter(projection__isnull=False, lighting__isnull=True, sound__isnull=True)
    mixed = Event._base_manager.filter(otherservices__isnull=False) \
        .exclude(otherservices__category__name='Projection').values_list('pk', flat=True)
    return current | (set(old.values_list('pk', flat=True)) - set(mixed))


def kinds(apps, schema_editor):
    """A test event is Test / Joke, one whose every service is projection a Film, and the rest Event. Visibility, in
    this order: a test is Officers, a sensitive event Involved, one not approved Officers, the rest Public. Tests and
    sensitive events count as set by hand, so confirming one never shows it."""
    events = apps.get_model('events', 'BaseEvent')._base_manager
    if not events.exists():
        return
    make_rows(apps, 'events.eventkind', KINDS)
    EventKind = apps.get_model('events', 'EventKind')
    ids = {name: EventKind.objects.get(name=name).pk for name in ('Event', 'Film', 'Test / Joke')}
    events.update(kind_id=ids['Event'])
    found = sorted(films(apps))
    for start in range(0, len(found), BATCH):
        events.filter(pk__in=found[start:start + BATCH]).update(kind_id=ids['Film'])
    events.filter(test_event=True).update(kind_id=ids['Test / Joke'])
    events.filter(test_event=True).update(visibility='officers', visibility_by_hand=True)
    events.filter(test_event=False, sensitive=True).update(visibility='involved', visibility_by_hand=True)
    events.filter(test_event=False, sensitive=False, approved=False).update(visibility='officers')
    events.filter(test_event=False, sensitive=False, approved=True).update(visibility='public')


# Statuses and the status log -------------------------------------------------------------------------------------

WORDS = {'Pre-Request': 'expected', 'Incoming': 'accepted', 'Confirmed': 'confirmed', 'Post Event': 'happened'}
GIVEN = 'Set by migration'
CLOSED_HERE = 'closed by migration'
FROM_BEFORE = 'From before statuses.'
#: A change the old site made to the column and the log a moment apart.
SAME = datetime.timedelta(minutes=1)
STEPS = (('approved', 'confirmed'), ('reviewed', 'reviewed'), ('closed', 'closed'), ('cancelled', 'cancelled'))


def denied_events(apps):
    """The ids of events with a Deny in their history."""
    Version = apps.get_model('reversion', 'Version')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    types = ContentType.objects.filter(app_label='events', model__in=('baseevent', 'event', 'event2019'))
    ids = Version.objects.filter(content_type__in=types, revision__comment__startswith='Denied') \
        .values_list('object_id', flat=True)
    return {int(pk) for pk in ids if str(pk).isdigit()}


def status_of(event, denied, now):
    """``(status, status before it)`` from one event's old fields. The flags decide, in this order, and the old word
    only for an event with no flag, since most words aren't one of the five or contradict the flags."""
    word = WORDS.get(event['event_status'], 'requested')
    if event['cancelled']:
        before = 'confirmed' if event['approved'] else word if word in ('expected', 'accepted') else 'requested'
        if event['pk'] in denied or (event['closed'] and not event['approved']):
            return 'declined', before
        return 'cancelled', before
    if event['closed']:
        return 'closed', ''
    if event['reviewed']:
        return 'reviewed', ''
    if event['approved']:
        return ('happened' if event['datetime_end'] < now else 'confirmed'), ''
    return word, ''


def statuses(apps, schema_editor):
    """Every event's status, and one log entry for it. A 2012 event still open is closed. Then each entry takes the
    date and person the old columns give for that step, and the steps before it get entries of their own."""
    events = apps.get_model('events', 'BaseEvent')._base_manager
    StatusChange = apps.get_model('events', 'StatusChange')
    now = timezone.now()
    denied = denied_events(apps)
    old_style = set(apps.get_model('events', 'Event')._base_manager.values_list('pk', flat=True))
    by_status, log, closing = {}, [], []
    flags = ('approved', 'reviewed', 'closed', 'cancelled')
    for event in events.values('pk', 'event_status', 'datetime_end', *flags):
        status, before = status_of(event, denied, now)
        by_status.setdefault(status, []).append(event['pk'])
        was = ', '.join(name for name in flags if event[name]) or 'no flags'
        log.append(StatusChange(event_id=event['pk'], at=now, from_state=before, to_state=status,
                                note='%s from: %s / %s' % (GIVEN, event['event_status'] or 'no word', was)))
        if event['pk'] in old_style and status not in ('closed', 'cancelled', 'declined'):
            closing.append(event['pk'])
            log.append(StatusChange(event_id=event['pk'], at=now, from_state=status, to_state='closed',
                                    note=CLOSED_HERE))

    def update(pks, **values):
        for start in range(0, len(pks), BATCH):
            events.filter(pk__in=pks[start:start + BATCH]).update(**values)
    for status, pks in by_status.items():
        update(pks, state=status)
    update(closing, state='closed', closed=True, closed_on=now, closed_by=None)
    StatusChange.objects.bulk_create(log, batch_size=BATCH)

    entries_of = {}
    for change in StatusChange.objects.only('pk', 'event_id', 'at', 'by_id', 'to_state', 'note').order_by('at'):
        entries_of.setdefault(change.event_id, []).append(change)
    new, dated = [], []
    columns = [name + end for name, _ in STEPS for end in ('', '_on', '_by')]
    for event in events.values('pk', 'state', *columns).iterator():
        entries = entries_of.get(event['pk'], [])
        for name, state in STEPS:
            at, by = event[name + '_on'], event[name + '_by']
            if not event[name] or at is None:
                continue
            if name == 'closed' and event['cancelled']:
                continue  # how a declined event was marked; its cancelled column says when
            if name == 'cancelled' and event['state'] == 'declined':
                state = 'declined'
            given = next((entry for entry in entries if entry.to_state == state and entry.note.startswith(GIVEN)), None)
            if given is not None:
                given.at, given.by_id = at, by
                given.note = FROM_BEFORE + ' ' + given.note
                dated.append(given)
            elif not any(entry.to_state == state and abs(entry.at - at) < SAME for entry in entries):
                new.append(StatusChange(event_id=event['pk'], at=at, by_id=by, from_state='', to_state=state,
                                        note=FROM_BEFORE))
    StatusChange.objects.bulk_update(dated, ['at', 'by', 'note'], batch_size=BATCH)
    StatusChange.objects.bulk_create(new, batch_size=BATCH)


# Crew ------------------------------------------------------------------------------------------------------------

def crew(apps, schema_editor):
    """One crew chief row per person, event and department, from the old crew chief rows. A person's rows on one
    event all take the earliest of their setup times as call time. The old rows' setup places are not kept, as the
    crew rows' notes were not before the collapse."""
    Position = apps.get_model('events', 'Position')
    PositionArea = apps.get_model('events', 'PositionArea')
    sort_key = {c.pk: (c.order, c.name) for c in apps.get_model('events', 'Category').objects.all()}
    people = {}
    for event, person, category, start in apps.get_model('events', 'EventCCInstance').objects.order_by('pk') \
            .values_list('event_id', 'crew_chief_id', 'category_id', 'setup_start'):
        people.setdefault((event, person), []).append((category, start))
    for (event, person), rows in people.items():
        call_time = min((start for _, start in rows if start is not None), default=None)
        for category in sorted(dict.fromkeys(category for category, _ in rows), key=lambda pk: sort_key[pk]):
            position = Position.objects.create(event_id=event, person_id=person, tier='chief', call_time=call_time)
            PositionArea.objects.create(position=position, category_id=category)


# Discounts -------------------------------------------------------------------------------------------------------

def discounts(apps, schema_editor):
    """A discount an event has and earned by what it booked came from the automatic rule. One it hasn't earned was
    ticked by hand, or is left from a service since removed: those stay for an officer to look at."""
    EventDiscount = apps.get_model('events', 'EventDiscount')
    ServiceInstance = apps.get_model('events', 'ServiceInstance')
    for discount in apps.get_model('events', 'Discount').objects.all():
        needs = set(discount.required_categories.values_list('pk', flat=True))
        if not needs:
            continue
        booked = {}
        for event, category in ServiceInstance.objects.filter(
                event__in=EventDiscount.objects.filter(discount=discount).values('event')).order_by().values_list(
                'event', 'service__category'):
            booked.setdefault(event, set()).add(category)
        earned = [event for event, categories in booked.items() if needs <= categories]
        for start in range(0, len(earned), BATCH):
            EventDiscount.objects.filter(discount=discount, event__in=earned[start:start + BATCH]).update(automatic=True)


# Clients ---------------------------------------------------------------------------------------------------------

STUDENT_ORG_FUND = 810
#: A copy of data.phones.tidy as it was, so a later change to it can't change what this does.
PLAIN = re.compile(r'\s*(\+\s*1)?[\d\s().-]+')


def tidy(text):
    if not text or not PLAIN.fullmatch(text):
        return text
    digits = re.sub(r'\D', '', text)
    if len(digits) == 11 and digits[0] == '1':
        digits = digits[1:]
    if len(digits) != 10:
        return text
    return '(%s) %s-%s' % (digits[:3], digits[3:6], digits[6:])


def clients(apps, schema_editor):
    """A client marked personal is External. Otherwise its Workday fund decides: 810, the student organization fund,
    is a WPI Student Organization and any other a WPI Department. One with neither stays blank for officers."""
    Organization = apps.get_model('events', 'Organization')
    if not Organization.objects.exists():
        return
    make_rows(apps, 'events.clientcategory', CLIENT_CATEGORIES)
    named = {c.name: c for c in apps.get_model('events', 'ClientCategory').objects.all()}
    Organization.objects.filter(category__isnull=True, personal=True).update(category=named['External'])
    blank = Organization.objects.filter(category__isnull=True)
    blank.filter(workday_fund=STUDENT_ORG_FUND).update(category=named['WPI Student Organization'])
    blank.filter(workday_fund__isnull=False).exclude(workday_fund=STUDENT_ORG_FUND) \
        .update(category=named['WPI Department'])
    for pk, phone in Organization.objects.exclude(phone='').values_list('pk', 'phone'):
        if tidy(phone) != phone:
            Organization.objects.filter(pk=pk).update(phone=tidy(phone))


# Office hours ----------------------------------------------------------------------------------------------------

def office_hours(apps, schema_editor):
    """Office hours of people still on exec go to the term whose classes are on today, or the next to start; the
    others are deleted."""
    OfficeHour, Term = apps.get_model('events', 'OfficeHour'), apps.get_model('events', 'Term')
    OfficeHour.objects.filter(officer__exec_position__isnull=True).delete()
    if not OfficeHour.objects.exists():
        return
    for letter, year, start, end in TERMS:
        Term.objects.get_or_create(term=letter, year=year, defaults={'classes_start': start, 'classes_end': end})
    today = datetime.date.today()
    terms = Term.objects.exclude(term__in=('E1', 'E2')).order_by('classes_start')
    term = (terms.filter(classes_start__lte=today, classes_end__gte=today).first()
            or terms.filter(classes_start__gt=today).first()
            or terms.filter(classes_start__lte=today).last())
    if term is not None:
        OfficeHour.objects.filter(term__isnull=True).update(term=term)


# Permission names ------------------------------------------------------------------------------------------------

def permission_names(apps, schema_editor):
    """Each permission a model declares gets the name the code gives it now, wherever it has another."""
    Permission = apps.get_model('auth', 'Permission')
    for config in apps.get_app_configs():
        for model in config.get_models():
            for codename, name in model._meta.permissions:
                Permission.objects.filter(content_type__app_label=config.label,
                                          content_type__model=model._meta.model_name, codename=codename) \
                    .exclude(name=name).update(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('reversion', '0001_squashed_0004_auto_20160611_1202'),
        ('events', '0021_new_tables_and_columns'),
        # Every other app's new models and names, for permission_names.
        ('accounts', '0015_new_tables_and_columns'),
        ('data', '0010_new_tables'),
        ('devices', '0014_drop_mdm'),
        ('emails', '0007_letters'),
        ('finance', '0002_new_tables_and_columns'),
        ('meetings', '0003_new_tables_and_columns'),
        ('members', '0006_new_columns'),
        ('projection', '0008_new_tables_and_columns'),
    ]

    operations = [migrations.RunPython(step, migrations.RunPython.noop) for step in (
        categories, kinds, statuses, crew, discounts, clients, office_hours, permission_names)]
