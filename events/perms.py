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
  hours, billing details and sensitive notes, change the whole crew, and change the charges until the event is reviewed
  for billing. After that the charges are for officers;
- assigned crew (``positions__person``): view it. Its pull list is theirs to keep too, which ``events.crew`` decides;
- the contact, the client's associated people, and the person who submitted it for as long as they are a member of LNL:
  view, edit text and times, attachments and billing details. They get ``edit_event_fund`` on it too, but the price
  list, fees and payer ask for that permission site-wide, so those stay with officers;
- the client's owner: the same as the client's people. Changing an event's requester or clients, and canceling it, are
  for officers;
- the LNL contact: view it, and call its rain plan;
- anyone with hours on it (``hours__user``): view it. They can leave a note about it too (``events.reports.may_note``);
- the payer's people and its owner: view it, before it is confirmed too, with its billing details, quote and bill. Their
  ``bill_event`` on it only opens its bill and quote that early (``pdfs.views.check_can_view_bill``) and lists its
  older quotes and when each bill was sent on the Billing tab; sending a bill asks for it site-wide. They change
  nothing. ``edit_org_billing`` is listed for them too, but it is a client's permission, so an event's rule is never
  asked about it and they don't get it.

``event_images`` comes with several of these and is unused: nothing checks it.

On a client, its associated people can view it, its events, members and billing, and start a transfer; its owner can
also edit it, its billing and its people. A report's author can change or delete it. A crew chief can
see the survey results of their events (``events.surveys.may_see_results``). ``PERMISSION_LOGICS`` at the bottom is the
registry django-permission reads.
"""
import logging

from django.apps import apps
from django.core.exceptions import PermissionDenied
from django.db.models.signals import m2m_changed, post_delete, post_save
from permission.logics import PermissionLogic

from data.backends import in_order
from events.models import Position, loaded

logger = logging.getLogger(__name__)

#: How many events rows this process has saved or deleted. What ``_kept`` keeps is read again once it has gone up.
_changes = 0


def _changed(sender, **kwargs):
    global _changes
    _changes += 1


def listen():
    """Counts every save and delete of an events row (``EventsConfig.ready`` calls this). It listens to the events
    models one by one, the tables between two of them included: a listener for every model would stop Django deleting
    any table's rows in one statement."""
    for model in apps.get_app_config('events').get_models(include_auto_created=True):
        for signal in (post_save, post_delete, m2m_changed):
            signal.connect(_changed, sender=model, dispatch_uid='events.perms.changed')


def _kept(obj, name, read):
    """What ``read()`` gives for the relation ``name`` of ``obj``, asked once however many permissions are checked on the
    object. It is kept on the object itself and nowhere else, so it lasts no longer than the object (a request, for one
    a page loaded), and it is read again once any events row has been saved or deleted in this process. It holds the
    object's rows, never an answer about a person, so one person's check can't answer another's. ``accounts.perms`` keeps
    the events a viewer is tied to the same way, on the viewer, under a name no relation has."""
    kept = obj.__dict__.setdefault('_perm_rows', {})
    if name not in kept or kept[name][0] != _changes:
        kept[name] = (_changes, read())
    return kept[name][1]


def _rows(obj, name):
    """The rows of a relation of ``obj``, such as an event's ``positions``: the ones a page loaded with it (a prefetch),
    or else read once and kept (``_kept``)."""
    found = getattr(obj, name)
    rows = loaded(found)
    return _kept(obj, name, lambda: list(found.all())) if rows is None else rows


def _leads_to(obj, path, user):
    """Whether ``path`` (``contact``, ``org__associated_users``) leads from ``obj`` to this user, without loading the
    people. It uses the rows a page has loaded with ``obj``, and otherwise reads them once (``_kept``)."""
    name, _, rest = path.partition('__')
    if not rest and hasattr(obj, name + '_id'):
        return user.pk is not None and getattr(obj, name + '_id') == user.pk
    found = getattr(obj, name, None)
    if not hasattr(found, 'all'):
        return bool(rest) and _leads_to(found, rest, user)
    if not rest:
        rows = loaded(found)
        if rows is None:
            # Under a name of their own: the relation's name is where its rows are kept (``_rows``)
            return user.pk in _kept(obj, name + ' ids', lambda: set(found.values_list('pk', flat=True)))
        return user in rows
    rows = _rows(obj, name)
    # A third step (the people of a client's associated clients) has always been taken only from a lone row.
    if '__' in rest and len(rows) != 1:
        return False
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
        rows = _rows(obj, 'positions')
        return any(row.person_id == user_obj.pk and all(getattr(row, name) == value for name, value in self.which.items())
                   for row in rows)


