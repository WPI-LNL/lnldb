"""
Unused parts go (the maintainer, 2026-12-28): a service's additional cost and a 2012 event's count of crew chiefs
needed, which nothing read, and the two permissions ``0127`` emptied. Reversing brings the columns back with their
defaults.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0127_drop_unused_permissions'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='baseevent',
            options={'ordering': ['-datetime_start'], 'permissions': (('view_events', "Show an event that isn't hidden"), ('add_raw_event', 'Use the editor to create an event'), ('view_hidden_event', 'Show hidden events'), ('edit_event_visibility', 'Choose who can see an event'), ('cancel_event', 'Declare an event to be canceled'), ('event_attachments', 'Add files to an event'), ('edit_event_times', 'Modify the dates for an event'), ('add_event_report', 'Add reports about the event'), ('edit_event_fund', 'Change where money for an event comes from'), ('view_event_billing', 'See financial info for event'), ('view_event_reports', 'See reports for event'), ('edit_event_text', 'Update any event descriptions'), ('edit_event_status', 'Change the status for an event'), ('adjust_event_owner', 'Change the event contact and organization'), ('edit_event_hours', 'Modify the time sheets'), ('edit_event_flags', 'Add flags to an event'), ('edit_event_lnl_contact', 'Change the LNL contact for an event'), ('event_view_sensitive', 'Show internal notes and other metadata marked as not public'), ('approve_event', 'Confirm an event'), ('accept_event', 'Accept an event: say LNL will do it'), ('call_rain_plan', 'Move an event to its rain location, and back'), ('edit_event_groups', 'Make programs and groups, and put events in them'), ('assign_positions', 'Assign crew chiefs and other crew positions'), ('see_crew_interest', 'See who is interested in open positions'), ('decline_event', 'Decline an event'), ('can_chief_event', 'Can crew chief an event'), ('review_event', 'Review an event for billing'), ('send_event_documents', 'Send quotes and estimates, and record that a quote was accepted'), ('adjust_event_charges', 'Add charges and change event type'), ('bill_event', 'Send bills and mark event paid'), ('close_event', 'Lock an event after everything is done.'), ('view_test_event', 'Show events for testing'), ('event_view_granular', 'See debug data like ip addresses'), ('event_view_debug', 'See debug events'), ('reopen_event', 'Reopen a closed, declined, or canceled event')), 'verbose_name': 'event'},
        ),
        migrations.AlterModelOptions(
            name='organization',
            options={'ordering': ['name'], 'permissions': (('view_org', "See an Organization's basic properties"), ('list_org_events', "View an Org's non-hidden events"), ('list_org_hidden_events', "View an Org's hidden events"), ('edit_org', "Edit an Org's name and description"), ('show_org_billing', "See an Org's account and billing info"), ('edit_org_billing', "Modify an Org's account and billing info"), ('list_org_members', 'View who is in an Org'), ('edit_org_members', 'Edit who is in an Org'), ('view_verifications', 'Show proofs of Org account ownership'), ('create_verifications', 'Create proofs of Org account ownership'), ('transfer_org_ownership', 'Give an Org a new owner'), ('add_org', 'Create an Organization'), ('deprecate_org', 'Mark an Organization as defunct'), ('view_org_notes', 'View internal notes for an org')), 'verbose_name': 'client'},
        ),
        migrations.RemoveField(
            model_name='event',
            name='ccs_needed',
        ),
        migrations.RemoveField(
            model_name='service',
            name='addtl_cost',
        ),
    ]
