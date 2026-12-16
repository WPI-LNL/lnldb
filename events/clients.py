"""The yearly check of a client's details: its email, people, fund and worktag.

The person in charge confirms them once each academic year, which starts in August. A scheduled job asks them when their
client has something coming up and this year's check hasn't been done. Each check is an ``OrgBillingVerificationEvent``,
the record officers already made by hand. It never replaces confirming the worktag for each bill, which finance does.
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
    """Whether this year's check is still to do. A client whose category isn't checked every year (an outside client,
    a test) has no Workday details to keep up to date."""
    if org.archived or (org.category is not None and not org.category.checked_yearly):
        return False
    latest = last_check(org)
    return latest is None or latest.date < year_start()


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
    return Organization.objects.filter(Q(events__in=coming) | Q(billedevents__in=coming), archived=False) \
        .exclude(category__checked_yearly=False).exclude(verifications__date__gte=year_start(today)) \
        .exclude(asked_to_check_on__gt=today - ASK_AGAIN).select_related('user_in_charge').distinct()


def expects_sga(event):
    """The event's payer, when its category expects SGA to pay but the event isn't ticked SGA-funded, else None. This
    is usually a slip, but a student organization can pay from its own money, so it only ever warns."""
    if not getattr(event, 'kind', None) or not event.kind.billable or event.lnl_own or getattr(event, 'is_sga_funded', True):
        return None
    payer = event.org_to_be_billed
    if payer is not None and payer.category is not None and payer.category.expects_sga_funding:
        return payer
    return None


def sga_warning(payer):
    """What to say when ``expects_sga`` finds a payer."""
    return "%s is a %s, but this event isn't SGA-funded. If SGA is paying, tick SGA-funded under Billing." % (
        payer, payer.category)


def fund_mismatch(org):
    """What to say when a client's category and its Workday fund disagree about whether it is a student organization,
    else None. Finance goes by the fund (``finance.models.client_type_for``), so the page says which one counts."""
    from finance.models import student_org_workday_fund
    if org.category is None or org.workday_fund is None:
        return None
    fund_says = org.workday_fund == student_org_workday_fund()
    if fund_says == org.category.expects_sga_funding:
        return None
    if fund_says:
        return "It is a %s, but its Workday fund (%s) is the student organization fund. Finance counts it as a " \
               "student organization, from the fund." % (org.category, org.workday_fund)
    return "It is a %s, but its Workday fund (%s) isn't the student organization fund. Finance counts it as a " \
           "department, from the fund." % (org.category, org.workday_fund)
