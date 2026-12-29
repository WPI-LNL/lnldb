"""The new tables and columns, from master's last migration to today's models. Old columns stay until the rows migration has read them."""
import django.core.validators
import django.db.models.deletion
import django.utils.timezone
import events.models.calls
import events.models.event
import events.models.files
import events.models.kinds
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0015_new_tables_and_columns'),
        ('accounts', '__first__'),
        ('events', '0020_fee_and_discount_rows'),
    ]

    operations = [
        migrations.CreateModel(
            name='CalendarNote',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=128)),
                ('start', models.DateField()),
                ('end', models.DateField(help_text='The last day, the same as the first for a single day.')),
                ('audience', models.CharField(choices=[('public', 'Public'), ('members', 'Members'), ('officers', 'Officers only')], default='public', max_length=10)),
            ],
            options={
                'ordering': ['start', 'title'],
            },
        ),
        migrations.CreateModel(
            name='ClientCategory',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=64, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=0, help_text='Where it comes in lists; lowest first.')),
                ('expects_sga_funding', models.BooleanField(default=False, help_text="Warn when an event it pays for isn't ticked SGA-funded, as SGA usually pays for these clients.", verbose_name='expects SGA funding')),
                ('counts_as', models.CharField(blank=True, choices=[('student_org', 'Student organization'), ('department', 'Department'), ('external', 'Outside client'), ('internal', "LNL's own")], help_text="What finance and analytics count its clients' events as. Leave empty to go by the Workday fund.", max_length=16)),
            ],
            options={
                'verbose_name': 'client category',
                'verbose_name_plural': 'client categories',
                'ordering': ['order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='EventKind',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=32, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists. Lowest first.')),
                ('active', models.BooleanField(default=True, help_text='Offered for new events. Untick a kind instead of deleting it.')),
                ('purpose', models.CharField(blank=True, choices=[('default', 'New events start as this kind'), ('film', 'The bulk film form makes these, and they count as films shown'), ('not-ours', 'Events LNL turned out not to be doing become this kind'), ('test', 'Tests and jokes. Editing one notifies nobody')], help_text='What the site itself uses this kind for, if anything. One kind for each.', max_length=16)),
                ('billable', models.BooleanField(default=True, help_text='Can have charges, quotes and invoices.')),
                ('needs_crew', models.BooleanField(default=True, help_text='Listed where crew chiefs are found and assigned.')),
                ('client_facing', models.BooleanField(default=True, help_text='The client gets the survey after it.')),
                ('checkin_allowed', models.BooleanField(default=True, help_text='Crew can check in to it.', verbose_name='Check-in allowed')),
                ('counts_for_activity', models.BooleanField(default=True, help_text='Its hours count toward member activation.')),
                ('times_required', models.BooleanField(default=True, help_text='Confirming one without its times warns.')),
                ('counts_in_stats', models.BooleanField(default=True, help_text="Counts in finance's figures and the club's stats.")),
                ('needs_cc_report', models.BooleanField(default=True, help_text='Its crew chiefs owe a report.', verbose_name='Needs a crew chief report')),
                ('priced_by_gear', models.BooleanField(default=False, help_text='No services: each line of its pull list has a price, which is what it is quoted and billed for, and is ticked Out and Back. Its page has no Crew, Reports, Resources or Survey tabs, and no survey is sent.', verbose_name="Rents out LNL's gear")),
                ('subtype_required', models.BooleanField(default=False, help_text='A new event of this kind, or one changed to it, must choose one of its sub-types, so something that fits none of them (a film shown for members) goes under another kind. Events saved before keep saving without one.', verbose_name='Needs a sub-type')),
                ('quote_terms', models.TextField(blank=True, help_text='Printed under the total on every estimate, quote and bill for this kind, such as who answers for lost or damaged gear.', verbose_name='terms on quotes and bills')),
                ('default_visibility', models.CharField(choices=[('public', 'Public'), ('members', 'Members'), ('involved', 'Involved only'), ('officers', 'Officers only')], default='members', help_text='Who can see one of these once it is confirmed, unless an officer chooses otherwise.', max_length=10)),
                ('default_start', models.TimeField(blank=True, help_text='Filled in on a new event of this kind.', null=True)),
                ('default_end', models.TimeField(blank=True, help_text='Filled in on a new event of this kind.', null=True)),
                ('default_lnl_own', models.BooleanField(default=False, help_text='New events of this kind start with "LNL\'s own event" ticked.', verbose_name="Starts as LNL's own event")),
            ],
            options={
                'ordering': ['order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='EventLocation',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('active', models.BooleanField(default=False, editable=False)),
            ],
            options={
                'ordering': ['role__order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='EventRules',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('survey_send_days', models.PositiveSmallIntegerField(default=30, help_text='An event that ended longer ago than this gets no survey.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Survey sent within (days)')),
                ('survey_open_days', models.PositiveSmallIntegerField(default=60, help_text='How long after the event it takes answers.', verbose_name='Survey open for (days)')),
                ('report_reminder_days', models.CharField(default='1, 8, 15, 22', help_text='How many days after the event a crew chief is reminded of a missing report or hours, soonest first.', max_length=100, validators=[events.models.kinds.days_in_order], verbose_name='Report reminders')),
                ('check_in_hours', models.PositiveSmallIntegerField(default=5, help_text="How long after an event's last occurrence ends crew can still check in or out. The event can't close before then.", validators=[django.core.validators.MaxValueValidator(168)], verbose_name='Check-in stays open (hours)')),
                ('missing_payer_days', models.PositiveSmallIntegerField(default=21, help_text="For the weekly email and the Treasurer's Home.", validators=[django.core.validators.MinValueValidator(1)], verbose_name='Look for a missing payer (days ahead)')),
                ('missing_chief_days', models.PositiveSmallIntegerField(default=7, help_text="For the daily email and the Vice President's Home.", validators=[django.core.validators.MinValueValidator(1)], verbose_name='Look for a missing crew chief (days ahead)')),
                ('quote_days', models.PositiveSmallIntegerField(default=7, help_text='The day it expires is printed on it.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='A quote is good for (days)')),
                ('quote_note', models.TextField(blank=True, default='This is a quote of the expected charges based on the current information from the client. Charges may change based on a variety of factors, including additional requests or information from the client, even those received day-of at the event. We will do our best to inform the listed contact of any charges in advance, but this is not guaranteed.', help_text="Under the total, after the kind's own terms. One already made keeps its words.", verbose_name='On quotes')),
                ('invite_merge_hours', models.PositiveSmallIntegerField(default=4, help_text="A crew member's pieces of an event less than this far apart are one calendar entry: a sound check and the show that evening.", verbose_name='Join calendar entries less apart than (hours)')),
                ('invite_long_hours', models.PositiveSmallIntegerField(default=18, help_text="An event this long or longer with no parts inside it, such as a rental or a run of shows, is an all-day entry on its first and last days, shown as free, in the crew's calendars.", validators=[django.core.validators.MinValueValidator(1)], verbose_name='Not working time from (hours)')),
                ('estimate_note', models.TextField(blank=True, default='This is an estimate of the charges based on the current information from the client. It is not a quote: charges may change based on a variety of factors, including additional requests or information from the client, even those received day-of at the event. We will do our best to inform the listed contact of any charges in advance, but this is not guaranteed.', help_text="Under the total, after the kind's own terms. One already made keeps its words.", verbose_name='On estimates')),
                ('group_quote_note', models.TextField(blank=True, default='These are the expected charges based on what the client has told us so far. They may change if the events do. We will do our best to tell the listed contact about any change in advance.', help_text='On the page that lists its events.', verbose_name="On a group's quotes and estimates")),
            ],
            options={
                'verbose_name': 'event rules',
                'verbose_name_plural': 'event rules',
            },
        ),
        migrations.CreateModel(
            name='EventSubtype',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=32)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists. Lowest first.')),
                ('active', models.BooleanField(default=True, help_text='Offered for new events.')),
                ('default_visibility', models.CharField(blank=True, choices=[('public', 'Public'), ('members', 'Members'), ('involved', 'Involved only'), ('officers', 'Officers only')], help_text='Who can see one of these once it is confirmed. Empty follows the kind.', max_length=10)),
            ],
            options={
                'ordering': ['kind__order', 'order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='LocationRole',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=32, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists. Lowest first.')),
                ('purpose', models.CharField(blank=True, choices=[('main', 'Where the event happens'), ('rain', 'Where it moves when the rain plan is called')], help_text='What the site itself does with it, if anything.', max_length=8)),
            ],
            options={
                'ordering': ['order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='OptionAnswer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ],
        ),
        migrations.CreateModel(
            name='Position',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tier', models.CharField(choices=[('chief', 'Crew chief'), ('assigned', 'Assigned crew')], default='assigned', max_length=8)),
                ('role', models.CharField(blank=True, help_text='Their job, if any, such as LD or A1.', max_length=64)),
                ('call_time', models.DateTimeField(blank=True, help_text="When to arrive, if they were given a time. Hours don't depend on it.", null=True)),
            ],
            options={
                'ordering': ['-tier', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='PositionArea',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_lead', models.BooleanField(default=False, help_text='In charge of this department. A label only.', verbose_name='Lead')),
            ],
            options={
                'ordering': ['category__order', 'category__name'],
            },
        ),
        migrations.CreateModel(
            name='PositionInterest',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('note', models.CharField(blank=True, max_length=255)),
                ('asked_on', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ['asked_on'],
            },
        ),
        migrations.CreateModel(
            name='Program',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=128)),
                ('notes', models.TextField(blank=True)),
                ('created_on', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'verbose_name': 'event program',
                'ordering': ['-created_on', 'name'],
            },
        ),
        migrations.CreateModel(
            name='PullItem',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quantity', models.PositiveSmallIntegerField(default=1)),
                ('item', models.CharField(max_length=128)),
                ('note', models.CharField(blank=True, max_length=128)),
                ('pulled', models.BooleanField(default=False)),
                ('returned', models.BooleanField(default=False, help_text='Ticked when the gear comes back. Only a kind priced item by item shows it.', verbose_name='back')),
                ('unit_price', models.DecimalField(blank=True, decimal_places=2, help_text='For each item, for each week, day or the whole rental. Empty: not charged.', max_digits=8, null=True, verbose_name='price each')),
                ('per', models.CharField(choices=[('week', 'week'), ('day', 'day'), ('rental', 'rental')], default='week', max_length=8)),
                ('periods', models.PositiveSmallIntegerField(blank=True, help_text="Weeks or days charged. Empty: from the event's start and end.", null=True, verbose_name='how many')),
            ],
            options={
                'ordering': ['pk'],
            },
        ),
        migrations.CreateModel(
            name='ReportPrompt',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.CharField(max_length=200)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first.')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='ServiceAnswer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.CharField(max_length=255)),
            ],
            options={
                'ordering': ['prompt__order', 'prompt'],
            },
        ),
        migrations.CreateModel(
            name='ServicePrompt',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('question', models.CharField(max_length=128)),
                ('order', models.PositiveIntegerField(default=0)),
                ('active', models.BooleanField(default=True, help_text='Untick to stop asking. Answers already given stay.')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='SlideDeck',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=128)),
                ('shared', models.BooleanField(default=False, editable=False)),
                ('made_on', models.DateTimeField(auto_now_add=True)),
                ('changed_on', models.DateTimeField(auto_now=True)),
                ('downloaded_on', models.DateTimeField(blank=True, editable=False, null=True)),
            ],
            options={
                'verbose_name': 'GBM slide deck',
                'ordering': ['-made_on', '-pk'],
                'permissions': (('make_slide_decks', 'Make the GBM slide decks'),),
            },
        ),
        migrations.CreateModel(
            name='StatusChange',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('at', models.DateTimeField(default=django.utils.timezone.now)),
                ('from_state', models.CharField(blank=True, choices=[('expected', 'Expected'), ('requested', 'Requested'), ('accepted', 'Accepted'), ('confirmed', 'Confirmed'), ('happened', 'Happened'), ('reviewed', 'Reviewed'), ('closed', 'Closed'), ('declined', 'Declined'), ('cancelled', 'Canceled')], max_length=10)),
                ('to_state', models.CharField(choices=[('expected', 'Expected'), ('requested', 'Requested'), ('accepted', 'Accepted'), ('confirmed', 'Confirmed'), ('happened', 'Happened'), ('reviewed', 'Reviewed'), ('closed', 'Closed'), ('declined', 'Declined'), ('cancelled', 'Canceled')], max_length=10)),
                ('note', models.TextField(blank=True)),
                ('called_off_by', models.CharField(blank=True, choices=[('client', 'The client'), ('lnl', 'LNL')], max_length=6)),
            ],
            options={
                'ordering': ['-at', '-pk'],
            },
        ),
        migrations.CreateModel(
            name='SurveyAnswer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('score', models.SmallIntegerField(blank=True, null=True)),
                ('text', models.TextField(blank=True)),
            ],
            options={
                'ordering': ['question__order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='SurveyQuestion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.CharField(max_length=255)),
                ('short_label', models.CharField(help_text="What the dashboard's charts call it.", max_length=40)),
                ('type', models.CharField(choices=[('rating', 'Rating, Poor to Excellent'), ('agreement', 'Agreement, Strongly disagree to Strongly agree'), ('choice', 'Pick one from a list'), ('text', 'Written answer')], max_length=10)),
                ('choices', models.TextField(blank=True, help_text='For a list to pick from: one choice on each line.')),
                ('area', models.CharField(blank=True, choices=[('vp', 'VP'), ('crew', 'Crew'), ('pricelist', 'Price list'), ('overall', 'LNL')], help_text="Which of the dashboard's scores a rating counts towards.", max_length=10)),
                ('skip_if_free', models.BooleanField(default=False, help_text='Not asked when the client pays nothing.')),
                ('active', models.BooleanField(default=True, help_text='Asked from now on. Untick to retire a question.')),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first.')),
                ('old_field', models.CharField(blank=True, editable=False, help_text='The PostEventSurvey column with the earlier answers to this question.', max_length=40)),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='SurveyResponse',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('submitted_on', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ['event', 'person'],
            },
        ),
        migrations.CreateModel(
            name='Term',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('term', models.CharField(choices=[('A', 'A-Term'), ('B', 'B-Term'), ('C', 'C-Term'), ('D', 'D-Term'), ('E1', 'E-Term 1'), ('E2', 'E-Term 2')], max_length=2)),
                ('year', models.PositiveSmallIntegerField(help_text='The year its classes are in, such as 2026 for B26 or 2027 for C27.')),
                ('classes_start', models.DateField(verbose_name='first day of classes')),
                ('classes_end', models.DateField(verbose_name='last day of classes')),
                ('counts_from', models.DateField(blank=True, help_text='Leave empty for the usual rule: from its first day of classes, A from the day after the term before it ends, C from January 1. Set it only to split a break differently this year.', null=True)),
            ],
            options={
                'ordering': ['classes_start'],
            },
        ),
        migrations.AlterModelOptions(
            name='baseevent',
            options={'ordering': ['-datetime_start'], 'permissions': (('view_events', "Show an event that isn't hidden"), ('add_raw_event', 'Use the editor to create an event'), ('view_hidden_event', 'Show hidden events'), ('edit_event_visibility', 'Choose who can see an event'), ('cancel_event', 'Declare an event to be canceled'), ('event_attachments', 'Add files to an event'), ('edit_event_times', 'Modify the dates for an event'), ('add_event_report', 'Add reports about the event'), ('edit_event_fund', 'Change where money for an event comes from'), ('view_event_billing', 'See financial info for event'), ('view_event_reports', 'See reports for event'), ('edit_event_text', 'Update any event descriptions'), ('edit_event_status', 'Change the status for an event'), ('adjust_event_owner', 'Change the event contact and organization'), ('edit_event_hours', 'Modify the time sheets'), ('edit_event_flags', 'Add flags to an event'), ('edit_event_lnl_contact', 'Change the LNL contact for an event'), ('event_view_sensitive', 'Show internal notes and other metadata marked as not public'), ('approve_event', 'Confirm an event'), ('accept_event', 'Accept an event: say LNL will do it'), ('call_rain_plan', 'Move an event to its rain location, and back'), ('edit_event_groups', 'Make programs and groups, and put events in them'), ('assign_positions', 'Assign crew chiefs and other crew positions'), ('see_crew_interest', 'See who is interested in open positions'), ('decline_event', 'Decline an event'), ('can_chief_event', 'Can crew chief an event'), ('review_event', 'Review an event for billing'), ('send_event_documents', 'Send quotes and estimates, and record that a quote was accepted'), ('adjust_event_charges', 'Add charges and change event type'), ('bill_event', 'Send bills and mark event paid'), ('close_event', 'Lock an event after everything is done.'), ('view_test_event', 'Show events for testing'), ('event_view_granular', 'See debug data like ip addresses'), ('event_view_debug', 'See debug events'), ('reopen_event', 'Reopen a closed, declined, or canceled event')), 'verbose_name': 'event'},
        ),
        migrations.AlterModelOptions(
            name='category',
            options={'ordering': ['order', 'name'], 'verbose_name': 'service category', 'verbose_name_plural': 'service categories'},
        ),
        migrations.AlterModelOptions(
            name='ccreport',
            options={'verbose_name': 'crew chief report'},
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
            name='extrainstance',
            options={'ordering': ['order', 'pk'], 'verbose_name': 'extra on an event', 'verbose_name_plural': 'extras on events'},
        ),
        migrations.AlterModelOptions(
            name='hours',
            options={'ordering': ('event',), 'verbose_name': 'hours', 'verbose_name_plural': 'hours'},
        ),
        migrations.AlterModelOptions(
            name='lighting',
            options={'verbose_name': 'lighting service from 2012', 'verbose_name_plural': 'lighting services from 2012'},
        ),
        migrations.AlterModelOptions(
            name='officehour',
            options={'permissions': (('manage_hours', 'Manage Office Hours'),), 'verbose_name': 'office hour'},
        ),
        migrations.AlterModelOptions(
            name='organization',
            options={'ordering': ['name'], 'permissions': (('view_org', "See an Organization's basic properties"), ('list_org_events', "View an Org's non-hidden events"), ('list_org_hidden_events', "View an Org's hidden events"), ('edit_org', "Edit an Org's name and description"), ('show_org_billing', "See an Org's account and billing info"), ('edit_org_billing', "Modify an Org's account and billing info"), ('list_org_members', 'View who is in an Org'), ('edit_org_members', 'Edit who is in an Org'), ('view_verifications', 'Show proofs of Org account ownership'), ('create_verifications', 'Create proofs of Org account ownership'), ('transfer_org_ownership', 'Give an Org a new owner'), ('add_org', 'Create an Organization'), ('deprecate_org', 'Mark an Organization as defunct'), ('view_org_notes', 'View internal notes for an org')), 'verbose_name': 'client'},
        ),
        migrations.AlterModelOptions(
            name='organizationtransfer',
            options={'verbose_name': 'client transfer'},
        ),
        migrations.AlterModelOptions(
            name='posteventsurvey',
            options={'ordering': ['event', 'person'], 'permissions': (('view_posteventsurveyresults', 'View post-event survey results'),), 'verbose_name': 'old survey response'},
        ),
        migrations.AlterModelOptions(
            name='pricelist',
            options={'verbose_name': 'price list'},
        ),
        migrations.AlterModelOptions(
            name='projection',
            options={'verbose_name': 'projection service from 2012', 'verbose_name_plural': 'projection services from 2012'},
        ),
        migrations.AlterModelOptions(
            name='serviceinstance',
            options={'ordering': ['order', 'pk']},
        ),
        migrations.AlterModelOptions(
            name='sound',
            options={'verbose_name': 'sound service from 2012', 'verbose_name_plural': 'sound services from 2012'},
        ),
        migrations.AddField(
            model_name='baseevent',
            name='category_reason',
            field=models.CharField(blank=True, editable=False, max_length=200, verbose_name='why it counts as that'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='copied_from',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='copies', to='events.baseevent'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='costs_billed',
            field=models.BooleanField(default=False, editable=False, help_text='Canceled, but some costs are still owed, so it was reviewed and billed. It still counts as canceled everywhere but in billing.'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='lnl_own',
            field=models.BooleanField(default=False, help_text='LNL is putting this on itself, so nobody is billed, whatever client it is on.', verbose_name="LNL's own event"),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='rescheduled',
            field=models.BooleanField(default=False, editable=False, help_text='It replaces the event it was copied from, which was called off.'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='stagehands_wanted',
            field=models.PositiveSmallIntegerField(blank=True, help_text='It comes off Crew wanted once this many have signed up. Leave it empty for any number.', null=True, verbose_name='how many'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='state',
            field=models.CharField(choices=[('expected', 'Expected'), ('requested', 'Requested'), ('accepted', 'Accepted'), ('confirmed', 'Confirmed'), ('happened', 'Happened'), ('reviewed', 'Reviewed'), ('closed', 'Closed'), ('declined', 'Declined'), ('cancelled', 'Canceled')], db_index=True, default='requested', editable=False, max_length=10, verbose_name='status'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='time_unknown',
            field=models.BooleanField(default=False, help_text="The date is known but the times aren't. The start and end are then the whole day.", verbose_name='time not known yet'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='visibility',
            field=models.CharField(choices=[('public', 'Public'), ('members', 'Members'), ('involved', 'Involved only'), ('officers', 'Officers only')], db_index=True, default='officers', help_text='Who can see the event, besides the people working on it and its client.', max_length=10),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='visibility_by_hand',
            field=models.BooleanField(default=False, editable=False, help_text="An officer chose the visibility, so confirming the event doesn't change it."),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='wants_stagehands',
            field=models.BooleanField(default=False, help_text='Lists the event under Stagehands wanted on Crew wanted.', verbose_name='post for stagehands'),
        ),
        migrations.AddField(
            model_name='category',
            name='is_projection',
            field=models.BooleanField(default=False, help_text='Its services are offered as film formats. An event has the purple mark, and the Head Projectionist hears about it, because its kind is a film, not because of these.'),
        ),
        migrations.AddField(
            model_name='category',
            name='order',
            field=models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists of categories. Lowest first.'),
        ),
        migrations.AddField(
            model_name='category',
            name='purpose',
            field=models.CharField(blank=True, choices=[('lighting', 'Lighting'), ('sound', 'Sound'), ('projection', 'Projection'), ('rigging', 'Rigging'), ('power', 'Power'), ('misc', 'Misc')], help_text='What this category is to old events, whatever it is called now. Their 15% discount and their extras go by it, so changing it can change what one came to. Leave it empty for a new kind of service.', max_length=16),
        ),
        migrations.AddField(
            model_name='category',
            name='required_for_activation',
            field=models.BooleanField(default=False, help_text='Someone needs hours on at least one event in this category, in the term, to be suggested for activation.'),
        ),
        migrations.AddField(
            model_name='ccreport',
            name='draft',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='crewattendancerecord',
            name='forgot',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='event2019',
            name='frozen_rental_fee_percent',
            field=models.DecimalField(blank=True, decimal_places=2, editable=False, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='event2019',
            name='picture',
            field=models.FileField(blank=True, help_text='Shown on its crew chief call card and its GBM slide. Duplicate copies it.', upload_to=events.models.event.picture_name),
        ),
        migrations.AddField(
            model_name='event2019',
            name='prices_frozen_on',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='eventattachment',
            name='link',
            field=models.URLField(blank=True, help_text='For something kept in SharePoint or Google Drive.', max_length=500),
        ),
        migrations.AddField(
            model_name='eventattachment',
            name='original_name',
            field=models.CharField(blank=True, default='', editable=False, help_text="The file's name when it was uploaded. Empty on older files, which are stored under that name.", max_length=255),
        ),
        migrations.AddField(
            model_name='eventattachment',
            name='uploaded_by',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='eventdiscount',
            name='automatic',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='eventdiscount',
            name='frozen_categories',
            field=models.JSONField(blank=True, editable=False, help_text='The categories it covered then, their names by their ids.', null=True),
        ),
        migrations.AddField(
            model_name='eventdiscount',
            name='frozen_percent',
            field=models.DecimalField(blank=True, decimal_places=2, editable=False, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='eventfee',
            name='frozen_categories',
            field=models.JSONField(blank=True, editable=False, help_text='The categories it covered then, their names by their ids.', null=True),
        ),
        migrations.AddField(
            model_name='eventfee',
            name='frozen_percent',
            field=models.DecimalField(blank=True, decimal_places=2, editable=False, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='eventoccurrence',
            name='location',
            field=models.ForeignKey(blank=True, help_text="Only if it isn't where the event is.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.location'),
        ),
        migrations.AddField(
            model_name='extrainstance',
            name='frozen_category',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.category'),
        ),
        migrations.AddField(
            model_name='extrainstance',
            name='frozen_unit_price',
            field=models.DecimalField(blank=True, decimal_places=2, editable=False, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='extrainstance',
            name='order',
            field=models.PositiveIntegerField(default=0, editable=False),
        ),
        migrations.AddField(
            model_name='hours',
            name='typed_by',
            field=models.ForeignKey(blank=True, editable=False, help_text="Who typed them, when they didn't come from the person's own check-out.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='serviceinstance',
            name='frozen_category',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.category'),
        ),
        migrations.AddField(
            model_name='serviceinstance',
            name='frozen_unit_price',
            field=models.DecimalField(blank=True, decimal_places=2, editable=False, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='serviceinstance',
            name='order',
            field=models.PositiveIntegerField(default=0, editable=False),
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='billed_in_bulk',
            field=models.BooleanField(db_index=True, default=False, help_text='Billed later with other events, on one invoice.'),
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='billing_org',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='billedevents', to='events.organization', verbose_name='Payer'),
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='contact',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='contact', to=settings.AUTH_USER_MODEL, verbose_name='Requester'),
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='datetime_setup_complete',
            field=models.DateTimeField(blank=True, help_text='Only when the client gave a real deadline.', null=True, verbose_name='setup complete by'),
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
            model_name='ccreport',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='events.baseevent'),
        ),
        migrations.AlterField(
            model_name='discount',
            name='categories',
            field=models.ManyToManyField(help_text='Categories this discount applies to.', related_name='possible_discounts', to='events.category'),
        ),
        migrations.AlterField(
            model_name='discount',
            name='required_categories',
            field=models.ManyToManyField(blank=True, help_text='Categories an event needs for this discount to apply by itself.', related_name='discounts_that_require_this_category', to='events.category'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='applied_discounts',
            field=models.ManyToManyField(blank=True, help_text='Discounts applied to it.', through='events.EventDiscount', to='events.discount'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='applied_fees',
            field=models.ManyToManyField(blank=True, help_text='Fees applied to it.', through='events.EventFee', to='events.fee'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='entered_into_workday',
            field=models.BooleanField(default=False, help_text='The Treasurer has created an ISD in Workday for this event.', verbose_name='Entered into Workday'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='event_id',
            field=models.IntegerField(blank=True, help_text='The 25Live event ID. Worked out from the reference code if left empty.', null=True),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='is_sga_funded',
            field=models.BooleanField(default=False, help_text="SGA pays for LNL's services and gear. The client still pays sub-rentals, without the fee, and one-off charges.", verbose_name='Is SGA-funded'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='pricelist',
            field=models.ForeignKey(blank=True, help_text='The price list it is billed from.', null=True, on_delete=django.db.models.deletion.PROTECT, to='events.pricelist'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='reference_code',
            field=models.CharField(blank=True, help_text="From the event's 25Live page.", max_length=12, null=True),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='send_survey',
            field=models.BooleanField(default=True, help_text='Email the requester the survey after the event.'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='survey_sent',
            field=models.BooleanField(default=False, help_text='The survey has been sent to the client.'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='uses_new_discounts',
            field=models.BooleanField(default=False, help_text='Uses the new discount system.'),
        ),
        migrations.AlterField(
            model_name='event2019',
            name='workday_fund',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='eventattachment',
            name='attachment',
            field=models.FileField(blank=True, upload_to=events.models.files.attachment_file_name, verbose_name='file'),
        ),
        migrations.AlterField(
            model_name='eventattachment',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='attachments', to='events.baseevent'),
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
            model_name='eventoccurrence',
            name='display_on_cal',
            field=models.BooleanField(default=True, verbose_name='On the calendar'),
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
            model_name='extrainstance',
            name='quant',
            field=models.PositiveIntegerField(verbose_name='Quantity'),
        ),
        migrations.AlterField(
            model_name='fee',
            name='categories',
            field=models.ManyToManyField(help_text='Service categories this fee applies to.', to='events.category'),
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
            model_name='organization',
            name='workday_fund',
            field=models.IntegerField(blank=True, null=True),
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
            model_name='reportreminder',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='ccreportreminders', to='events.baseevent'),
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
            name='help_desc',
            field=models.TextField(blank=True, help_text='For clients, in plain words.', null=True, verbose_name='What it includes'),
        ),
        migrations.AlterField(
            model_name='service',
            name='longname',
            field=models.CharField(max_length=64, verbose_name='name'),
        ),
        migrations.CreateModel(
            name='CalendarFollow',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='followers', to='events.baseevent')),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='calendar_follows', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='CallAnswer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('answered_on', models.DateTimeField(auto_now_add=True)),
                ('changed_on', models.DateTimeField(auto_now=True)),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='call_answers', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['answered_on'],
            },
        ),
        migrations.CreateModel(
            name='CallOption',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where it comes in the call. Lowest first.')),
                ('added_on', models.DateTimeField(auto_now_add=True)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='call_options', to='events.baseevent')),
                ('services', models.ManyToManyField(blank=True, help_text='The services the card shows.', related_name='+', to='events.service')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='CallChoice',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(blank=True, help_text="Splits a department, such as FOH or Monitors. It fills in the crew chief's role.", max_length=64)),
                ('pitch', models.TextField(blank=True)),
                ('order', models.PositiveSmallIntegerField(default=100)),
                ('department', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.category')),
                ('option', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='choices', to='events.calloption')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='CallQuestion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.CharField(max_length=255)),
                ('kind', models.CharField(choices=[('short', 'Short answer'), ('long', 'Long answer'), ('ticks', 'Tick boxes'), ('departments', 'Tick boxes of the departments')], default='short', max_length=16)),
                ('choices', models.TextField(blank=True, help_text='For tick boxes: one per line.')),
                ('required', models.BooleanField(default=False)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first.')),
                ('active', models.BooleanField(default=True, help_text='A standard question that is ticked is copied into new calls.')),
                ('per_event', models.BooleanField(default=True, help_text='A standard question: ticked, it is copied onto each event put in a call, and members see it once they tick something on that event; unticked, it is asked once in the call.', verbose_name='Ask about each event')),
                ('option', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='questions', to='events.calloption')),
            ],
            options={
                'verbose_name': 'crew chief call question',
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='CallReply',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.TextField(blank=True)),
                ('answer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='replies', to='events.callanswer')),
                ('question', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='replies', to='events.callquestion')),
            ],
        ),
        migrations.AddField(
            model_name='baseevent',
            name='category_override',
            field=models.ForeignKey(blank=True, editable=False, help_text="The category this one event counts under, over its client's.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.clientcategory', verbose_name='counts as'),
        ),
        migrations.AddField(
            model_name='organization',
            name='category',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='clients', to='events.clientcategory'),
        ),
        migrations.CreateModel(
            name='CrewCall',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=128)),
                ('intro', models.TextField(blank=True, help_text='Shown above the events, for members.', verbose_name='Introduction')),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('published', 'Published'), ('open', 'Open'), ('closed', 'Closed')], default='draft', editable=False, max_length=16)),
                ('closes', models.DateTimeField(blank=True, help_text='Answers stop at this time. Leave it empty to close it by hand.', null=True)),
                ('made_on', models.DateTimeField(auto_now_add=True)),
                ('made_by', models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-made_on'],
                'permissions': (('make_crew_calls', 'Make calls for crew chief interest'),),
            },
        ),
        migrations.AddField(
            model_name='callquestion',
            name='call',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='questions', to='events.crewcall'),
        ),
        migrations.AddField(
            model_name='calloption',
            name='call',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='options', to='events.crewcall'),
        ),
        migrations.AddField(
            model_name='callanswer',
            name='call',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='events.crewcall'),
        ),
        migrations.CreateModel(
            name='CrewInvite',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('uid', models.CharField(max_length=128, unique=True)),
                ('sequence', models.PositiveIntegerField(default=0)),
                ('summary', models.CharField(max_length=255)),
                ('start', models.DateTimeField()),
                ('end', models.DateTimeField()),
                ('all_day', models.BooleanField(default=False)),
                ('sent', models.CharField(help_text='A digest of what was sent, to tell when it changes.', max_length=64)),
                ('canceled', models.BooleanField(default=False)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='crew_invites', to='events.baseevent')),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='crew_invites', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='CrewNote',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.TextField()),
                ('written_on', models.DateTimeField(auto_now_add=True)),
                ('updated_on', models.DateTimeField(auto_now=True)),
                ('author', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='crew_notes', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='crew_notes', to='events.baseevent')),
            ],
            options={
                'ordering': ['written_on'],
            },
        ),
        migrations.CreateModel(
            name='CrewSignup',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('note', models.CharField(blank=True, max_length=128)),
                ('arrives', models.DateTimeField(blank=True, help_text="When they'll get there, if late. Empty: from the start.", null=True)),
                ('leaves', models.DateTimeField(blank=True, help_text='When they have to leave, if early. Empty: to the end.', null=True)),
                ('signed_up_on', models.DateTimeField(auto_now_add=True)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='signups', to='events.baseevent')),
                ('occurrences', models.ManyToManyField(blank=True, related_name='signups', to='events.eventoccurrence')),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='crew_signups', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['signed_up_on'],
            },
        ),
        migrations.CreateModel(
            name='EventGroup',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=128)),
                ('lnl_own', models.BooleanField(default=False, help_text='Nobody is billed for any of them.', verbose_name="LNL's own events")),
                ('notes', models.TextField(blank=True)),
                ('reviewed_on', models.DateTimeField(blank=True, editable=False, null=True)),
                ('created_on', models.DateTimeField(auto_now_add=True)),
                ('picture', models.FileField(blank=True, help_text='Shown on its crew chief call card and its GBM slide.', upload_to=events.models.event.picture_name)),
                ('one_survey', models.BooleanField(default=True, help_text='Each requester gets one survey about all its events, once the last is over, instead of one for each.', verbose_name='One survey for the whole group')),
                ('survey_sent', models.BooleanField(default=False, editable=False, help_text="The group's one survey has been sent (events.surveys).")),
                ('location', models.ForeignKey(blank=True, help_text='Where its events are, unless one says otherwise.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.location')),
                ('payer', models.ForeignKey(blank=True, help_text='Pays for every event in the group. A show with another payer goes elsewhere.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.organization')),
                ('reviewed_by', models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created_on', 'name'],
            },
        ),
        migrations.CreateModel(
            name='Document',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('estimate', 'Estimate'), ('quote', 'Quote'), ('invoice', 'Invoice')], max_length=8)),
                ('version', models.PositiveIntegerField()),
                ('total', models.DecimalField(decimal_places=2, max_digits=10)),
                ('file', models.FileField(upload_to=events.models.files.document_file_name)),
                ('lines', models.JSONField(blank=True, default=list, editable=False, help_text='What it says, for showing it on a page (documents.snapshot). Empty on invoices.')),
                ('sent_on', models.DateTimeField(default=django.utils.timezone.now)),
                ('sent_to', models.TextField(blank=True, help_text='The addresses it was emailed to. Empty if it was handed over.')),
                ('accepted_on', models.DateTimeField(blank=True, null=True)),
                ('accepted_by', models.CharField(blank=True, help_text='Who said yes for the client.', max_length=128)),
                ('accepted_note', models.CharField(blank=True, max_length=255)),
                ('accepted_recorded_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='documents', to='events.baseevent')),
                ('sent_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('group', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='documents', to='events.eventgroup')),
            ],
            options={
                'ordering': ['-sent_on', '-pk'],
            },
        ),
        migrations.CreateModel(
            name='DeckSlide',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order', models.PositiveSmallIntegerField(default=100)),
                ('line', models.CharField(blank=True, help_text="Shown under the event's details, such as Load-in at 4 PM.", max_length=200, verbose_name='Your line')),
                ('list_parts', models.BooleanField(default=False, help_text='Each part on the calendar, or each event of a group, with its time.', verbose_name='List its parts')),
                ('title', models.CharField(blank=True, help_text="Instead of the event's name.", max_length=128)),
                ('when', models.CharField(blank=True, help_text="Instead of the event's day and time.", max_length=128)),
                ('where', models.CharField(blank=True, help_text="Instead of the event's place and client.", max_length=128)),
                ('picture', models.FileField(blank=True, help_text="Instead of the event's picture.", upload_to=events.models.calls.slide_picture_name)),
                ('hide_picture', models.BooleanField(default=False)),
                ('hide_pitches', models.BooleanField(default=False)),
                ('hide_services', models.BooleanField(default=False)),
                ('chief_lines', models.JSONField(blank=True, default=dict)),
                ('override_basis', models.JSONField(blank=True, default=dict, editable=False)),
                ('downloaded', models.CharField(blank=True, editable=False, max_length=64)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='deck_slides', to='events.baseevent')),
                ('hidden_departments', models.ManyToManyField(blank=True, related_name='+', to='events.category')),
                ('group', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='deck_slides', to='events.eventgroup')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.AddField(
            model_name='calloption',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='call_options', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='ccreport',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='eventattachment',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='attachments', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='reportreminder',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='events.eventgroup'),
        ),
        migrations.AddConstraint(
            model_name='eventattachment',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('event__isnull', False), ('group__isnull', True)), models.Q(('event__isnull', True), ('group__isnull', False)), _connector='OR'), name='attachment_on_an_event_or_a_group'),
        ),
        migrations.AddField(
            model_name='eventkind',
            name='default_lnl_contact_position',
            field=models.ForeignKey(blank=True, help_text='Whoever holds this position, or stands in for it, becomes the LNL contact on a new event of this kind.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounts.officer', verbose_name='Default LNL contact'),
        ),
        migrations.AddField(
            model_name='eventkind',
            name='default_location',
            field=models.ForeignKey(blank=True, help_text='Filled in on a new event of this kind.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.location'),
        ),
        migrations.AddField(
            model_name='eventkind',
            name='default_payer',
            field=models.ForeignKey(blank=True, help_text='Filled in on a new event of this kind.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.organization'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='kind',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.eventkind'),
        ),
        migrations.AddField(
            model_name='eventlocation',
            name='event',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='places', to='events.baseevent'),
        ),
        migrations.AddField(
            model_name='eventlocation',
            name='location',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='event_places', to='events.location'),
        ),
        migrations.AddField(
            model_name='eventsubtype',
            name='kind',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='subtypes', to='events.eventkind'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='subtype',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.eventsubtype'),
        ),
        migrations.AddField(
            model_name='eventlocation',
            name='role',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.locationrole'),
        ),
        migrations.AddField(
            model_name='optionanswer',
            name='answer',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='options', to='events.callanswer'),
        ),
        migrations.AddField(
            model_name='optionanswer',
            name='choices',
            field=models.ManyToManyField(blank=True, related_name='answers', to='events.callchoice'),
        ),
        migrations.AddField(
            model_name='optionanswer',
            name='option',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='events.calloption'),
        ),
        migrations.AddField(
            model_name='position',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='positions', to='events.baseevent'),
        ),
        migrations.AddField(
            model_name='position',
            name='from_group',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='copies', to='events.position'),
        ),
        migrations.AddField(
            model_name='position',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='positions', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='position',
            name='occurrences',
            field=models.ManyToManyField(blank=True, help_text='The occurrences they are called for. None means the whole event.', related_name='positions', to='events.eventoccurrence'),
        ),
        migrations.AddField(
            model_name='position',
            name='person',
            field=models.ForeignKey(blank=True, help_text='Leave empty while somebody is still wanted.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='positions', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='crewattendancerecord',
            name='position',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.position'),
        ),
        migrations.AddField(
            model_name='hours',
            name='position',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='hours', to='events.position'),
        ),
        migrations.AddField(
            model_name='positionarea',
            name='category',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='crew_areas', to='events.category'),
        ),
        migrations.AddField(
            model_name='positionarea',
            name='position',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='areas', to='events.position'),
        ),
        migrations.AddField(
            model_name='positioninterest',
            name='person',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='position_interests', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='positioninterest',
            name='position',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='interests', to='events.position'),
        ),
        migrations.AddField(
            model_name='program',
            name='default_payer',
            field=models.ForeignKey(blank=True, help_text='Filled in on new events under it.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.organization'),
        ),
        migrations.AddField(
            model_name='program',
            name='lnl_contact',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='programs', to=settings.AUTH_USER_MODEL, verbose_name='LNL contact'),
        ),
        migrations.AddField(
            model_name='eventgroup',
            name='program',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='groups', to='events.program'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='program',
            field=models.ForeignKey(blank=True, help_text="For an event in a group, the group's.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.program'),
        ),
        migrations.AddField(
            model_name='pullitem',
            name='event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='pull_list', to='events.baseevent'),
        ),
        migrations.AddField(
            model_name='pullitem',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='pull_list', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='pullitem',
            name='source',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.location', verbose_name='pull from'),
        ),
        migrations.AddField(
            model_name='serviceanswer',
            name='line',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='events.serviceinstance'),
        ),
        migrations.AddField(
            model_name='serviceprompt',
            name='service',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='prompts', to='events.service'),
        ),
        migrations.AddField(
            model_name='serviceanswer',
            name='prompt',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='answers', to='events.serviceprompt'),
        ),
        migrations.AddField(
            model_name='slidedeck',
            name='made_by',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='deckslide',
            name='deck',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='slides', to='events.slidedeck'),
        ),
        migrations.AddField(
            model_name='statuschange',
            name='by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='statuschange',
            name='event',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='status_changes', to='events.baseevent'),
        ),
        migrations.AddField(
            model_name='surveyquestion',
            name='category',
            field=models.ForeignKey(blank=True, help_text='Only asked when the event has this kind of service.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.category'),
        ),
        migrations.AddField(
            model_name='surveyanswer',
            name='question',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='answers', to='events.surveyquestion'),
        ),
        migrations.AddField(
            model_name='surveyresponse',
            name='event',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='survey_responses', to='events.baseevent'),
        ),
        migrations.AddField(
            model_name='surveyresponse',
            name='group',
            field=models.ForeignKey(blank=True, help_text='Answered for the whole group, on its one survey.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='survey_responses', to='events.eventgroup'),
        ),
        migrations.AddField(
            model_name='surveyresponse',
            name='person',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='survey_responses', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='surveyanswer',
            name='response',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='events.surveyresponse'),
        ),
        migrations.AddConstraint(
            model_name='term',
            constraint=models.UniqueConstraint(fields=('term', 'year'), name='unique_term_per_year'),
        ),
        migrations.AddField(
            model_name='officehour',
            name='term',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='office_hours', to='events.term'),
        ),
        migrations.AddConstraint(
            model_name='calendarfollow',
            constraint=models.UniqueConstraint(fields=('person', 'event'), name='one_follow_per_person_and_event'),
        ),
        migrations.AddConstraint(
            model_name='callreply',
            constraint=models.UniqueConstraint(fields=('answer', 'question'), name='call_reply_once'),
        ),
        migrations.AddConstraint(
            model_name='callanswer',
            constraint=models.UniqueConstraint(fields=('call', 'person'), name='call_answer_once'),
        ),
        migrations.AddConstraint(
            model_name='crewsignup',
            constraint=models.UniqueConstraint(fields=('event', 'person'), name='one_signup_per_person_and_event'),
        ),
        migrations.AddConstraint(
            model_name='calloption',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('event__isnull', True), ('group__isnull', False)), models.Q(('event__isnull', False), ('group__isnull', True)), _connector='OR'), name='call_option_event_or_group'),
        ),
        migrations.AddConstraint(
            model_name='calloption',
            constraint=models.UniqueConstraint(fields=('call', 'event'), name='call_option_event_once'),
        ),
        migrations.AddConstraint(
            model_name='calloption',
            constraint=models.UniqueConstraint(fields=('call', 'group'), name='call_option_group_once'),
        ),
        migrations.AddConstraint(
            model_name='eventsubtype',
            constraint=models.UniqueConstraint(fields=('kind', 'name'), name='unique_subtype_name_per_kind'),
        ),
        migrations.AddConstraint(
            model_name='optionanswer',
            constraint=models.UniqueConstraint(fields=('answer', 'option'), name='option_answer_once'),
        ),
        migrations.AddConstraint(
            model_name='positionarea',
            constraint=models.UniqueConstraint(fields=('position', 'category'), name='one_area_per_crew_row_and_category'),
        ),
        migrations.AlterUniqueTogether(
            name='positioninterest',
            unique_together={('position', 'person')},
        ),
        migrations.AddConstraint(
            model_name='pullitem',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('event__isnull', False), ('group__isnull', True)), models.Q(('event__isnull', True), ('group__isnull', False)), _connector='OR'), name='pull_item_on_an_event_or_a_group'),
        ),
        migrations.AlterUniqueTogether(
            name='serviceanswer',
            unique_together={('line', 'prompt')},
        ),
        migrations.AddConstraint(
            model_name='deckslide',
            constraint=models.CheckConstraint(condition=models.Q(('event__isnull', True), ('group__isnull', True), _connector='OR'), name='deck_slide_event_or_group'),
        ),
        migrations.AddConstraint(
            model_name='surveyresponse',
            constraint=models.UniqueConstraint(fields=('event', 'person'), name='one_survey_per_person_and_event'),
        ),
    ]
