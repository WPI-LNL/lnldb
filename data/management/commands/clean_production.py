"""Clean production's old rows, once, on deploy day after ``migrate`` and ``load_reference`` (``docs/plans/dev-data.md``,
phase 5; ``docs/develop/deploy.rst``)::

    python manage.py clean_production            # print what it would do, and change nothing
    python manage.py clean_production --apply

Migrations only add grants, and the load never removes one, so what production loses is here, printed first:

1. the grants ``claudes-plan`` takes away: Officer's ``add_officer`` (officer positions are a superuser's), and the
   AVP group's billing, closing and client billing checks, which are the Treasurer's (Officer keeps them);
2. every permission no code defines, with every grant of it: those of removed models and features, and
   ``event_images`` and ``create_org_event``. The removed models' content types stay, so their history can still be
   read;
3. the ``test`` group;
4. links between clients, and from people to clients, that point at a client no longer there;
5. a training type's description that is still a placeholder in brackets;
6. tables no code uses, last, since MySQL can't undo dropping one.

It also lists rooms and extras that share a name, for someone to merge by hand in the admin. It is safe to run again:
what is gone isn't found twice.
"""
import re

from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Count

#: The AVP group's grants that are the Treasurer's, by app (the old ``events`` 0126).
TREASURERS = {
    'finance': ['%s_%s' % (action, model) for model in ('billing', 'billingemail', 'multibilling', 'multibillingemail')
                for action in ('add', 'change', 'delete', 'view')],
    'events': ['bill_event', 'close_event', 'edit_org_billing'] + [
        '%s_orgbillingverificationevent' % action for action in ('add', 'change', 'delete', 'view')],
}

#: Grants taken from a group, by the group's name: the app and codenames.
TAKEN = {
    'Officer': {'accounts': ['add_officer']},
    'AVP': TREASURERS,
}

#: Tables no code uses, in the order they can be dropped: Django's own user tables from before ``accounts``, the old
#: CAS sign-in's tickets, South's history and a table of the old inventory.
OLD_TABLES = (
    'auth_user_groups', 'auth_user_user_permissions', 'auth_user',
    'django_cas_ng_proxygrantingticket', 'django_cas_ng_sessionticket', 'django_cas_pgtiou',
    'django_cas_session_service_ticket', 'django_cas_tgt',
    'south_migrationhistory', 'inventory_equipmentuserguide',
)

#: Links whose rows can point at a client that is gone: the table, and its columns that name a client.
CLIENT_LINKS = (
    ('events_organization_associated_users', ('organization_id',)),
    ('events_organization_associated_orgs', ('from_organization_id', 'to_organization_id')),
)

def many(count, thing):
    """``3 grants``, ``1 grant``."""
    return '%d %s%s' % (count, thing, '' if count == 1 else 's')


PLACEHOLDER = re.compile(r'^\s*\[.*\]\s*$', re.DOTALL)


def undefined_permissions():
    """Every permission whose model is gone, or that its model doesn't declare."""
    declared = set()
    for model in apps.get_models():
        content_type = ContentType.objects.get_for_model(model, for_concrete_model=False)
        declared.update((content_type.pk, '%s_%s' % (action, model._meta.model_name))
                        for action in model._meta.default_permissions)
        declared.update((content_type.pk, codename) for codename, _ in model._meta.permissions)
    return [permission for permission in Permission.objects.select_related('content_type').order_by(
        'content_type__app_label', 'codename') if (permission.content_type_id, permission.codename) not in declared]


def dangling_links():
    """The link rows that point at a client no longer there, by table: how many, and the condition that finds them."""
    found = []
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        for table, columns in CLIENT_LINKS:
            where = ' OR '.join('%s NOT IN (SELECT id FROM %s)' % (quote(column), quote('events_organization'))
                                for column in columns)
            cursor.execute('SELECT COUNT(*) FROM %s WHERE %s' % (quote(table), where))
            count = cursor.fetchone()[0]
            if count:
                found.append((table, count, where))
    return found


