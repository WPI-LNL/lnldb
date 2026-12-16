"""WPI's 2026 to 2027 academic calendar: its six terms, and the days that change classes as public calendar notes (holidays,
wellness days, alternate schedules, advising and showcase days, commencement). Grades-due dates are left out: they don't
touch events. The term starts and ends and the breaks are drawn from the terms, so they aren't notes.

It also lets officers add, change and delete terms, as 0070 did for calendar notes. Rolling back removes exactly these
rows and permissions; a note already there with the same title and day is left alone both ways.
"""
import datetime

from django.db import migrations

D = datetime.date

TERMS = (
    ('A', 2026, D(2026, 8, 20), D(2026, 10, 9)),
    ('B', 2026, D(2026, 10, 19), D(2026, 12, 11)),
    ('C', 2027, D(2027, 1, 13), D(2027, 3, 5)),
    ('D', 2027, D(2027, 3, 15), D(2027, 5, 5)),
    ('E1', 2027, D(2027, 5, 20), D(2027, 6, 25)),
    ('E2', 2027, D(2027, 7, 6), D(2027, 8, 9)),
)

NOTES = (
    ('Labor Day (no classes)', D(2026, 9, 7), D(2026, 9, 7)),
    ('Monday schedule', D(2026, 9, 10), D(2026, 9, 10)),
    ('Wellness Day (no classes)', D(2026, 9, 25), D(2026, 9, 25)),
    ('Wellness Day / Election Day (no classes)', D(2026, 11, 3), D(2026, 11, 3)),
    ('Thanksgiving Break (no classes)', D(2026, 11, 25), D(2026, 11, 27)),
    ('Reading / Makeup Day', D(2026, 12, 7), D(2026, 12, 7)),
    ('Monday schedule', D(2027, 1, 13), D(2027, 1, 13)),
    ('Martin Luther King, Jr. Day (no classes)', D(2027, 1, 18), D(2027, 1, 18)),
    ('Wellness Day (no classes)', D(2027, 2, 12), D(2027, 2, 12)),
    ('Academic Advising Day / Project Opportunities', D(2027, 2, 25), D(2027, 2, 25)),
    ('Wellness Day (no classes)', D(2027, 3, 29), D(2027, 3, 29)),
    ('Monday schedule', D(2027, 3, 30), D(2027, 3, 30)),
    ('Undergraduate Research Projects Showcase', D(2027, 4, 16), D(2027, 4, 16)),
    ("Patriots' Day (no classes)", D(2027, 4, 19), D(2027, 4, 19)),
    ('Friday schedule', D(2027, 5, 5), D(2027, 5, 5)),
    ('Graduate Commencement', D(2027, 5, 13), D(2027, 5, 13)),
    ('Undergraduate Commencement', D(2027, 5, 14), D(2027, 5, 14)),
    ('Memorial Day (no classes)', D(2027, 5, 31), D(2027, 5, 31)),
    ('Monday schedule', D(2027, 6, 3), D(2027, 6, 3)),
    ('Juneteenth (no classes)', D(2027, 6, 18), D(2027, 6, 18)),
    ('Independence Day (no classes)', D(2027, 7, 5), D(2027, 7, 5)),
)

CODENAMES = ('add_term', 'change_term', 'delete_term')


def _permissions(apps):
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(app_label='events', model='term')
    permission = apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(content_type=content_type, codename=codename,
                                             defaults={'name': 'Can %s term' % codename.split('_')[0]})[0]
            for codename in CODENAMES]


def seed(apps, schema_editor):
    Term = apps.get_model('events', 'Term')
    CalendarNote = apps.get_model('events', 'CalendarNote')
    for term, year, start, end in TERMS:
        Term.objects.get_or_create(term=term, year=year, defaults={'classes_start': start, 'classes_end': end})
    for title, start, end in NOTES:
        CalendarNote.objects.get_or_create(title=title, start=start, defaults={'end': end, 'audience': 'public'})
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))


def unseed(apps, schema_editor):
    Term = apps.get_model('events', 'Term')
    CalendarNote = apps.get_model('events', 'CalendarNote')
    for term, year, start, end in TERMS:
        Term.objects.filter(term=term, year=year, classes_start=start, classes_end=end).delete()
    for title, start, end in NOTES:
        CalendarNote.objects.filter(title=title, start=start, end=end, audience='public').delete()
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*_permissions(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0078_wpi_terms'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
