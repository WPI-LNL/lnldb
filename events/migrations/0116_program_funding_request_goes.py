"""A program no longer has a funding request box: free text that nothing read and nobody filled in. Rolling back brings the column back empty."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0115_no_services_question_on_cards'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='program',
            name='funding_request',
        ),
    ]
