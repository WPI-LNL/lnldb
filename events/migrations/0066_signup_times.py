"""Let a stagehand say they'll be late or have to leave early: two optional times on their sign-up."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0065_assigned_crew_rows'),
    ]

    operations = [
        migrations.AddField(
            model_name='crewsignup',
            name='arrives',
            field=models.DateTimeField(blank=True, help_text="When they'll get there, if late. Empty: from the start.", null=True),
        ),
        migrations.AddField(
            model_name='crewsignup',
            name='leaves',
            field=models.DateTimeField(blank=True, help_text='When they have to leave, if early. Empty: to the end.', null=True),
        ),
    ]
