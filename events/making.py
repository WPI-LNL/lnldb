"""Starting a new event: what every one begins with, however it is made.

Events are made in four places: the Add event page (``views/mkedrm.py``), the bulk film form (``projection/forms.py``),
copying (``copying.py``) and the admin (``Event2019Admin``). Each builds the event its own way, then calls ``prepare`` before the first save and ``settle``
after it, so none of them can forget the price list, the LNL contact or the payer.
"""
from events import pricing
from events.models import EventKind, Pricelist


def default_pricelist():
    """The price list new events go on: the one marked as the default, else the newest."""
    return Pricelist.objects.filter(is_default_pricelist=True).first() or Pricelist.objects.order_by('pk').last()


def prepare(event, user, ip):
    """Fill in what a new event starts with, before it is saved for the first time: who entered it, the default price list
    and the new discounts, and, where nobody chose one, the LNL contact and payer its program or kind names. Returns it."""
    event.submitted_by, event.submitted_ip = user, ip
    event.uses_new_discounts = True
    if event.pricelist_id is None:
        event.pricelist = default_pricelist()
    if event.kind_id is None:
        event.kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
    kind, program = event.kind, event.program
    if event.lnl_contact_id is None:
        event.lnl_contact = program and program.lnl_contact or kind.default_lnl_contact()
    if event.billing_org_id is None and kind.billable and not event.lnl_own:
        event.billing_org = program and program.default_payer or kind.default_payer
    if kind.purpose == EventKind.Purpose.NOT_OURS:
        event.follow_kind()  # it is only there for the calendar, and nobody confirms what LNL isn't doing
    return event


def settle(event, user, group=None, take_crew=True):
    """Once the event is saved with its clients and services: put it in its group, at its own place and with the group's
    crew (``take_crew``), record that LNL's own bills nobody, and give it the discounts what is booked earns."""
    from events.groups import join
    from finance.billing import sync_lnl_own
    if group is not None:
        join(event, group, user, keep_place=True, take_crew=take_crew)
    else:
        sync_lnl_own(event, user)
    pricing.apply_automatic_discounts(event)
    return event
