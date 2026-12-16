"""Puts the office hours already saved into a term: those of people still on exec go to the term whose classes are on
the day this runs, or the next to start, and those of people no longer on exec are deleted. Rolling back leaves the
deleted ones deleted."""
import datetime

from django.db import migrations


def _term_now(Term):
    today = datetime.date.today()
    terms = Term.objects.exclude(term__in=('E1', 'E2')).order_by('classes_start')
    return (terms.filter(classes_start__lte=today, classes_end__gte=today).first()
            or terms.filter(classes_start__gt=today).first()
            or terms.filter(classes_start__lte=today).last())


def forward(apps, schema_editor):
    OfficeHour, Term = apps.get_model('events', 'OfficeHour'), apps.get_model('events', 'Term')
    OfficeHour.objects.filter(officer__exec_position__isnull=True).delete()
    term = _term_now(Term)
    if term is not None:
        OfficeHour.objects.filter(term__isnull=True).update(term=term)


def backward(apps, schema_editor):
    apps.get_model('events', 'OfficeHour').objects.update(term=None)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0009_officer_info'),
        ('events', '0080_officehour_term'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
