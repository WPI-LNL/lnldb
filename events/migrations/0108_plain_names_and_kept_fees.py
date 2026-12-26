"""Plain names in the admin, in sentence case, for models and for the boxes on services, extras, places and price lists. A
fee or a discount that an event has can't be deleted any more. Nothing changes in the database."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0107_event_rules'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='baseevent',
            options={'ordering': ['-datetime_start'], 'permissions': (('view_events', "Show an event that isn't hidden"), ('add_raw_event', 'Use the editor to create an event'), ('event_images', 'Upload images to an event'), ('view_hidden_event', 'Show hidden events'), ('edit_event_visibility', 'Choose who can see an event'), ('cancel_event', 'Declare an event to be canceled'), ('event_attachments', 'Upload attachments to an event'), ('edit_event_times', 'Modify the dates for an event'), ('add_event_report', 'Add reports about the event'), ('edit_event_fund', 'Change where money for an event comes from'), ('view_event_billing', 'See financial info for event'), ('view_event_reports', 'See reports for event'), ('edit_event_text', 'Update any event descriptions'), ('edit_event_status', 'Change the status for an event'), ('adjust_event_owner', 'Change the event contact and organization'), ('edit_event_hours', 'Modify the time sheets'), ('edit_event_flags', 'Add flags to an event'), ('edit_event_lnl_contact', 'Change the LNL contact for an event'), ('event_view_sensitive', 'Show internal notes and other metadata marked as not public'), ('approve_event', 'Confirm an event'), ('accept_event', 'Accept an event: say LNL will do it'), ('call_rain_plan', 'Move an event to its rain location, and back'), ('edit_event_groups', 'Make programs and groups, and put events in them'), ('assign_positions', 'Assign crew chiefs and other crew positions'), ('see_crew_interest', 'See who is interested in open positions'), ('decline_event', 'Decline an event'), ('can_chief_event', 'Can crew chief an event'), ('review_event', 'Review an event for billing'), ('send_event_documents', 'Send quotes and estimates, and record that a quote was accepted'), ('adjust_event_charges', 'Add charges and change event type'), ('bill_event', 'Send bills and mark event paid'), ('close_event', 'Lock an event after everything is done.'), ('view_test_event', 'Show events for testing'), ('event_view_granular', 'See debug data like ip addresses'), ('event_view_debug', 'See debug events'), ('reopen_event', 'Reopen a closed, declined, or canceled event')), 'verbose_name': 'event'},
        ),
        migrations.AlterModelOptions(
            name='event',
            options={'verbose_name': '2012 event'},
        ),
        migrations.AlterModelOptions(
            name='event2019',
            options={'verbose_name': '2019 event'},
        ),
        migrations.AlterModelOptions(
            name='eventarbitrary',
            options={'verbose_name': 'one-off charge'},
        ),
        migrations.AlterModelOptions(
            name='officehour',
            options={'permissions': (('manage_hours', 'Manage Office Hours'),), 'verbose_name': 'office hour'},
        ),
        migrations.AlterModelOptions(
            name='organization',
            options={'ordering': ['name'], 'permissions': (('view_org', "See an Organization's basic properties"), ('list_org_events', "View an Org's non-hidden events"), ('list_org_hidden_events', "View an Org's hidden events"), ('edit_org', "Edit an Org's name and description"), ('show_org_billing', "See an Org's account and billing info"), ('edit_org_billing', "Modify an Org's account and billing info"), ('list_org_members', 'View who is in an Org'), ('edit_org_members', 'Edit who is in an Org'), ('create_org_event', "Create an event in an Org's name"), ('view_verifications', 'Show proofs of Org account ownership'), ('create_verifications', 'Create proofs of Org account ownership'), ('transfer_org_ownership', 'Give an Org a new owner'), ('add_org', 'Create an Organization'), ('deprecate_org', 'Mark an Organization as defunct'), ('view_org_notes', 'View internal notes for an org')), 'verbose_name': 'client'},
        ),
        migrations.AlterField(
            model_name='eventdiscount',
            name='discount',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='events.discount'),
        ),
        migrations.AlterField(
            model_name='eventfee',
            name='fee',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='events.fee'),
        ),
        migrations.AlterField(
            model_name='extra',
            name='checkbox',
            field=models.BooleanField(default=False, help_text='A tick box instead of a number.', verbose_name='yes or no'),
        ),
        migrations.AlterField(
            model_name='extra',
            name='cost',
            field=models.DecimalField(decimal_places=2, help_text="Only used when an event's price list doesn't price it.", max_digits=8, verbose_name='price with no price list'),
        ),
        migrations.AlterField(
            model_name='extra',
            name='desc',
            field=models.TextField(verbose_name='description'),
        ),
        migrations.AlterField(
            model_name='extra',
            name='disappear',
            field=models.BooleanField(default=False, help_text='No longer offered. Events that have it keep it.', verbose_name='retired'),
        ),
        migrations.AlterField(
            model_name='location',
            name='available_for_meetings',
            field=models.BooleanField(default=False, help_text='Offered for meetings.', verbose_name='for meetings'),
        ),
        migrations.AlterField(
            model_name='location',
            name='setup_only',
            field=models.BooleanField(default=False, help_text='Offered for office hours and setups.', verbose_name="LNL's own"),
        ),
        migrations.AlterField(
            model_name='location',
            name='show_in_wo_form',
            field=models.BooleanField(default=True, help_text='Offered for events.', verbose_name='for events'),
        ),
        migrations.AlterField(
            model_name='pricelist',
            name='is_default_pricelist',
            field=models.BooleanField(default=False, help_text='One list at a time: ticking this takes it from the other.', verbose_name='used for new events'),
        ),
        migrations.AlterField(
            model_name='pricelist',
            name='rental_fee_percentage',
            field=models.DecimalField(decimal_places=2, default=15, help_text='Added to gear hired from outside, on lines ticked for it.', max_digits=8, verbose_name='rental fee (%)'),
        ),
        migrations.AlterField(
            model_name='service',
            name='addtl_cost',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=8),
        ),
        migrations.AlterField(
            model_name='service',
            name='base_cost',
            field=models.DecimalField(decimal_places=2, default=0, help_text="Only used when an event's price list doesn't price it.", max_digits=8, verbose_name='price with no price list'),
        ),
        migrations.AlterField(
            model_name='service',
            name='enabled_event2012',
            field=models.BooleanField(default=False, verbose_name='offered on 2012 events'),
        ),
        migrations.AlterField(
            model_name='service',
            name='enabled_event2019',
            field=models.BooleanField(default=True, help_text='Untick to retire it. Events that have it keep it.', verbose_name='offered'),
        ),
        migrations.AlterField(
            model_name='service',
            name='longname',
            field=models.CharField(max_length=64, verbose_name='name'),
        ),
    ]
