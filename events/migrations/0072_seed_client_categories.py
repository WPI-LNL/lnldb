"""Seed the four client categories and put existing clients in one.

A client marked personal becomes External. Otherwise its Workday fund decides: 810 (the student organization fund) is a
WPI Student Organization and any other fund a WPI Department. A client with neither stays blank for officers to fill
in. Rolling back marks the External clients personal again, which is all of them that this made.
"""
from django.db import migrations

STUDENT_ORG_FUND = 810

CATEGORIES = (
    # name, order, expects SGA funding, checked every year
    ('WPI Student Organization', 1, True, True),
    ('WPI Department', 2, False, True),
    ('External', 3, False, False),
    ('Joke/Test', 4, False, False),
)


def seed(apps, schema_editor):
    ClientCategory = apps.get_model('events', 'ClientCategory')
    Organization = apps.get_model('events', 'Organization')
    made = {}
    for name, order, sga, yearly in CATEGORIES:
        made[name], _ = ClientCategory.objects.get_or_create(
            name=name, defaults={'order': order, 'expects_sga_funding': sga, 'checked_yearly': yearly})
    blank = Organization.objects.filter(category__isnull=True)
    blank.filter(personal=True).update(category=made['External'])
    blank = Organization.objects.filter(category__isnull=True)
    blank.filter(workday_fund=STUDENT_ORG_FUND).update(category=made['WPI Student Organization'])
    blank.filter(workday_fund__isnull=False).exclude(workday_fund=STUDENT_ORG_FUND) \
        .update(category=made['WPI Department'])


def unseed(apps, schema_editor):
    ClientCategory = apps.get_model('events', 'ClientCategory')
    Organization = apps.get_model('events', 'Organization')
    Organization.objects.filter(category__name='External').update(personal=True)
    Organization.objects.update(category=None)
    ClientCategory.objects.filter(name__in=[row[0] for row in CATEGORIES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0071_client_categories'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
