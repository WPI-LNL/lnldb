"""Charge kinds, equipment types, the rules that classify charge lines, what was decided for each line, its splits,
and the events left out."""

import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0002_grant_to_finance_readers'),
        ('events', '0061_seed_client_types'),
        ('finance', '0014_kept_invoices'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ChargeKind',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=48, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists. Lowest first.')),
                ('active', models.BooleanField(default=True, help_text='Offered when classifying. Untick instead of deleting.')),
                ('pass_through', models.BooleanField(default=False, help_text="Money passed on to someone else at cost (hired gear, its transport, film rights), so not LNL's own work.")),
                ('takes_equipment_type', models.BooleanField(default=False, help_text='A line of this kind is gear, with a type.')),
                ('purpose', models.CharField(blank=True, choices=[('rented-in', 'Gear hired in: what buy or rent weighs'), ('gear-out', "LNL's own gear rented out"), ('rental-fee', "LNL's fee on rentals, worked out and never stored"), ('fallback', 'Lines no rule matches')], help_text='What the site itself uses this kind for, if anything. One kind for each.', max_length=16)),
                ('notes', models.TextField(blank=True)),
            ],
            options={
                'verbose_name': 'Charge kind',
                'ordering': ['order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='ClassificationRule',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('priority', models.PositiveIntegerField(default=100, help_text='Lowest first.')),
                ('active', models.BooleanField(default=True)),
                ('match_on', models.CharField(choices=[('item', "The line's name"), ('event', "The event's name")], default='item', max_length=8)),
                ('pattern', models.CharField(blank=True, help_text='A regular expression, matched anywhere in the name, capitals or not. Empty matches every line.', max_length=255)),
                ('min_value', models.DecimalField(blank=True, decimal_places=2, help_text='Only lines that come to at least this.', max_digits=10, null=True)),
                ('max_value', models.DecimalField(blank=True, decimal_places=2, help_text='Only lines that come to at most this.', max_digits=10, null=True)),
                ('applies_to', models.CharField(choices=[('any', 'Any line'), ('rental', "Rentals, an event's or a multi-bill's"), ('oneoff', 'One-off charges'), ('multibill', 'Multi-bill charges')], default='any', max_length=10)),
                ('collect', models.BooleanField(default=False, help_text='Gathered with the other words a line matches, so a line naming several sorts of gear is a mixed package. Unticked, a match decides the type outright.', verbose_name='A word for a sort of gear')),
                ('notes', models.TextField(blank=True, help_text='What it is for: the kind of line it was written for.')),
                ('event_kind', models.ForeignKey(blank=True, help_text='Only lines on events of this kind.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.eventkind')),
                ('kind', models.ForeignKey(blank=True, help_text='The kind it decides, if it decides one.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='rules', to='analytics.chargekind')),
            ],
            options={
                'verbose_name': 'Classification rule',
                'ordering': ['priority', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='ChargeClassification',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source', models.CharField(choices=[('auto', 'Decided by a rule'), ('hand', 'Set by a person')], default='auto', max_length=4)),
                ('reviewed', models.BooleanField(default=False, help_text="A person accepted the rule's answer as it is.")),
                ('split_note', models.TextField(blank=True, help_text="Needed when the splits don't come to the line's amount.", verbose_name="Why the splits don't add up")),
                ('updated_on', models.DateTimeField(auto_now=True)),
                ('multibill_charge', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='classification', to='finance.multibillingcharge')),
                ('oneoff', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='classification', to='events.eventarbitrary')),
                ('rental', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='classification', to='events.rental')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('vendor', models.ForeignKey(blank=True, help_text="For a line with no vendor of its own. A rental's own vendor wins.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='events.vendor')),
                ('kind', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='lines', to='analytics.chargekind')),
                ('rule', models.ForeignKey(blank=True, help_text="The rule that decided the kind, for a rule's row.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='lines', to='analytics.classificationrule')),
            ],
            options={
                'verbose_name': 'Charge classification',
            },
        ),
        migrations.CreateModel(
            name='EquipmentType',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=48, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists. Lowest first.')),
                ('active', models.BooleanField(default=True, help_text='Offered when classifying. Untick instead of deleting.')),
                ('purpose', models.CharField(blank=True, choices=[('mixed', 'A line of several sorts of gear, which needs a split'), ('fallback', 'Gear no rule matches')], help_text='What the site itself uses this type for, if anything. One type for each.', max_length=16)),
                ('purchase_price', models.DecimalField(blank=True, decimal_places=2, help_text='What buying this gear would cost, for buy or rent.', max_digits=10, null=True)),
                ('yearly_upkeep', models.DecimalField(blank=True, decimal_places=2, help_text='What owning it would cost each year: repairs, storage, insurance.', max_digits=10, null=True)),
                ('replace_share', models.DecimalField(decimal_places=2, default=Decimal('1.00'), help_text='How much of this hiring a purchase would replace, from 0 to 1. 1 is all of it.', max_digits=4)),
                ('notes', models.TextField(blank=True)),
                ('goes_with', models.ManyToManyField(blank=True, help_text="Found in one line with this type, these don't make it a mixed package: a lighting package with its own power cable is lighting.", related_name='+', to='analytics.equipmenttype')),
            ],
            options={
                'verbose_name': 'Equipment type',
                'ordering': ['order', 'name'],
            },
        ),
        migrations.AddField(
            model_name='classificationrule',
            name='equipment_type',
            field=models.ForeignKey(blank=True, help_text='The equipment type it decides, if any.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='rules', to='analytics.equipmenttype'),
        ),
        migrations.CreateModel(
            name='ChargeSplit',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=10)),
                ('notes', models.CharField(blank=True, max_length=200)),
                ('classification', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='splits', to='analytics.chargeclassification')),
                ('equipment_type', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='splits', to='analytics.equipmenttype')),
            ],
            options={
                'verbose_name': 'Split',
                'ordering': ['pk'],
            },
        ),
        migrations.AddField(
            model_name='chargeclassification',
            name='equipment_type',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='lines', to='analytics.equipmenttype'),
        ),
        migrations.CreateModel(
            name='EventExclusion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reason', models.TextField()),
                ('added_on', models.DateTimeField(auto_now_add=True)),
                ('added_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('event', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='analytics_exclusion', to='events.baseevent')),
            ],
            options={
                'verbose_name': 'Event left out',
                'verbose_name_plural': 'Events left out',
            },
        ),
        migrations.AddConstraint(
            model_name='chargeclassification',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('multibill_charge__isnull', True), ('oneoff__isnull', True), ('rental__isnull', False)), models.Q(('multibill_charge__isnull', True), ('oneoff__isnull', False), ('rental__isnull', True)), models.Q(('multibill_charge__isnull', False), ('oneoff__isnull', True), ('rental__isnull', True)), _connector='OR'), name='analytics_classification_exactly_one_line'),
        ),
    ]
