"""From master's last migration to today's models."""
import access.models
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0014_superuser_alter_user_class_year'),
        ('accounts', '__first__'),
        ('events', '0020_fee_and_discount_rows'),
    ]

    operations = [
        migrations.CreateModel(
            name='AccessLevel',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(help_text="Exactly as WPI's card access system and its reports show it.", max_length=120, unique=True)),
                ('short_name', models.CharField(help_text='What pages call it, such as Office Group.', max_length=40)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first.')),
            ],
            options={
                'ordering': ('order', 'name'),
            },
        ),
        migrations.CreateModel(
            name='AccessReason',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=60, unique=True)),
                ('ends', models.CharField(choices=[('graduation', 'A set day in their graduation year'), ('next-year', 'A set day next year'), ('never', 'Never (no end date)'), ('typed', 'Typed in each time')], default='graduation', help_text='How the end date is suggested. It can always be changed.', max_length=12)),
                ('month', models.PositiveSmallIntegerField(blank=True, help_text='For a set day: the month, 1 to 12.', null=True, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(12)])),
                ('day', models.PositiveSmallIntegerField(blank=True, help_text="For a set day: the day. 31 means the month's last.", null=True, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(31)])),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first.')),
            ],
            options={
                'ordering': ('order', 'name'),
            },
        ),
        migrations.CreateModel(
            name='Access',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ends', models.DateField(blank=True, help_text='Blank only when a reason never ends.', null=True, verbose_name='End date')),
                ('status', models.CharField(choices=[('to-request', 'To request'), ('requested', 'Requested'), ('active', 'Active'), ('to-remove', 'To remove'), ('removal-requested', 'Removal requested'), ('removed', 'Removed')], default='to-request', max_length=20)),
                ('in_wpi', models.BooleanField(default=False, verbose_name="In WPI's system")),
                ('wpi_ends', models.DateField(blank=True, help_text="The end date WPI's system has. Blank with In WPI's system: it never ends.", null=True, verbose_name="WPI's end date")),
                ('note', models.TextField(blank=True)),
                ('changed', models.DateTimeField(auto_now=True)),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='card_access', to=settings.AUTH_USER_MODEL)),
                ('level', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='holders', to='access.accesslevel')),
                ('reasons', models.ManyToManyField(related_name='+', to='access.accessreason')),
            ],
            options={
                'verbose_name_plural': 'access',
                'ordering': ('level', 'person__last_name', 'person__first_name'),
            },
        ),
        migrations.CreateModel(
            name='AccessRequest',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('made_on', models.DateTimeField(auto_now_add=True)),
                ('file', models.FileField(upload_to=access.models.request_file_name)),
                ('made_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-made_on',),
            },
        ),
        migrations.CreateModel(
            name='KeyRing',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('label', models.CharField(max_length=40, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first, everywhere rings are listed.')),
                ('remind_days', models.PositiveSmallIntegerField(blank=True, help_text="Remind the owner after it's been out this many days, and again every that many days. Blank for never.", null=True, verbose_name='Remind after (days)')),
                ('since', models.DateField(blank=True, help_text='When it left the box.', null=True)),
                ('reminded_on', models.DateField(blank=True, null=True)),
                ('holder', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='key_rings', to=settings.AUTH_USER_MODEL)),
                ('owner', models.ForeignKey(blank=True, help_text="Who it belongs to: told when it moves, sets its reminder, and reminded who has it when it's out too long.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='owned_key_rings', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'key ring',
                'ordering': ('order', 'label'),
                'permissions': (('use_keyring', 'Take key rings out of the lockbox and bring them back'),),
            },
        ),
        migrations.CreateModel(
            name='BoxEvent',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('out', 'Checked out'), ('in', 'Checked in'), ('hand-off', 'Handed off')], max_length=10)),
                ('on', models.DateTimeField(auto_now_add=True)),
                ('by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('to', models.ForeignKey(blank=True, help_text='Who has the ring after; blank when it went back in the box.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('in_box', models.ManyToManyField(blank=True, related_name='+', to='access.keyring', verbose_name='Rings in the box')),
                ('missing', models.ManyToManyField(blank=True, help_text="Rings that should have been in the box and weren't ticked.", related_name='+', to='access.keyring')),
                ('ring', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='moves', to='access.keyring')),
            ],
            options={
                'verbose_name': 'lockbox log entry',
                'verbose_name_plural': 'lockbox log',
                'ordering': ('-on', '-pk'),
            },
        ),
        migrations.CreateModel(
            name='RequestLine',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('removal', models.BooleanField(default=False)),
                ('ends', models.DateField(blank=True, help_text='The end date as sent.', null=True)),
                ('outcome', models.CharField(choices=[('waiting', 'Waiting'), ('done', 'Done'), ('refused', 'Refused')], default='waiting', max_length=10)),
                ('note', models.CharField(blank=True, max_length=200)),
                ('access', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='request_lines', to='access.access')),
                ('request', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lines', to='access.accessrequest')),
            ],
            options={
                'ordering': ('access__level', 'access__person__last_name', 'access__person__first_name'),
            },
        ),
        migrations.CreateModel(
            name='TempCard',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('label', models.CharField(help_text="What's written on it, to tell the cards apart.", max_length=40, unique=True)),
                ('number', models.CharField(blank=True, help_text="The card's 5-digit ID, for campus card access. Only officers see it.", max_length=5, validators=[django.core.validators.RegexValidator('^[0-9]{5}$', 'The card number is 5 digits.')], verbose_name='Card number')),
                ('wpi_id', models.CharField(blank=True, help_text="The card's 9-digit WPI ID. Only officers see it.", max_length=9, validators=[django.core.validators.RegexValidator('^[0-9]{9}$', 'The WPI ID is 9 digits.')], verbose_name='WPI ID')),
                ('state', models.CharField(choices=[('stored', 'Stored'), ('out', 'Out'), ('lost', 'Lost')], default='stored', max_length=10)),
                ('since', models.DateField(blank=True, help_text='When it went out, or was lost.', null=True)),
                ('reminded_on', models.DateField(blank=True, help_text='When its holder was last reminded to bring it back.', null=True)),
                ('holder', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='temp_cards', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'physical temp ID',
                'ordering': ('label',),
            },
        ),
        migrations.CreateModel(
            name='TempCardLog',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('on', models.DateTimeField(auto_now_add=True)),
                ('state', models.CharField(choices=[('stored', 'Stored'), ('out', 'Out'), ('lost', 'Lost')], max_length=10)),
                ('by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('card', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='log', to='access.tempcard')),
                ('holder', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-on', '-pk'),
            },
        ),
        migrations.CreateModel(
            name='TempIDRequest',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('asked_on', models.DateTimeField(auto_now_add=True)),
                ('starts', models.DateField()),
                ('ends', models.DateField()),
                ('why', models.TextField(blank=True)),
                ('physical', models.BooleanField(default=False, help_text='For alumni without WPI IDs only.', verbose_name='I need a physical temp ID')),
                ('status', models.CharField(choices=[('asked', 'Waiting for approval'), ('approved', 'Approved, to put in'), ('declined', 'Declined'), ('done', 'Put in'), ('withdrawn', 'Withdrawn')], default='asked', max_length=10)),
                ('decided_on', models.DateTimeField(blank=True, null=True)),
                ('declined_because', models.TextField(blank=True)),
                ('put_in_on', models.DateTimeField(blank=True, null=True)),
                ('access', models.ForeignKey(blank=True, help_text='The access it made or extended.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='access.access')),
                ('asked_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('card', models.ForeignKey(blank=True, help_text='The physical temp ID handed over for it.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='loans', to='access.tempcard')),
                ('decided_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('events', models.ManyToManyField(blank=True, related_name='+', to='events.baseevent')),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='temp_id_requests', to=settings.AUTH_USER_MODEL)),
                ('put_in_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'temp ID request',
                'ordering': ('-asked_on',),
                'permissions': (('approve_tempidrequest', 'Approve or decline temp ID requests'), ('put_in_tempidrequest', "Mark temp IDs put into WPI's system")),
            },
        ),
        migrations.CreateModel(
            name='TempIDSettings',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('days_before', models.PositiveSmallIntegerField(default=7, help_text='The suggested start of a temp ID is this many days before the first day of its events.', verbose_name='Days before the first event')),
                ('days_after', models.PositiveSmallIntegerField(default=2, help_text='The suggested end of a temp ID is this many days after the last day of its events.', verbose_name='Days after the last event')),
                ('card_reminder_days', models.PositiveSmallIntegerField(blank=True, help_text="Whoever has a physical temp ID is reminded this many days after their request's end date, and again every this many days until it's back. Blank for never.", null=True, verbose_name='Remind about physical temp IDs after (days)')),
                ('covering', models.ManyToManyField(blank=True, help_text="A crew chief holding one of these through the event isn't reminded: Current Executive Board.", related_name='+', to='access.accesslevel', verbose_name='Levels that need no temp ID')),
                ('level', models.ForeignKey(blank=True, help_text='The level a temp ID puts someone on: Event Card (Loaner).', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='access.accesslevel')),
                ('office', models.ForeignKey(blank=True, help_text='Said in reminders and on the list of chiefs with no temp ID, since some events only need the office: Office Group.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='access.accesslevel', verbose_name='Office level')),
                ('reason', models.ForeignKey(blank=True, help_text='The reason given for access from a temp ID.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='access.accessreason')),
                ('told_of_requests', models.ManyToManyField(blank=True, help_text='Whoever holds these positions is told of each new request, to approve it.', related_name='+', to='accounts.officer', verbose_name='Told of new requests')),
                ('told_to_put_in', models.ManyToManyField(blank=True, help_text="Whoever holds these positions is told of each approved request, to put it into WPI's system.", related_name='+', to='accounts.officer', verbose_name='Told of approved requests')),
            ],
            options={
                'verbose_name': 'temp ID settings',
                'verbose_name_plural': 'temp ID settings',
            },
        ),
        migrations.AddConstraint(
            model_name='access',
            constraint=models.UniqueConstraint(fields=('person', 'level'), name='access_one_row_per_level'),
        ),
    ]
