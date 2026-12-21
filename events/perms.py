"""Object permissions for events, clients, crew chief reports and surveys: who gets a permission on one object
because of how they are tied to it.

Django's own permissions are global: an officer with ``events.edit_event_text`` can edit every event. The logics
here (django-permission) add permissions for one object at a time, to the people named on it. For example, a crew
chief of an event gets ``events.edit_event_text`` on that event only, and a client's owner gets
``events.edit_org`` on that client only.

So a view asks either ``user.has_perm('events.x')`` (anyone with the global permission) or
``user.has_perm('events.x', event)`` (the global permission, or one of the rules below for this object). Most
views ask the second, and many ask both with ``or``.

Who gets what on an event (``BaseEvent``):

- crew chiefs (``Position.tier``), lead of a department or not: view, edit text and times, attachments, reports,
  hours, billing details, charges and sensitive notes, and change the whole crew;
- assigned crew (``positions__person``): view it. Its pull list is theirs to keep too, which ``events.crew`` decides;
- the contact, the person who submitted it, and the client's associated people: view, edit text and times,
  attachments and billing details. They get ``edit_event_fund`` on it too, but the price list, fees and payer ask for
  that permission site-wide, so those stay with officers;
- the contact and the client's people, not the person who submitted it: cancel, until the event has happened;
- the client's owner: the same as the client's people. Changing an event's requester or clients is for officers;
- the LNL contact: view it, and call its rain plan;
- anyone with hours on it (``hours__user``): view it. They can leave a note about it too (``events.reports.may_note``);
- the people of the client being billed, and whoever is in charge of it: bill it, edit the client's billing, view it.

``event_images`` comes with several of these and is unused: nothing checks it.

On a client, its associated people can view it, its events, members and billing, and start a transfer; its owner can
also edit it, its billing and its people. A report's author can change or delete it. A crew chief can
see the survey results of their events (``events.surveys.may_see_results``). ``PERMISSION_LOGICS`` at the bottom is the
registry django-permission reads.
"""
import logging

from django.core.exceptions import PermissionDenied
from permission.logics import PermissionLogic

logger = logging.getLogger(__name__)


def _leads_to(obj, path, user):
    """Whether ``path`` (``contact``, ``org__associated_users``) leads from ``obj`` to this user, without loading the
    people. It uses the rows a page has loaded with ``obj``."""
    name, _, rest = path.partition('__')
    if not rest and hasattr(obj, name + '_id'):
        return user.pk is not None and getattr(obj, name + '_id') == user.pk
    found = getattr(obj, name, None)
    if not hasattr(found, 'all'):
        return bool(rest) and _leads_to(found, rest, user)
    rows = found.all()
    if not rest:
        return rows.filter(pk=user.pk).exists() if rows._result_cache is None else user in rows
    rows = list(rows)
    # Who gets in here has always depended on how many rows there are: a third step is only taken from a lone row, and
    # of several rows with people of their own (an event's clients) every second one is passed over.
    if '__' in rest:
        rows = rows if len(rows) == 1 else []
    elif rows and not hasattr(rows[0], rest + '_id'):
        rows = rows[::2]
    return any(_leads_to(row, rest, user) for row in rows)


class AssocUsersCustomPermissionLogic(PermissionLogic):
    """Grants ``perms`` on an object to the users found at ``field_name`` (a lookup such as
    ``org__associated_users``, or a list of them). A user found there who asks for one of ``denied`` is refused
    outright. Never answers a global (object-less) permission check."""
    field_name = 'authorized_users'
    perms = []
    denied = []

    def has_perm(self, user_obj, perm, obj=None):
        if not user_obj.is_authenticated:
            logger.debug("%s not signed in" % user_obj)
            return False
        # Only the permissions this logic knows about.
        if perm not in self.perms and perm not in self.denied:
            logger.debug("%s - permission not recognized" % perm)
            return False
        # A global permission check (no object) is for Django's own backend, not this one.
        if obj is None:
            logger.debug("%s - has_perm called without model instance; denying permission" % perm)
            return False
        if not user_obj.is_active:
            logger.debug("%s is not an active user" % user_obj)
            return False
        if isinstance(self.field_name, str):
            self.field_name = [self.field_name]
        for lookup in self.field_name:
            if _leads_to(obj, lookup, user_obj):
                if perm in self.denied:
                    logger.debug("%s - DENIED for %s in lookup '%s'" % (perm, user_obj, lookup))
                    raise PermissionDenied()
                logger.debug("%s - GRANTED for %s in lookup '%s'" % (perm, user_obj, lookup))
                return True


