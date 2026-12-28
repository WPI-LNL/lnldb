"""A file or a pull list line can be on a group instead of an event: ``group`` on each, ``event`` optional, and a check
that each is on exactly one. Going back deletes the rows that are on a group, since they would have no event."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def drop_group_rows(apps, schema_editor):
    for name in ('EventAttachment', 'PullItem'):
        apps.get_model('events', name).objects.filter(event__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0116_program_funding_request_goes'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='eventattachment',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='attachments', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='pullitem',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='pull_list', to='events.eventgroup'),
        ),
        migrations.AlterField(
            model_name='eventattachment',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='attachments', to='events.baseevent'),
        ),
        migrations.AlterField(
            model_name='pullitem',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='pull_list', to='events.baseevent'),
        ),
        migrations.AddConstraint(
            model_name='eventattachment',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('event__isnull', False), ('group__isnull', True)), models.Q(('event__isnull', True), ('group__isnull', False)), _connector='OR'), name='attachment_on_an_event_or_a_group'),
        ),
        migrations.AddConstraint(
            model_name='pullitem',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('event__isnull', False), ('group__isnull', True)), models.Q(('event__isnull', True), ('group__isnull', False)), _connector='OR'), name='pull_item_on_an_event_or_a_group'),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_group_rows),
    ]
