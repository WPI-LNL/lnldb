"""From master's last migration to today's models."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '__first__'),
    ]

    operations = [
        migrations.CreateModel(
            name='Analytics',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ],
            options={
                'permissions': (('view_analytics', 'See analytics'), ('edit_analytics', 'Say what charges on events were for')),
                'managed': False,
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='ChargeKind',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=48, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where it comes in lists. Lowest first.')),
                ('takes_equipment', models.BooleanField(default=False, help_text='A charge of this kind has an equipment type.', verbose_name='is gear')),
                ('purpose', models.CharField(blank=True, choices=[('hired', 'Sub-rentals, which buy or rent weighs'), ('own-gear', "LNL's own gear rented out"), ('rental-fee', "LNL's fee on sub-rentals"), ('unknown', 'Charges no rule places')], help_text='What the site itself uses it for, if anything. One kind for each.', max_length=12)),
            ],
            options={
                'ordering': ('order', 'name'),
            },
        ),
        migrations.CreateModel(
            name='ChargeRule',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order', models.PositiveIntegerField(default=100, help_text='Lowest first.')),
                ('active', models.BooleanField(default=True)),
                ('pattern', models.CharField(blank=True, help_text="A regular expression, found anywhere in the charge's name, capitals or not. Empty is any name.", max_length=255, verbose_name='name has')),
                ('event_pattern', models.CharField(blank=True, help_text="The same, for the event's name.", max_length=255, verbose_name="event's name has")),
                ('source', models.CharField(blank=True, choices=[('', 'Any charge'), ('rental', 'Sub-rentals'), ('oneoff', 'One-off charges')], max_length=8, verbose_name='only on')),
                ('credit', models.BooleanField(default=False, verbose_name='only below zero')),
                ('is_word', models.BooleanField(default=False, help_text='Gathered with the other words a charge has, so one naming several sorts of gear is mixed. Unticked, it decides alone.', verbose_name='one word of several')),
                ('notes', models.CharField(blank=True, help_text='The sort of charge it was written for.', max_length=200)),
            ],
            options={
                'ordering': ('order', 'pk'),
            },
        ),
        migrations.CreateModel(
            name='ChargeSplit',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=10)),
            ],
            options={
                'ordering': ('pk',),
            },
        ),
        migrations.CreateModel(
            name='EquipmentType',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=48, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where it comes in lists. Lowest first.')),
                ('purpose', models.CharField(blank=True, choices=[('mixed', 'Several sorts in one charge, which needs a split'), ('unknown', 'Gear no rule places')], help_text='What the site itself uses it for, if anything. One type for each.', max_length=12)),
                ('purchase_price', models.DecimalField(blank=True, decimal_places=2, help_text='What buying it would cost.', max_digits=10, null=True)),
                ('yearly_upkeep', models.DecimalField(blank=True, decimal_places=2, help_text='What owning it would cost a year: repairs, storage, insurance.', max_digits=10, null=True)),
                ('replace_percent', models.PositiveSmallIntegerField(default=100, help_text='How much of the renting a purchase would replace, in percent.')),
                ('notes', models.TextField(blank=True)),
            ],
            options={
                'ordering': ('order', 'name'),
            },
        ),
        migrations.CreateModel(
            name='HourValue',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day', models.DateField(help_text='The first day it applies to. It holds until the next one, and hours from before the first one take the first.', unique=True)),
                ('hourly', models.DecimalField(decimal_places=2, help_text='Dollars for one hour.', max_digits=7)),
                ('source', models.CharField(blank=True, help_text='Where the figure is from. Shown only here.', max_length=120)),
            ],
            options={
                'verbose_name': 'volunteer hour value',
                'ordering': ('day',),
            },
        ),
        migrations.CreateModel(
            name='KeptReport',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('slug', models.SlugField(help_text='Which report it is.', max_length=40)),
                ('title', models.CharField(max_length=120)),
                ('period', models.CharField(help_text='What it covers, in words.', max_length=120)),
                ('address', models.CharField(blank=True, help_text='The choices it was made with.', max_length=500)),
                ('filename', models.CharField(max_length=160)),
                ('figures', models.TextField(help_text="The report's tables, as CSV.")),
                ('note', models.CharField(blank=True, help_text='What it was kept for.', max_length=120)),
                ('kept_on', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ('-kept_on', '-pk'),
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='Milestone',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day', models.DateField(help_text='The day it took effect.')),
                ('label', models.CharField(help_text='A few words, such as New price list. Everyone who can see analytics reads them.', max_length=60)),
                ('notes', models.TextField(blank=True, help_text='Anything worth keeping about it. Shown only here.')),
            ],
            options={
                'ordering': ('day', 'pk'),
            },
        ),
        migrations.CreateModel(
            name='ChargeChoice',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('split_note', models.CharField(blank=True, max_length=200, verbose_name="why the parts don't add up")),
                ('chosen_on', models.DateTimeField(auto_now=True)),
                ('chosen_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
