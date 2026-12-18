"""Links each interim and incoming officer position to the one it stands in for, by title: "Interim X" and "X-Elect"
stand in for "X". Only positions with no stand-in link yet are changed, and rolling back clears only links this made.
Home by role (docs/plans/home-by-role.md, H2) gives a stand-in the role's sections through this link."""
from django.db import migrations


def covered(title):
    """The title of the position ``title`` stands in for, or None."""
    if title.startswith('Interim '):
        return title[len('Interim '):]
    if title.endswith('-Elect'):
        return title[:-len('-Elect')]
    return None


def link(apps, schema_editor):
    Officer = apps.get_model('accounts', 'Officer')
    by_title = {o.title: o for o in Officer.objects.all()}
    for officer in Officer.objects.filter(stands_in_for__isnull=True):
        target = by_title.get(covered(officer.title))
        if target is not None and target.pk != officer.pk:
            officer.stands_in_for = target
            officer.save(update_fields=['stands_in_for'])


def unlink(apps, schema_editor):
    Officer = apps.get_model('accounts', 'Officer')
    for officer in Officer.objects.filter(stands_in_for__isnull=False).select_related('stands_in_for'):
        if covered(officer.title) == officer.stands_in_for.title:
            officer.stands_in_for = None
            officer.save(update_fields=['stands_in_for'])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0023_tidy_phone_numbers'),
    ]

    operations = [
        migrations.RunPython(link, unlink),
    ]