class Command(BaseCommand):
    help = "Clean production's old grants, permissions, links and tables, once, after migrate and load_reference."

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Make the changes. Without it, only print them.')

    def say(self, text):
        self.stdout.write(text)

    def handle(self, *args, **options):
        apply = options['apply']
        self.say('Changing the database.' if apply else 'Printing only; nothing changes without --apply.')
        with transaction.atomic():
            self.taken_grants(apply)
            self.permissions(apply)
            self.test_group(apply)
            self.links(apply)
            self.placeholders(apply)
        self.tables(apply)
        self.duplicates()

    def taken_grants(self, apply):
        for name, wanted in TAKEN.items():
            group = Group.objects.filter(name=name).first()
            if group is None:
                continue
            held = [permission for app, codenames in wanted.items()
                    for permission in group.permissions.filter(content_type__app_label=app, codename__in=codenames)]
            if held:
                self.say('%s loses %s: %s' % (name, many(len(held), 'grant'), ', '.join(sorted(
                    '%s.%s' % (permission.content_type.app_label, permission.codename) for permission in held))))
                if apply:
                    group.permissions.remove(*held)

    def permissions(self, apply):
        undefined = undefined_permissions()
        if not undefined:
            return
        by_app = {}
        for permission in undefined:
            by_app.setdefault(permission.content_type.app_label, []).append(permission.codename)
        self.say('%d permissions no code defines, with their grants, go:' % len(undefined))
        for app, codenames in sorted(by_app.items()):
            self.say('  %s: %s' % (app, ', '.join(codenames)))
        pks = [permission.pk for permission in undefined]
        for group in Group.objects.filter(permissions__in=pks).annotate(held=Count('permissions')).order_by('name'):
            self.say('  %s holds %d of them' % (group.name, group.held))
        people = Permission.user_set.through.objects.filter(permission__in=pks).values('user').distinct().count()
        if people:
            self.say('  %d people hold some of them by themselves' % people)
        if apply:
            Permission.objects.filter(pk__in=pks).delete()

    def test_group(self, apply):
        group = Group.objects.filter(name='test').first()
        if group is not None:
            self.say('The test group goes: %s, %s.' % (many(group.permissions.count(), 'grant'),
                                                       many(group.user_set.count(), 'member')))
            if apply:
                group.delete()

    def links(self, apply):
        quote = connection.ops.quote_name
        for table, count, where in dangling_links():
            self.say('%s: removes %s pointing at a client no longer there.' % (table, many(count, 'row')))
            if apply:
                with connection.cursor() as cursor:
                    cursor.execute('DELETE FROM %s WHERE %s' % (quote(table), where))

    def placeholders(self, apply):
        from members.models import TrainingType
        for training in TrainingType.objects.order_by('name'):
            if PLACEHOLDER.match(training.description or ''):
                self.say("%s's description is a placeholder, and is emptied." % training.name)
                if apply:
                    training.description = ''
                    training.save(update_fields=['description'])

    def tables(self, apply):
        present = set(connection.introspection.table_names())
        known = {model._meta.db_table for model in apps.get_models(include_auto_created=True)}
        old = [table for table in OLD_TABLES if table in present and table not in known]
        for table in old:
            with connection.cursor() as cursor:
                cursor.execute('SELECT COUNT(*) FROM %s' % connection.ops.quote_name(table))
                self.say('Table %s, which no code uses, is dropped (%s).' % (table, many(cursor.fetchone()[0], 'row')))
        if apply:
            with connection.cursor() as cursor:
                for table in old:
                    cursor.execute('DROP TABLE %s' % connection.ops.quote_name(table))

    def duplicates(self):
        """Listed only: merging moves events and meetings between rows, which is done by hand."""
        from events.models import Extra, Location
        for row in (Location.objects.values('building__name', 'name').annotate(rows=Count('pk')).filter(rows__gt=1)
                    .order_by('building__name', 'name')):
            self.say('To merge by hand: %d rooms %s in the building %s.' % (row['rows'], row['name'], row['building__name']))
        for row in Extra.objects.values('name').annotate(rows=Count('pk')).filter(rows__gt=1).order_by('name'):
            self.say('To merge by hand: %d extras %s.' % (row['rows'], row['name']))
