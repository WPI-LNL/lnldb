"""
The student organization fund only says what a client is when its category doesn't. Text only: nothing in the database
changes.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0023_help_text_wording_5'),
    ]

    operations = [
        migrations.AlterField(
            model_name='financesettings',
            name='student_org_workday_fund',
            field=models.PositiveIntegerField(default=810, help_text="The Workday fund number that marks a client as a student organization (810 for 810-FD), and any other fund a department. Only used when the client's category doesn't say what its events count as.", verbose_name='Student organization fund'),
        ),
    ]