class CrewChiefPermLogic(_PositionPermLogic):
    """The event's crew chiefs. The charges are theirs to change until the event is reviewed for billing."""
    which = {'tier': Position.CHIEF}
    perms = ('events.view_events', 'events.event_images',
             'events.event_attachments', 'events.edit_event_times',
             'events.add_event_report', 'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing', 'events.adjust_event_charges',
             'events.edit_event_hours', 'events.event_view_sensitive', 'events.assign_positions')

    def has_perm(self, user_obj, perm, obj=None):
        if perm == 'events.adjust_event_charges' and obj is not None and obj.reviewed:
            return False
        return super().has_perm(user_obj, perm, obj)


class PositionPermLogic(_PositionPermLogic):
    """Everyone on the crew, assigned crew included, sees the event and nothing more."""
    perms = ('events.view_events', 'events.view_hidden_event', 'events.event_images')


class EventContactPermLogic(AssocUsersCustomPermissionLogic):
    """The requester: the one person LNL talks to about the event."""
    field_name = 'contact'
    perms = ('events.view_events', 'events.event_images',
             'events.event_attachments', 'events.edit_event_times',
             'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing')


class EventCreatorPermLogic(AssocUsersCustomPermissionLogic):
    """Whoever submitted it, while they are a member of LNL (``User.is_lnl``). Someone who has left has no tie to it
    through this."""
    field_name = 'submitted_by'
    perms = ('events.view_events', 'events.event_images',
             'events.event_attachments', 'events.edit_event_times',
             'events.edit_event_text',
             'events.view_hidden_event', 'events.edit_event_fund',
             'events.view_event_billing')

    def has_perm(self, user_obj, perm, obj=None):
        return super().has_perm(user_obj, perm, obj) and user_obj.is_lnl


class EventOrgMemberPermLogic(AssocUsersCustomPermissionLogic):
    """The people of the event's clients."""
    field_name = 'org__associated_users'
    perms = ('events.view_events', 'events.event_images',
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
    """The payer's people, its owner included. They see an event nobody else can see yet, and its billing, because they are
    who accepts its quote and pays."""
    field_name = ['billing_org__user_in_charge', 'billing_org__associated_users']
    perms = ('events.bill_event', 'events.edit_org_billing', 'events.view_events', 'events.view_hidden_event',
             'events.view_event_billing')


class ReportAuthorPermLogic(AssocUsersCustomPermissionLogic):
    """Whoever wrote a crew chief report."""
    field_name = 'crew_chief'
    perms = ('events.delete_ccreport', 'events.change_ccreport')


# Asked in this order, the ones that read the least first.
PERMISSION_LOGICS = in_order((
    # On the event itself
    ('events.BaseEvent', EventContactPermLogic()),
    ('events.BaseEvent', LNLContactPermLogic()),
    ('events.BaseEvent', EventCreatorPermLogic()),
    # One query for both, then one or two each
    ('events.BaseEvent', CrewChiefPermLogic()),
    ('events.BaseEvent', PositionPermLogic()),
    ('events.BaseEvent', EventOrgOwnerPermLogic()),
    ('events.BaseEvent', WorkedAtEventPermLogic()),
    ('events.BaseEvent', BillingOrgPermLogic()),
    # One for each client
    ('events.BaseEvent', EventOrgMemberPermLogic()),
    ('events.Organization', OrgOwnerPermLogic()),
    ('events.Organization', OrgMemberPermLogic()),
    ('events.CCReport', ReportAuthorPermLogic()),
))
