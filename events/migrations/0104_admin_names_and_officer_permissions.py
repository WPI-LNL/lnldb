"""Officers can do everything the AVP can (docs/plans/admin.md, A2), so the Officer group gets every permission the AVP
group holds. ``approve_event`` is called what the code has called it since 0027: Django names a permission once, when it
makes it. The models get clearer names in the admin, which changes nothing in the database.

Rolling back takes from the Officer group what it didn't have before."""
from django.db import migrations

MODELS = {
    'events': (
        'baseevent', 'building', 'category', 'ccreport', 'crewattendancerecord', 'discount', 'discountprice', 'event',
        'event2019', 'eventarbitrary', 'eventattachment', 'eventoccurrence', 'extra', 'extrainstance', 'extraprice',
        'fee', 'feeprice', 'hours', 'lighting', 'location', 'officehour', 'organization', 'organizationtransfer',
        'orgbillingverificationevent', 'posteventsurvey', 'pricelist', 'projection', 'quote', 'rental',
        'reportreminder', 'service', 'serviceinstance', 'serviceprice', 'sound'),
    'finance': ('billing', 'billingemail', 'multibilling', 'multibillingemail'),
}
ACTIONS = ('add', 'change', 'delete', 'view')
#: What officers had of those already, which rolling back leaves.
HAD = {
    'add_baseevent', 'view_baseevent', 'add_building', 'change_building', 'add_ccreport', 'change_ccreport',
    'delete_ccreport', 'add_event', 'change_event', 'view_event', 'change_event2019', 'view_event2019', 'add_extra',
    'change_extra', 'add_hours', 'change_hours', 'delete_hours', 'view_hours', 'add_lighting', 'change_lighting',
    'add_location', 'change_location', 'view_officehour', 'add_organization', 'change_organization',
    'view_posteventsurvey', 'add_projection', 'change_projection', 'add_reportreminder', 'add_service',
    'change_service', 'add_sound', 'change_sound', 'manage_hours',
}


def _permissions(apps):
    """Made here where missing, because Django only creates a model's permissions after every migration has run."""
    types, permission = apps.get_model('contenttypes', 'ContentType').objects, apps.get_model('auth', 'Permission')
    hours = types.get_or_create(app_label='events', model='officehour')[0]
    return [permission.objects.get_or_create(content_type=hours, codename='manage_hours',
                                             defaults={'name': 'Manage Office Hours'})[0]] + [
            permission.objects.get_or_create(
                content_type=types.get_or_create(app_label=app, model=model)[0], codename='%s_%s' % (action, model),
                defaults={'name': 'Can %s %s' % (action, apps.get_model(app, model)._meta.verbose_name)})[0]
            for app, models in MODELS.items() for model in models for action in ACTIONS]


def let_officers(apps, schema_editor):
    """A new database has no Officer group yet, and ``fixtures/groups.json`` gives it these."""
    groups = apps.get_model('auth', 'Group').objects
    officer = groups.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))
        for avp in groups.filter(name='AVP'):
            # but those for models that are gone, which open nothing
            officer.permissions.add(*avp.permissions.exclude(
                content_type__model__in=('eventccinstance', 'workshop', 'workshopdate')))


def take_back(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*[one for one in _permissions(apps) if one.codename not in HAD])


def call_it(name):
    def rename(apps, schema_editor):
        apps.get_model('auth', 'Permission').objects.filter(
            content_type__app_label='events', codename='approve_event').update(name=name)
    return rename


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0103_frozen_categories'),
        ('finance', '0024_help_text_wording_6'),
    ]

    operations = [
        migrations.RunPython(let_officers, take_back),
        migrations.RunPython(call_it('Confirm an event'), call_it('Accept an event')),
        migrations.AlterModelOptions(
            name='category',
            options={'ordering': ['order', 'name'], 'verbose_name': 'service category', 'verbose_name_plural': 'service categories'},
        ),
        migrations.AlterModelOptions(
            name='ccreport',
            options={'verbose_name': 'crew chief report'},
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
            name='sound',
            options={'verbose_name': 'sound service from 2012', 'verbose_name_plural': 'sound services from 2012'},
        ),
    ]
