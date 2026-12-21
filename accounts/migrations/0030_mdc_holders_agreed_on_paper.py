"""Everyone who already has an MDC counts as having agreed to the LNL Repeater Guidelines on paper
(docs/plans/radios.md, R11): they were given one after signing the paper form. Rolling back clears only that mark."""
from django.db import migrations


def mark(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.exclude(mdc__isnull=True).exclude(mdc='').filter(repeater_agreement='') \
        .update(repeater_agreement='paper')


def unmark(apps, schema_editor):
    apps.get_model('accounts', 'User').objects.filter(repeater_agreement='paper').update(repeater_agreement='')


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0029_repeater_agreement'),
    ]

    operations = [
        migrations.RunPython(mark, unmark),
    ]
