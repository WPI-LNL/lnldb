"""Say what each seeded client category counts as, and add one for LNL itself.

From here a client's category decides what finance and analytics count its events as, before any Workday fund
(``finance.models.client_type_answer``). An External client with no fund, which was in "not classified", moves to
departments and outside clients. Joke/Test says nothing, so it still goes by the fund.

Goes by the seeded names, and leaves alone a category that already says something. Rolling back clears nothing, as the
column goes with 0099, and removes the new category if no client is in it.
"""
from django.db import migrations

COUNTS_AS = {'WPI Student Organization': 'student_org', 'WPI Department': 'department', 'External': 'external'}
LNL = 'LNL itself'


def say(apps, schema_editor):
    ClientCategory = apps.get_model('events', 'ClientCategory')
    for name, counts_as in COUNTS_AS.items():
        ClientCategory.objects.filter(name=name, counts_as='').update(counts_as=counts_as)
    ClientCategory.objects.get_or_create(name=LNL, defaults={'order': 5, 'counts_as': 'internal'})


def unsay(apps, schema_editor):
    apps.get_model('events', 'ClientCategory').objects.filter(name=LNL, clients__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [('events', '0099_client_category_counts_as')]

    operations = [migrations.RunPython(say, unsay)]
