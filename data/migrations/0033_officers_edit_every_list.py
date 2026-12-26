"""Officers can edit every list in the admin but those a change could break the site with, which stay with superusers
(``docs/plans/admin.md``, A7), such as deleting a radio with its log. The AVP group can edit every one of them that is about events. Officer positions are a
superuser's, so the permission to add one goes from the Officer group.

A new database has neither group yet: ``fixtures/groups.json`` gives Officer the same.

Rolling back takes away what this gave, and gives the one permission back."""
from django.db import migrations

EVERY = ('add', 'change', 'delete', 'view')
#: Lists about events that neither officers nor the AVP could edit.
EVENTS = {
    'events': dict.fromkeys((
        'eventkind', 'eventsubtype', 'program', 'eventgroup', 'locationrole', 'surveyquestion', 'serviceprompt',
        'eventfee', 'eventdiscount'), EVERY),
}
#: The AVP's: those, and the ones officers could edit already.
EVENTS_AVP = {
    'events': {**EVENTS['events'], 'clientcategory': EVERY, 'calendarnote': EVERY, 'reportprompt': EVERY, 'term': EVERY,
               'eventrules': ('change', 'view')},
}
OFFICER = {
    'events': {**EVENTS['events'], 'calendarnote': ('view',), 'reportprompt': ('view',), 'term': ('view',)},
    'meetings': {
        'meeting': ('delete', 'view'), 'meetingtype': ('delete', 'view'), 'targetemaillist': ('delete', 'view'),
        'termmeeting': EVERY, 'mtgattachment': EVERY},
    'access': {
        'access': ('delete',), 'accesslevel': EVERY, 'accessreason': EVERY, 'tempidsettings': ('change', 'view'),
        'tempcard': ('delete',), 'tempcardlog': ('view',), 'keyring': ('delete',)},
    'accounts': {'radio': ('add', 'change', 'view'), 'membershipsettings': ('change', 'view')},
    'data': {'quicklink': EVERY, 'homesection': ('add', 'change', 'view'), 'notification': EVERY},
    'devices': {'laptop': ('add', 'change', 'delete')},
    'finance': dict.fromkeys((
        'spendcategory', 'suggestionrule', 'fundsource', 'revenuesource', 'projecttag', 'partitioncode', 'columnalias',
        'servicecolor'), EVERY),
    'projection': {'pitlevel': ('delete', 'view'), 'projectionist': EVERY, 'pitrequest': EVERY, 'night': EVERY},
}


def _permissions(apps, wanted):
    """Made here where missing, because Django only creates a model's permissions after every migration has run."""
    types, permission = apps.get_model('contenttypes', 'ContentType').objects, apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(
        content_type=types.get_or_create(app_label=app, model=model)[0], codename='%s_%s' % (action, model),
        defaults={'name': 'Can %s %s' % (action, apps.get_model(app, model)._meta.verbose_name)})[0]
        for app, models in wanted.items() for model, actions in models.items() for action in actions]


def _change(apps, name, wanted, give):
    group = apps.get_model('auth', 'Group').objects.filter(name=name).first()
    if group is not None:
        (group.permissions.add if give else group.permissions.remove)(*_permissions(apps, wanted))


def give(apps, schema_editor):
    _change(apps, 'Officer', OFFICER, True)
    _change(apps, 'Officer', {'accounts': {'officer': ('add',)}}, False)
    _change(apps, 'AVP', EVENTS_AVP, True)


def take_back(apps, schema_editor):
    _change(apps, 'Officer', OFFICER, False)
    _change(apps, 'Officer', {'accounts': {'officer': ('add',)}}, True)
    _change(apps, 'AVP', EVENTS_AVP, False)


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0023_graduation_month_and_day'),
        ('accounts', '0040_user_preferences_name'),
        ('data', '0032_club_details'),
        ('devices', '0015_active_members_see_the_admin_password'),
        ('events', '0108_plain_names_and_kept_fees'),
        ('finance', '0028_names_in_sentence_case'),
        ('meetings', '0013_hours_of_notice'),
        ('projection', '0020_pitlevel_purpose'),
    ]

    operations = [migrations.RunPython(give, take_back)]
