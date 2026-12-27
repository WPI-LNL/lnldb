"""The Vice President's Crew chief calls open section on Home (docs/plans/cc-interest.md): its key. 0036 ties it to
the position. Nothing changes in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0034_plain_labels'),
    ]

    operations = [
        migrations.AlterField(
            model_name='homesection',
            name='key',
            field=models.CharField(choices=[('checkin', 'Check in (while an event is on)'), ('owed', 'To do after your events'), ('next', 'Your next events'), ('meeting', 'Next meeting'), ('chief', 'Needs a chief'), ('approve', 'Waiting for approval'), ('requests', 'Your upcoming requests (clients)'), ('chief-week', 'Missing a chief this week (the VP)'), ('crew', 'Crew wanted (the VP)'), ('calls', 'Crew chief calls open (the VP)'), ('access', 'Card access to do (the President)'), ('payers', 'No payer yet (the Treasurer)'), ('unpaid', 'Unpaid bills (the Treasurer)'), ('year', 'This fiscal year (the Treasurer)'), ('film-details', 'Films needing details (the Head Projectionist)'), ('projectionists', 'Projectionists needed (the Head Projectionist)'), ('film-week', 'Film nights this week (the Head Projectionist)'), ('unadvertised', 'Films not advertised yet (the Head Projectionist)'), ('notices', 'Meeting notices to write (the Secretary)'), ('attendance', 'Attendance to record (the Secretary)'), ('minutes', 'Minutes to write (the Secretary)'), ('membership', 'Active status changes (the Secretary)'), ('put-in', 'Temp IDs to put in (the Advisor)'), ('trainings', 'Trainings expiring (the Technical Director)'), ('jobs', 'Scheduled jobs (the Webmaster)'), ('member-details', 'Members missing details (the Webmaster)'), ('radios', 'Radios (the Repeater Manager)'), ('money', 'Billing and money'), ('term', 'This term (your events, hours and meetings)'), ('soon', 'Happening in the next few days')], max_length=20, unique=True, verbose_name='section'),
        ),
    ]
