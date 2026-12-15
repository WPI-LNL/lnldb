"""Drop the patch, and say where each line of a pull list is pulled from. A rollback brings the patch table back
empty."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0066_signup_times'),
    ]

    operations = [
        migrations.AddField(
            model_name='pullitem',
            name='source',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.location', verbose_name='pull from'),
        ),
        migrations.DeleteModel(
            name='PatchRow',
        ),
    ]
