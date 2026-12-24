"""Clients: who to ask about adding to a client, and the warnings a client's category and fund give."""
from events.models import Organization


def not_members_of(event, user):
    """The event's clients its requester isn't a member of, that ``user`` may add people to. Saving an event asks about
    these (``views.mkedrm.add_to_clients``): nobody is ever added without being asked for, because a client's members can see
    its billing."""
    if event.contact is None:
        return Organization.objects.none()
    others = event.org.exclude(associated_users=event.contact).exclude(user_in_charge=event.contact)
    return others.filter(pk__in=[org.pk for org in others if user.has_perm('events.edit_org_members', org)])


def sga_warning(event):
    """What to say when SGA-funded and the payer's category disagree, else None. Either way round: a client whose
    category expects SGA funding on an event that isn't SGA-funded, or SGA-funded ticked for a client whose category
    doesn't (SGA-funded charges nothing for LNL's own services, so that one undercharges). Both are usually a slip, but
    a student organization can pay from its own money and SGA can pay for something unusual, so it only ever warns.
    LNL's own events, events nobody is billed for, 2012 events and payers with no category are left alone."""
    if not getattr(event, 'kind', None) or not event.kind.billable or event.lnl_own or not hasattr(event, 'is_sga_funded'):
        return None
    payer = event.org_to_be_billed
    if payer is None or payer.category is None or event.is_sga_funded == payer.category.expects_sga_funding:
        return None
    if event.is_sga_funded:
        return "%s is down as %s, but this event is ticked SGA-funded, so LNL's services are charged to nobody. Unless SGA " \
               "really is paying, untick SGA-funded under Billing." % (payer, payer.category)
    return "%s is down as %s, but this event isn't SGA-funded. If SGA is paying, tick SGA-funded under Billing." % (
        payer, payer.category)


def fund_mismatch(org):
    """What to say when a client's category and its Workday fund disagree about whether it is a student organization,
    else None. Its events count as the category says, or as the fund does when the category doesn't say
    (``finance.models.client_type_answer``), so the page says which."""
    from finance.models import student_org_workday_fund
    category = org.category
    if category is None or org.workday_fund is None or category.counts_as == category.CountsAs.INTERNAL:
        return None
    fund_says = org.workday_fund == student_org_workday_fund()
    category_says = (category.counts_as == category.CountsAs.STUDENT_ORG if category.counts_as
                     else category.expects_sga_funding)
    if fund_says == category_says:
        return None
    counts = category.get_counts_as_display().lower() if category.counts_as else (
        'student organization' if fund_says else 'department')
    return "It is down as %s, but its Workday fund (%s) %s the student organization fund. Finance counts it as %s %s, from the " \
           "%s." % (category, org.workday_fund, 'is' if fund_says else "isn't", 'an' if counts[0] in 'aeiou' else 'a',
                    counts, 'category' if category.counts_as else 'fund')
