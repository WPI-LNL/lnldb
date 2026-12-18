"""American spelling in the events models' words: the status shown as "Canceled" (the stored value stays
``cancelled``), the costs-billed help text, and two permission names. Only the words change, nothing in the tables;
0096 renames the two permissions already in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0094_tidy_client_phone_numbers'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='baseevent',
            options={'ordering': ['-datetime_start'], 'permissions': (('view_events', "Show an event that isn't hidden"), ('add_raw_event', 'Use the editor to create an event'), ('event_images', 'Upload images to an event'), ('view_hidden_event', 'Show hidden events'), ('edit_event_visibility', 'Choose who can see an event'), ('cancel_event', 'Declare an event to be canceled'), ('event_attachments', 'Upload attachments to an event'), ('edit_event_times', 'Modify the dates for an event'), ('add_event_report', 'Add reports about the event'), ('edit_event_fund', 'Change where money for an event comes from'), ('view_event_billing', 'See financial info for event'), ('view_event_reports', 'See reports for event'), ('edit_event_text', 'Update any event descriptions'), ('edit_event_status', 'Change the status for an event'), ('adjust_event_owner', 'Change the event contact and organization'), ('edit_event_hours', 'Modify the time sheets'), ('edit_event_flags', 'Add flags to an event'), ('edit_event_lnl_contact', 'Change the LNL contact for an event'), ('event_view_sensitive', 'Show internal notes and other metadata marked as not public'), ('approve_event', 'Confirm an event'), ('accept_event', 'Accept an event: say LNL will do it'), ('call_rain_plan', 'Move an event to its rain location, and back'), ('edit_event_groups', 'Make programs and groups, and put events in them'), ('assign_positions', 'Assign crew chiefs and other crew positions'), ('see_crew_interest', 'See who is interested in open positions'), ('decline_event', 'Decline an event'), ('can_chief_event', 'Can crew chief an event'), ('review_event', 'Review an event for billing'), ('send_event_documents', 'Send quotes and estimates, and record that a quote was accepted'), ('adjust_event_charges', 'Add charges and change event type'), ('bill_event', 'Send bills and mark event paid'), ('close_event', 'Lock an event after everything is done.'), ('view_test_event', 'Show events for testing'), ('event_view_granular', 'See debug data like ip addresses'), ('event_view_debug', 'See debug events'), ('reopen_event', 'Reopen a closed, declined, or canceled event')), 'verbose_name': 'Event'},
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='costs_billed',
            field=models.BooleanField(default=False, editable=False, help_text='Canceled, but some costs are still owed, so it was reviewed and billed. It still counts as canceled everywhere but in billing.'),
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='state',
            field=models.CharField(choices=[('expected', 'Expected'), ('requested', 'Requested'), ('accepted', 'Accepted'), ('confirmed', 'Confirmed'), ('happened', 'Happened'), ('reviewed', 'Reviewed'), ('closed', 'Closed'), ('declined', 'Declined'), ('cancelled', 'Canceled')], db_index=True, default='requested', editable=False, max_length=10, verbose_name='status'),
        ),
        migrations.AlterField(
            model_name='statuschange',
            name='from_state',
            field=models.CharField(blank=True, choices=[('expected', 'Expected'), ('requested', 'Requested'), ('accepted', 'Accepted'), ('confirmed', 'Confirmed'), ('happened', 'Happened'), ('reviewed', 'Reviewed'), ('closed', 'Closed'), ('declined', 'Declined'), ('cancelled', 'Canceled')], max_length=10),
        ),
        migrations.AlterField(
            model_name='statuschange',
            name='to_state',
            field=models.CharField(choices=[('expected', 'Expected'), ('requested', 'Requested'), ('accepted', 'Accepted'), ('confirmed', 'Confirmed'), ('happened', 'Happened'), ('reviewed', 'Reviewed'), ('closed', 'Closed'), ('declined', 'Declined'), ('cancelled', 'Canceled')], max_length=10),
        ),
    ]
