"""Plain names in sentence case on events, clients, buildings, services and office hours. Nothing changes in
the database: 0111 gives the one permission whose name changed its new name."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0109_event_program_name'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='baseevent',
            options={'ordering': ['-datetime_start'], 'permissions': (('view_events', "Show an event that isn't hidden"), ('add_raw_event', 'Use the editor to create an event'), ('event_images', 'Upload images to an event'), ('view_hidden_event', 'Show hidden events'), ('edit_event_visibility', 'Choose who can see an event'), ('cancel_event', 'Declare an event to be canceled'), ('event_attachments', 'Add files to an event'), ('edit_event_times', 'Modify the dates for an event'), ('add_event_report', 'Add reports about the event'), ('edit_event_fund', 'Change where money for an event comes from'), ('view_event_billing', 'See financial info for event'), ('view_event_reports', 'See reports for event'), ('edit_event_text', 'Update any event descriptions'), ('edit_event_status', 'Change the status for an event'), ('adjust_event_owner', 'Change the event contact and organization'), ('edit_event_hours', 'Modify the time sheets'), ('edit_event_flags', 'Add flags to an event'), ('edit_event_lnl_contact', 'Change the LNL contact for an event'), ('event_view_sensitive', 'Show internal notes and other metadata marked as not public'), ('approve_event', 'Confirm an event'), ('accept_event', 'Accept an event: say LNL will do it'), ('call_rain_plan', 'Move an event to its rain location, and back'), ('edit_event_groups', 'Make programs and groups, and put events in them'), ('assign_positions', 'Assign crew chiefs and other crew positions'), ('see_crew_interest', 'See who is interested in open positions'), ('decline_event', 'Decline an event'), ('can_chief_event', 'Can crew chief an event'), ('review_event', 'Review an event for billing'), ('send_event_documents', 'Send quotes and estimates, and record that a quote was accepted'), ('adjust_event_charges', 'Add charges and change event type'), ('bill_event', 'Send bills and mark event paid'), ('close_event', 'Lock an event after everything is done.'), ('view_test_event', 'Show events for testing'), ('event_view_granular', 'See debug data like ip addresses'), ('event_view_debug', 'See debug events'), ('reopen_event', 'Reopen a closed, declined, or canceled event')), 'verbose_name': 'event'},
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='lnl_contact',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='lnl_contact', to=settings.AUTH_USER_MODEL, verbose_name='LNL contact'),
        ),
        migrations.AlterField(
            model_name='building',
            name='shortname',
            field=models.CharField(max_length=4, verbose_name='Short name'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='entered_into_workday',
            field=models.BooleanField(default=False, help_text='The Treasurer has created an ISD in Workday for this event.', verbose_name='Entered into Workday'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='send_survey',
            field=models.BooleanField(default=True, help_text='Email the requester the survey after the event.'),
        ),
        migrations.AlterField(
            model_name='eventkind',
            name='checkin_allowed',
            field=models.BooleanField(default=True, help_text='Crew can check in to it.', verbose_name='Check-in allowed'),
        ),
        migrations.AlterField(
            model_name='eventkind',
            name='needs_cc_report',
            field=models.BooleanField(default=True, help_text='Its crew chiefs owe a report.', verbose_name='Needs a crew chief report'),
        ),
        migrations.AlterField(
            model_name='eventoccurrence',
            name='display_on_cal',
            field=models.BooleanField(default=True, verbose_name='On the calendar'),
        ),
        migrations.AlterField(
            model_name='extrainstance',
            name='quant',
            field=models.PositiveIntegerField(verbose_name='Quantity'),
        ),
        migrations.AlterField(
            model_name='officehour',
            name='hour_end',
            field=models.TimeField(verbose_name='End time'),
        ),
        migrations.AlterField(
            model_name='officehour',
            name='hour_start',
            field=models.TimeField(verbose_name='Start time'),
        ),
        migrations.AlterField(
            model_name='organization',
            name='associated_orgs',
            field=models.ManyToManyField(blank=True, to='events.organization', verbose_name='Associated clients'),
        ),
        migrations.AlterField(
            model_name='organization',
            name='shortname',
            field=models.CharField(blank=True, max_length=8, null=True, verbose_name='Short name'),
        ),
        migrations.AlterField(
            model_name='service',
            name='addtl_cost',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=8, verbose_name='Additional cost'),
        ),
    ]
