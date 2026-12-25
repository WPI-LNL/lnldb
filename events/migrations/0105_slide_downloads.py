"""What each GBM slide said when last downloaded, and what the event said under each override, to say what changed
since (docs/plans/gbm-slides.md, Phase 2)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0104_remove_call_picture'),
    ]

    operations = [
        migrations.AddField(
            model_name='deckslide',
            name='downloaded',
            field=models.CharField(blank=True, editable=False, max_length=64),
        ),
        migrations.AddField(
            model_name='deckslide',
            name='override_basis',
            field=models.JSONField(blank=True, default=dict, editable=False),
        ),
        migrations.AddField(
            model_name='slidedeck',
            name='downloaded_on',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
    ]
