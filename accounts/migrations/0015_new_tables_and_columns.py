"""The new tables and columns, from master's last migration to today's models. Old columns stay until the rows migration has read them."""
import django.core.validators
import django.db.models.deletion
import multiselectfield.db.fields
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0014_superuser_alter_user_class_year'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('meetings', '0002_meetingtype_archived'),
        ('projection', '0007_auto_20200628_2036'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='officer',
            options={'verbose_name': 'officer position'},
        ),
        migrations.AlterModelOptions(
            name='userpreferences',
            options={'verbose_name_plural': 'user preferences'},
        ),
        migrations.AddField(
            model_name='officer',
            name='order',
            field=models.PositiveSmallIntegerField(default=100, help_text='Lowest first. If two people stand in for one position, the first wins.'),
        ),
        migrations.AddField(
            model_name='officer',
            name='stands_in_for',
            field=models.ForeignKey(blank=True, help_text='For an interim or incoming officer: the position they act for. New events go to whoever holds this one before the holder of the position itself.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='stand_ins', to='accounts.officer'),
        ),
        migrations.AddField(
            model_name='user',
            name='repeater_agreed_on',
            field=models.DateField(blank=True, null=True, verbose_name='Agreed to the repeater guidelines on'),
        ),
        migrations.AddField(
            model_name='user',
            name='repeater_agreement',
            field=models.CharField(blank=True, choices=[('', 'Not asked'), ('not-now', 'Not now'), ('agreed', 'Agreed'), ('paper', 'Agreed on paper'), ('revoked', 'Revoked')], default='', help_text='Agreed on paper is for the paper forms signed before this was asked here.', max_length=10, verbose_name='Repeater guidelines'),
        ),
        migrations.AddField(
            model_name='userpreferences',
            name='crew_invites',
            field=models.BooleanField(default=True, help_text="Get calendar entries for events you're on the crew of (events.invites)."),
        ),
        migrations.AddField(
            model_name='userpreferences',
            name='meeting_invites_all',
            field=models.BooleanField(default=False, help_text='Calendar invites for every kind of meeting, new kinds too, whatever is ticked.'),
        ),
        migrations.AlterField(
            model_name='officer',
            name='img',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='officer_img', to='accounts.profilephoto', verbose_name='Photo'),
        ),
        migrations.AlterField(
            model_name='officer',
            name='title',
            field=models.CharField(max_length=60, verbose_name='Position'),
        ),
        migrations.AlterField(
            model_name='user',
            name='addr',
            field=models.TextField(blank=True, null=True, verbose_name='Address or office location'),
        ),
        migrations.AlterField(
            model_name='user',
            name='away_exp',
            field=models.DateField(blank=True, null=True, verbose_name='Away until'),
        ),
        migrations.AlterField(
            model_name='user',
            name='carrier',
            field=models.CharField(blank=True, choices=[('', 'Opt-out'), ('txt.att.net', 'AT&T'), ('myboostmobile.com', 'Boost Mobile'), ('mms.cricketwireless.net', 'Cricket'), ('msg.fi.google.com', 'Google Fi'), ('mymetropcs.com', 'Metro PCS'), ('mmst5.tracfone.com', 'Simple Mobile'), ('messaging.sprintpcs.com', 'Sprint'), ('tmomail.net', 'T-Mobile'), ('vtext.com', 'Verizon'), ('vmobl.com', 'Virgin Mobile'), ('vmobile.ca', 'Virgin Mobile Canada'), ('vtext.com', 'Xfinity Mobile')], default='', help_text='Unused: nothing sends texts any more.', max_length=25, null=True, verbose_name='Cellular carrier'),
        ),
        migrations.AlterField(
            model_name='user',
            name='onboarded',
            field=models.BooleanField(default=False, verbose_name='Onboarding complete'),
        ),
        migrations.AlterField(
            model_name='user',
            name='phone',
            field=models.CharField(blank=True, max_length=24, null=True, verbose_name='Phone number'),
        ),
        migrations.AlterField(
            model_name='user',
            name='student_id',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='WPI ID'),
        ),
        migrations.AlterField(
            model_name='user',
            name='wpibox',
            field=models.IntegerField(blank=True, null=True, verbose_name='WPI box number'),
        ),
        migrations.AlterField(
            model_name='userpreferences',
            name='event_edited_field_subscriptions',
            field=multiselectfield.db.fields.MultiSelectField(choices=[('event_name', 'Event name'), ('event_status', 'Status'), ('description', 'Description'), ('location', 'Location'), ('contact', 'Requester'), ('lnl_contact', 'LNL contact'), ('billing_org', 'Payer'), ('datetime_setup_complete', 'Setup complete by'), ('datetime_start', 'Starts'), ('datetime_end', 'Ends'), ('internal_notes', 'Internal notes'), ('billed_in_bulk', 'Billed in bulk'), ('org', 'Client'), ('services', 'Services')], default=['location', 'datetime_setup_complete', 'datetime_start', 'datetime_end'], max_length=171),
        ),
        migrations.AlterField(
            model_name='userpreferences',
            name='ignore_user_action',
            field=models.BooleanField(default=False, help_text='Tick to skip notices about changes you make yourself.'),
        ),
        migrations.CreateModel(
            name='GroupRole',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(choices=[('active', 'Active'), ('officer', 'Officer'), ('associate', 'Associate'), ('away', 'Away'), ('inactive', 'Inactive'), ('alumni', 'Alumni'), ('repeater-manager', 'Repeater Manager'), ('facilities-liaison', 'Facilities Liaison'), ('authorized-caller', 'Authorized Caller')], max_length=30)),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='roles', to='auth.group')),
            ],
            options={
                'ordering': ('pk',),
                'unique_together': {('role', 'group')},
            },
        ),
        migrations.CreateModel(
            name='MembershipSettings',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('activation_events', models.PositiveSmallIntegerField(default=5, help_text='How many different events an associate works to be suggested for Active.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Events to activate')),
                ('activation_meetings', models.PositiveSmallIntegerField(default=3, help_text='How many meetings of any kind they come to.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Meetings to activate')),
                ('activation_weeks', models.PositiveSmallIntegerField(default=17, help_text='How many weeks back those events and meetings count.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Weeks to activate')),
                ('inactive_hours', models.PositiveSmallIntegerField(default=4, help_text='An Active member with fewer entries of hours than this, and fewer meetings than below, is suggested for Inactive.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Hour entries to stay Active')),
                ('inactive_meetings', models.PositiveSmallIntegerField(default=4, validators=[django.core.validators.MinValueValidator(1)], verbose_name='Meetings to stay Active')),
                ('inactive_weeks', models.PositiveSmallIntegerField(default=8, help_text='How many weeks back those hours and meetings count. Someone in no group with any hours or meeting in them is suggested for Associate.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Weeks to stay Active')),
                ('activation_level', models.ForeignKey(blank=True, help_text='The PIT they hold, or any above it. Blank when none is needed.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='projection.pitlevel', verbose_name='PIT to activate')),
                ('meeting_type', models.ForeignKey(blank=True, help_text='The kind of meeting that counts, which Home counts for each member too. Blank for every kind.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='meetings.meetingtype', verbose_name='Kind of meeting to stay Active')),
            ],
            options={
                'verbose_name': 'membership settings',
                'verbose_name_plural': 'membership settings',
            },
        ),
        migrations.CreateModel(
            name='Radio',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(blank=True, help_text='What LNL calls it, such as Spare 3 or Shop.', max_length=40)),
                ('mdc', models.CharField(blank=True, help_text="LNL's radios only: a member's radio sends its owner's.", max_length=32, null=True, unique=True, verbose_name='MDC')),
                ('notes', models.CharField(blank=True, max_length=200)),
                ('checkout', models.BooleanField(default=False, verbose_name='Can be checked out')),
                ('since', models.DateField(blank=True, help_text='When it left the charger.', null=True)),
                ('manufacturer', models.CharField(blank=True, max_length=40)),
                ('radio_model', models.CharField(blank=True, max_length=40, verbose_name='Model')),
                ('serial', models.CharField(blank=True, max_length=60, verbose_name='Serial number')),
                ('needs_help', models.BooleanField(default=False, verbose_name='Needs help programming it')),
                ('status', models.CharField(choices=[('asked', 'Waiting for approval'), ('active', 'In use'), ('turned-down', 'Declined'), ('retired', 'Retired')], default='active', max_length=12)),
                ('holder', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='radios_held', to=settings.AUTH_USER_MODEL)),
                ('owner', models.ForeignKey(blank=True, help_text="Blank for LNL's own radios.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='radios_owned', to=settings.AUTH_USER_MODEL)),
                ('transfer_to', models.ForeignKey(blank=True, help_text='Who the owner asked to transfer it to, until the Repeater Manager decides.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['name', 'manufacturer', 'radio_model', 'pk'],
                'permissions': (('use_radio', "Take LNL's radios out of the charger and bring them back"),),
            },
        ),
        migrations.CreateModel(
            name='RadioChange',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('added', 'Added'), ('approved', 'Approved'), ('turned-down', 'Declined'), ('retired', 'Retired'), ('transfer-asked', 'Asked to transfer'), ('transferred', 'Transferred'), ('transfer-turned-down', 'Declined transfer')], max_length=24)),
                ('note', models.TextField(blank=True)),
                ('on', models.DateTimeField(auto_now_add=True)),
                ('by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('radio', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='changes', to='accounts.radio')),
                ('to', models.ForeignKey(blank=True, help_text='Who a transfer is to.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'member radio log entry',
                'verbose_name_plural': 'member radio log',
                'ordering': ('-on', '-pk'),
            },
        ),
        migrations.CreateModel(
            name='RadioMove',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('out', 'Checked out'), ('in', 'Checked in'), ('hand-off', 'Handed off')], max_length=10)),
                ('on', models.DateTimeField(auto_now_add=True)),
                ('by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('in_charger', models.ManyToManyField(blank=True, related_name='+', to='accounts.radio', verbose_name='Radios in the charger')),
                ('missing', models.ManyToManyField(blank=True, help_text="Radios that should have been in the charger and weren't ticked.", related_name='+', to='accounts.radio')),
                ('radio', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='moves', to='accounts.radio')),
                ('to', models.ForeignKey(blank=True, help_text='Who has the radio after; blank when it went back in the charger.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'radio log entry',
                'verbose_name_plural': 'radio log',
                'ordering': ('-on', '-pk'),
            },
        ),
    ]
