"""
Workday's funds become rows edited in the admin, with what the code said until now: the eight numbers, their names and
their order, and the one that marks a client as a student organization, which Finance Configuration named. That setting
goes, and how close an encumbrance must be to warn or to stretch joins it.

Officers get the funds and Finance Configuration in the admin. The permission rows are made here, as 0006 makes its own,
because Django only creates them after every migration has run. Reversing leaves the grants alone, as 0006 does, and puts
the marked fund's number back in Finance Configuration, which holds only one.
"""
import django.core.validators
from django.db import migrations, models

#: As ``events.models.WORKDAY_FUNDS`` had them.
FUNDS = ((810, 'Student Organization'), (110, 'Operating'), (220, 'Gift'), (250, 'Gift'), (500, 'Gift'), (210, 'Grant'),
         (900, 'Project'), (120, 'Designated'))

GRANTS = (('workdayfund', 'Workday Fund', ('add', 'change', 'delete', 'view')),
          ('financesettings', 'Finance Configuration', ('change', 'view')))


def seed(apps, schema_editor):
    WorkdayFund = apps.get_model('finance', 'WorkdayFund')
    settings = apps.get_model('finance', 'FinanceSettings').objects.first()
    marked = settings.student_org_workday_fund if settings else 810
    funds = list(FUNDS)
    if marked not in dict(FUNDS):
        funds.append((marked, 'Student Organization'))  # typed into the setting, and offered on no form until now
    WorkdayFund.objects.bulk_create(
        WorkdayFund(number=number, name=name, sort_order=10 * place, is_student_org=number == marked)
        for place, (number, name) in enumerate(funds, 1))


def put_back(apps, schema_editor):
    marked = apps.get_model('finance', 'WorkdayFund').objects.filter(is_student_org=True).order_by(
        '-is_active', 'sort_order', 'number').first()
    if marked is not None:
        apps.get_model('finance', 'FinanceSettings').objects.update(student_org_workday_fund=marked.number)


def grant(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    for model, words, actions in GRANTS:
        content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
            app_label='finance', model=model)
        for action in actions:
            permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
                content_type=content_type, codename='%s_%s' % (action, model),
                defaults={'name': 'Can %s %s' % (action, words)})
            officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('finance', '0026_service_colors'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkdayFund',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField(help_text="Workday's number for it: 810 for 810-FD. It can't change once a client, an event or a bill has it. If Workday renumbers a fund, add the new number and retire this one.", unique=True)),
                ('name', models.CharField(help_text='What the forms call it. The number is added after it.', max_length=64)),
                ('is_student_org', models.BooleanField(default=False, help_text="A client paying from it counts as a student organization, and one paying from any other fund as a department. Only used when the client's category doesn't say what its events count as. Past years are counted again too.", verbose_name="Student organizations' fund")),
                ('sort_order', models.PositiveIntegerField(default=0, help_text='Lower numbers appear first in dropdowns.')),
                ('is_active', models.BooleanField(default=True, help_text='Untick to retire a fund. Records that have it keep it; it stops being offered for new ones.')),
            ],
            options={
                'verbose_name': 'Workday Fund',
                'ordering': ('sort_order', 'number'),
            },
        ),
        migrations.RunPython(seed, put_back),
        migrations.RemoveField(
            model_name='financesettings',
            name='student_org_workday_fund',
        ),
        migrations.AddField(
            model_name='financesettings',
            name='encumbrance_close_percent',
            field=models.PositiveSmallIntegerField(default=25, help_text='A Workday line in the queue warns about an open encumbrance whose amount is this close to its own. Raise it to be warned about more of them, and lower it for fewer. It changes only the warning.', validators=[django.core.validators.MaxValueValidator(100)], verbose_name='Warn about encumbrances within (%)'),
        ),
        migrations.AddField(
            model_name='financesettings',
            name='encumbrance_stretch_percent',
            field=models.PositiveSmallIntegerField(default=10, help_text='How much more than its encumbrance a charge may be, as a percent of the charge, and still be covered and close it. Past that, the rest of the line stays in the queue. Encumbrances within it are also suggested first. Matches already made stay as they are.', validators=[django.core.validators.MaxValueValidator(100)], verbose_name='Stretch an encumbrance by up to (%)'),
        ),
        migrations.AlterField(
            model_name='fundsource',
            name='workday_fund_codes',
            field=models.CharField(blank=True, help_text="Comma-separated Fund codes from the export that mean this fund and only this fund. A line whose Fund matches is filled in automatically, so only list a code that names this fund alone. The code on all of LNL's spending says nothing about whose money it was. Leave blank and this fund is never chosen for you.", max_length=192, verbose_name='Workday fund codes'),
        ),
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
