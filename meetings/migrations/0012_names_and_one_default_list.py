"""One default mailing list: where several are ticked the first keeps it, which is the one the site used. The rest is names
in the admin."""
from django.db import migrations, models


def keep_the_first(apps, schema_editor):
    lists = apps.get_model('meetings', 'TargetEmailList').objects.filter(is_default=True)
    first = lists.order_by('pk').first()
    if first:
        lists.exclude(pk=first.pk).update(is_default=False)


class Migration(migrations.Migration):

    dependencies = [
        ('meetings', '0011_general_body_is_the_default_list'),
    ]

    operations = [
        migrations.RunPython(keep_the_first, migrations.RunPython.noop),
        migrations.AlterModelOptions(
            name='announcesend',
            options={'verbose_name': 'sent meeting notice'},
        ),
        migrations.AlterModelOptions(
            name='ccnoticesend',
            options={'verbose_name': 'crew list notice'},
        ),
        migrations.AlterModelOptions(
            name='meetingannounce',
            options={'verbose_name': 'meeting notice'},
        ),
        migrations.AlterModelOptions(
            name='mtgattachment',
            options={'verbose_name': 'meeting file'},
        ),
        migrations.AlterModelOptions(
            name='targetemaillist',
            options={'verbose_name': 'mailing list'},
        ),
        migrations.AlterModelOptions(
            name='termmeeting',
            options={'ordering': ['term__classes_start', 'meeting_type__public_order', 'meeting_type__name'], 'verbose_name': 'weekly meeting'},
        ),
        migrations.AlterField(
            model_name='targetemaillist',
            name='is_default',
            field=models.BooleanField(default=False, help_text='New meeting notices and crew lists go to this list unless changed. Ticking one unticks the rest.', verbose_name='Default'),
        ),
    ]