class _PositionPermLogic(PermissionLogic):
    """What someone's place on an event's crew lets them do to it."""
    perms = ()
    which = {}

    def has_perm(self, user_obj, perm, obj=None):
        if perm not in self.perms or obj is None or not user_obj.is_authenticated or not user_obj.is_active:
            return False
        rows = obj.positions.all()
        if rows._result_cache is None:
            return rows.filter(person=user_obj, **self.which).exists()
        return any(row.person_id == user_obj.pk and all(getattr(row, name) == value for name, value in self.which.items())
                   for row in rows)


class CrewChiefPermLogic(_PositionPermLogic):
    """The event's crew chiefs."""
    which = {'tier': 'chief'}
    perms = ('events.view_events', 'events.event_images',
             'events.event_attachments', 'events.edit_event_times',
             'events.add_event_report', 'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing', 'events.adjust_event_charges',
             'events.edit_event_hours', 'events.event_view_sensitive', 'events.assign_positions')


class PositionPermLogic(_PositionPermLogic):
    """Everyone on the crew, assigned crew included, sees the event and nothing more."""
    perms = ('events.view_events', 'events.view_hidden_event', 'events.event_images')


class EventContactPermLogic(AssocUsersCustomPermissionLogic):
    """The requester: the one person LNL talks to about the event."""
    field_name = 'contact'
    perms = ('events.view_events', 'events.event_images', 'events.cancel_event',
             'events.event_attachments', 'events.edit_event_times',
             'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing')


class EventCreatorPermLogic(AssocUsersCustomPermissionLogic):
    """Whoever submitted it, who can't cancel it as the requester can."""
    field_name = 'submitted_by'
    perms = ('events.view_events', 'events.event_images',
             'events.event_attachments', 'events.edit_event_times',
             'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing')


class EventOrgMemberPermLogic(AssocUsersCustomPermissionLogic):
    """The people of the event's clients."""
    field_name = 'org__associated_users'
    perms = ('events.view_events', 'events.event_images', 'events.cancel_event',
             'events.event_attachments', 'events.edit_event_times',
             'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing')


class EventOrgOwnerPermLogic(AssocUsersCustomPermissionLogic):
    """Whoever is in charge of one of its clients."""
    field_name = 'org__user_in_charge'
    perms = EventOrgMemberPermLogic.perms  # changing an event's requester or clients is for officers


class LNLContactPermLogic(AssocUsersCustomPermissionLogic):
    """The officer looking after it, who can call its rain plan."""
    field_name = 'lnl_contact'
    perms = ('events.view_events', 'events.view_hidden_event', 'events.call_rain_plan')


class WorkedAtEventPermLogic(AssocUsersCustomPermissionLogic):
    """Anyone with hours on it, so they can always find what they worked."""
    field_name = 'hours__user'
    perms = ('events.view_events', 'events.event_images')


class OrgMemberPermLogic(AssocUsersCustomPermissionLogic):
    """A client's people. ``events.create_org_event`` is unused: nothing checks it."""
    field_name = 'associated_users'
    perms = ('events.view_org', 'events.list_org_events', 'events.list_org_members', 'events.create_org_event',
             'events.show_org_billing', 'events.transfer_org_ownership')


class OrgOwnerPermLogic(AssocUsersCustomPermissionLogic):
    """Whoever is in charge of a client."""
    field_name = 'user_in_charge'
    perms = OrgMemberPermLogic.perms + ('events.edit_org', 'events.edit_org_billing', 'events.edit_org_members',
                                        'events.deprecate_org', 'events.list_org_hidden_events')


class BillingOrgPermLogic(AssocUsersCustomPermissionLogic):
    """The payer's people, the one in charge of it included. They see an event nobody else can see yet, because they are
    who accepts its quote."""
    field_name = ['billing_org__associated_users', 'billing_org__user_in_charge']
    perms = ('events.bill_event', 'events.edit_org_billing', 'events.view_events', 'events.view_hidden_event')


class ReportAuthorPermLogic(AssocUsersCustomPermissionLogic):
    """Whoever wrote a crew chief report."""
    field_name = 'crew_chief'
    perms = ('events.delete_ccreport', 'events.change_ccreport')


PERMISSION_LOGICS = (
    ('events.BaseEvent', CrewChiefPermLogic()),
    ('events.BaseEvent', EventContactPermLogic()),
    ('events.BaseEvent', EventCreatorPermLogic()),
    ('events.BaseEvent', LNLContactPermLogic()),
    ('events.BaseEvent', PositionPermLogic()),
    ('events.BaseEvent', WorkedAtEventPermLogic()),
    ('events.BaseEvent', EventOrgMemberPermLogic()),
    ('events.BaseEvent', EventOrgOwnerPermLogic()),
    ('events.BaseEvent', BillingOrgPermLogic()),
    ('events.Organization', OrgMemberPermLogic()),
    ('events.Organization', OrgOwnerPermLogic()),
    ('events.CCReport', ReportAuthorPermLogic()),
)
