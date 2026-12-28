"""The AVP group no longer bills, closes or checks clients' billing: that is the Treasurer's (maintainer, 2026-12-28). It
keeps what comes before billing: reviewing, charges, the price list and payer, quotes, and seeing an event's prices.
Officers keep all of it (``0104`` gave them whatever the AVP had). A database without the group is left alone. Going
back gives the group every one of them, whether or not it had each before."""
from django.db import migrations

#: By app: the Treasurer's permissions the AVP group had.
TREASURERS = {
    'finance': [
        '%s_%s' % (action, model) for model in ('billing', 'billingemail', 'multibilling', 'multibillingemail')
        for action in ('add', 'change', 'delete', 'view')],
    'events': ['bill_event', 'close_event', 'edit_org_billing'] + [
        '%s_orgbillingverificationevent' % action for action in ('add', 'change', 'delete', 'view')],
}


def _named(apps):
    permission = apps.get_model('auth', 'Permission').objects
    return [one for app, codenames in TREASURERS.items()
            for one in permission.filter(content_type__app_label=app, codename__in=codenames)]


def leave(apps, schema_editor):
    for avp in apps.get_model('auth', 'Group').objects.filter(name='AVP'):
        avp.permissions.remove(*_named(apps))


def give_back(apps, schema_editor):
    for avp in apps.get_model('auth', 'Group').objects.filter(name='AVP'):
        avp.permissions.add(*_named(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0125_old_groups_survey_each_event'),
        ('finance', '0032_officer_spending_targets'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(leave, give_back),
    ]
