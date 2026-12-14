"""The yearly check of a client's details: its email, people, fund and worktag.

The person in charge confirms them once each academic year, which starts in August. A scheduled job asks them when their
client has something coming up and this year's check hasn't been done. Each check is an ``OrgBillingVerificationEvent``,
the record officers already made by hand. It never replaces confirming the worktag for each bill, which finance does.

Also who may set a client's type, or one event's own, which finance's figures read (``finance.models.client_type_for``).
"""
import datetime

from django.db.models import Q
from django.utils import timezone

from events.models import BaseEvent, Organization
from events.states import BEFORE_REVIEW

#: How long to wait before asking again.
ASK_AGAIN = datetime.timedelta(days=30)


def year_start(today=None):
    """The first day of the academic year."""
    today = today or timezone.localdate()
    return datetime.date(today.year if today.month >= 8 else today.year - 1, 8, 1)


def last_check(org):
    """The latest check of a client's details, or None."""
    return org.verifications.order_by('-date', '-pk').first()


def is_due(org):
    """Whether this year's check is still to do. A client that is one person has nothing to keep up to date."""
    latest = last_check(org)
    return not org.personal and not org.archived and (latest is None or latest.date < year_start())


def not_members_of(event, user):
    """The event's clients its requester isn't a member of, that ``user`` may add people to. Saving an event asks about
    these (``views.mkedrm.add_to_clients``): nobody is ever added without being asked for, because a client's members can see
    its billing."""
    if event.contact is None:
        return Organization.objects.none()
    others = event.org.exclude(associated_users=event.contact).exclude(user_in_charge=event.contact)
    return others.filter(pk__in=[org.pk for org in others if user.has_perm('events.edit_org_members', org)])


def to_ask(today=None):
    """The clients to ask now: one with something coming up, this year's check not done, and not asked lately."""
    today = today or timezone.localdate()
    coming = BaseEvent.objects.filter(state__in=BEFORE_REVIEW, datetime_start__gte=timezone.now(), kind__client_facing=True)
    return Organization.objects.filter(Q(events__in=coming) | Q(billedevents__in=coming), personal=False, archived=False) \
        .exclude(verifications__date__gte=year_start(today)) \
        .exclude(asked_to_check_on__gt=today - ASK_AGAIN).select_related('user_in_charge').distinct()


#: The permission that sets a client's type (event analytics' editing permission). Checked site-wide only, never on the
#: client: a client's own people must not be able to change how their client is counted.
SET_TYPE_PERMISSION = 'analytics.edit_analytics'


def can_set_type(user):
    """Whether ``user`` may set or clear a client's type."""
    return user.has_perm(SET_TYPE_PERMISSION)


#: Either of these, site-wide, sets one event's own client type: officers who set what a show is charged (SGA-funded,
#: the price list), and those who classify for event analytics.
SET_EVENT_TYPE_PERMISSIONS = ('events.edit_event_fund', 'analytics.edit_analytics')


def can_set_event_type(user):
    """Whether ``user`` may set or clear one event's own client type. Site-wide only, never on the event: a client's
    people and its crew chiefs must not change how their show is counted."""
    return any(user.has_perm(perm) for perm in SET_EVENT_TYPE_PERMISSIONS)


def can_see_type(user):
    """Whether ``user`` sees a client's type and where it came from, on a client or an event: officers who see billing
    site-wide, and anyone who may set one."""
    return user.has_perm('events.show_org_billing') or can_set_type(user) or can_set_event_type(user)
