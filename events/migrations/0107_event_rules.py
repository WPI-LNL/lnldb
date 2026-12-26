"""Event rules: one row with the numbers events go by (surveys, report reminders, check-in, what is looked for ahead of time,
quotes) and what a quote says, which were written in code. It starts as they were. Officers may see and change it. Rolling
back drops the row, and the code's numbers count again."""
import django.core.validators
import events.models
from django.db import migrations, models


def make_the_row(apps, schema_editor):
    apps.get_model('events', 'EventRules').objects.get_or_create(pk=1)


def _permissions(apps):
    """Made here where missing, because Django only creates a model's permissions after every migration has run."""
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(app_label='events', model='eventrules')
    permission = apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(content_type=content_type, codename='%s_eventrules' % action,
                                             defaults={'name': 'Can %s event rules' % action})[0]
            for action in ('change', 'view')]


def let_officers(apps, schema_editor):
    """A new database has no Officer group yet, and ``fixtures/groups.json`` gives it these."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))


def take_back(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*_permissions(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0106_workday_funds_are_rows'),
    ]

    operations = [
        migrations.CreateModel(
            name='EventRules',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('survey_send_days', models.PositiveSmallIntegerField(default=30, help_text='An event that ended longer ago than this gets no survey.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='Survey sent within (days)')),
                ('survey_open_days', models.PositiveSmallIntegerField(default=60, help_text='How long after the event it takes answers.', verbose_name='Survey open for (days)')),
                ('report_reminder_days', models.CharField(default='1, 8, 15, 22', help_text='How many days after the event a crew chief is reminded of a missing report or hours, soonest first.', max_length=100, validators=[events.models.days_in_order], verbose_name='Report reminders')),
                ('check_in_hours', models.PositiveSmallIntegerField(default=5, help_text="How long after an event's last part ends crew can still check in or out. The event can't close before then.", validators=[django.core.validators.MaxValueValidator(168)], verbose_name='Check-in stays open (hours)')),
                ('missing_payer_days', models.PositiveSmallIntegerField(default=21, help_text="For the weekly email and the Treasurer's Home.", validators=[django.core.validators.MinValueValidator(1)], verbose_name='Look for a missing payer (days ahead)')),
                ('missing_chief_days', models.PositiveSmallIntegerField(default=7, help_text="For the daily email and the Vice President's Home.", validators=[django.core.validators.MinValueValidator(1)], verbose_name='Look for a missing crew chief (days ahead)')),
                ('quote_days', models.PositiveSmallIntegerField(default=7, help_text='The day it expires is printed on it.', validators=[django.core.validators.MinValueValidator(1)], verbose_name='A quote is good for (days)')),
                ('quote_note', models.TextField(blank=True, default='This is a quote of the expected charges based on the current information from the client. Charges may change based on a variety of factors, including additional requests or information from the client, even those received day-of at the event. We will do our best to inform the listed contact of any charges in advance, but this is not guaranteed.', help_text="Under the total, after the kind's own terms. One already made keeps its words.", verbose_name='On quotes and estimates')),
                ('group_quote_note', models.TextField(blank=True, default='These are the expected charges based on what the client has told us so far. They may change if the events do. We will do our best to tell the listed contact about any change in advance.', help_text='On the page that lists its events.', verbose_name="On a group's quotes and estimates")),
            ],
            options={
                'verbose_name': 'event rules',
                'verbose_name_plural': 'event rules',
            },
        ),
        migrations.RunPython(make_the_row, migrations.RunPython.noop),
        migrations.RunPython(let_officers, take_back),
    ]
