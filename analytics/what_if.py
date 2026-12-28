"""The What if report: what a period's events would come to on another price list, with a percent on top of it.

``finance/activity.py`` prices each event again (``OtherList``), with the same code that priced it the first time. This
lays the two prices side by side, added up a few ways, and lists what the new list has no price for.

What is compared is LNL's own part of a price: its services and extras after discounts and fees, and its fee on
sub-rentals. Sub-rentals and one-off charges cost the same on any list, so they would only make a change look smaller.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

from django.urls import reverse
from django.utils.text import slugify

from events.making import default_pricelist
from events.models import Discount, Extra, Fee, Pricelist, Service
from finance import activity
from finance.models import ZERO, ClientType, dollars
from finance.reports import Column, Report, Row, Section, Stat, percent, plural

from .charts import COUNTED_NOTE, NO_CLIENT, Number, Select, client_group, find_visible

#: How many events are listed under *Largest changes*.
LARGEST = 20
RENTAL_FEE, NO_PLACE = 'Rental fee', 'No place given'
#: The bands *How far each event moves* puts the size of a change in: its lowest, in dollars, and its words.
BANDS = ((250, 'by $250 or more'), (100, 'by $100 to $250'), (25, 'by $25 to $100'), (0, 'by less than $25'))
NO_CHANGE = 'No change'
CLIENT = 'Client'
#: What an item in *Prices to look at* is called, by the first part of its key.
SORTS = {'service': 'Service', 'extra': 'Extra', activity.DISCOUNT: 'Discount', activity.FEE: 'Fee'}
NOTES = (
    "Each event keeps the services, extras, discounts and fees it booked, at the chosen list's rates. Now has the prices "
    "frozen when it was quoted or billed. The new list takes their place.",
    "Only LNL's own part of a price is here: services and extras after discounts and fees, and the fee on sub-rentals. "
    "Sub-rentals and one-off charges cost the same on any list.",
    "Change for clients leaves out SGA-funded events and LNL's own, which pay nothing for LNL's work on any list.",
    "The percent goes on every service's and extra's price. Discounts and fees are percents of those, so they follow. The "
    "fee on sub-rentals is a percent of what the gear cost, so only the list's own percent moves it.",
    "Anything the list has no price for keeps the price it had.",
    COUNTED_NOTE,
)


class Priced(NamedTuple):
    """One event at the price it has and at the one it would have, each a ``finance.activity.Work``."""
    now: object
    then: object

    @property
    def change(self):
        return _part(self.then) - _part(self.now)

    @property
    def payer(self):
        """Who the event is paid by. Only a client pays for LNL's work: SGA pays for sub-rentals and one-off charges."""
        if self.now.is_sga_funded:
            return 'SGA'
        return 'Nobody' if self.now.client_type == ClientType.INTERNAL else CLIENT


def _part(work):
    """LNL's own part of an event's price."""
    return work.value + work.rental_fee


def _asked(ask):
    """``(the price list asked for, the percent on top, what was wrong with the percent)``. The list is the one new events
    use until another is picked, and None with none on file."""
    lists = {str(row.pk): row for row in Pricelist.objects.all()}
    pricelist = lists.get(ask.picks.get('list')) or default_pricelist()
    typed = (ask.picks.get('percent') or '').strip()
    try:
        on_top = Decimal(typed or 0)
    except InvalidOperation:
        on_top = None
    if on_top is None or not on_top.is_finite() or not -100 < on_top <= 1000:
        return pricelist, ZERO, '"%s" isn\'t a percent from -99 to 1000, so nothing is added.' % typed
    return pricelist, on_top, ''


def menus(ask):
    """What the report is priced on: a price list, and a percent to add to it."""
    pricelist, on_top, _ = _asked(ask)
    options = tuple((str(pk), name) for pk, name in Pricelist.objects.order_by('-pk').values_list('pk', 'name'))
    return [Select('list', 'Price list', options, str(pricelist.pk) if pricelist is not None else ''),
            Number('percent', 'Percent on top', '%g' % on_top if on_top else '')]


def _band(change):
    if not change:
        return NO_CHANGE
    return ('Up ' if change > 0 else 'Down ') + next(words for least, words in BANDS if abs(change) >= least)


def _columns(first, now, then):
    return [Column('name', first), Column('events', 'Events', Column.NUMBER), Column('now', now, Column.MONEY),
            Column('then', then, Column.MONEY), Column('change', 'Change', Column.MONEY, signed=True),
            Column('percent', 'Change in percent', Column.PERCENT),
            Column('clients', 'Change for clients', Column.MONEY, signed=True, title="The change on events a client pays for")]


def _row(name, events, now, then, clients, **about):
    return Row({'name': name, 'events': events, 'now': now, 'then': then, 'change': then - now,
                'percent': percent(then - now, now) if now else None, 'clients': clients}, **about)


def _by(priced, key):
    """The events added up by ``key``, the most first."""
    groups = defaultdict(list)
    for pair in priced:
        groups[key(pair.now)].append(pair)
    rows = [_total(name, pairs) for name, pairs in groups.items()]
    return sorted(rows, key=lambda row: (-row.cells['now'], row.cells['name']))


def _total(name, pairs):
    return _row(name, len(pairs), sum((_part(pair.now) for pair in pairs), ZERO),
                sum((_part(pair.then) for pair in pairs), ZERO),
                sum((pair.change for pair in pairs if pair.payer == CLIENT), ZERO))


def _by_service(priced):
    """The same totals by service category, with the rental fee as a row of its own."""
    events, sums = Counter(), defaultdict(lambda: [ZERO, ZERO, ZERO])
    for pair in priced:
        parts = defaultdict(lambda: [ZERO, ZERO])
        for side, work in enumerate(pair):
            for line in work.lines:
                parts[line.category_name][side] += line.net
            if work.rental_fee:
                parts[RENTAL_FEE][side] += work.rental_fee
        for name, (now, then) in parts.items():
            events[name] += 1
            for index, amount in enumerate((now, then, then - now if pair.payer == CLIENT else ZERO)):
                sums[name][index] += amount
    return [_row(name, events[name], *sums[name]) for name in sorted(sums, key=lambda name: (-sums[name][0], name))]


def _bands(priced):
    """How many events move how far, from the largest rise to the largest fall."""
    found = defaultdict(list)
    for pair in priced:
        found[_band(pair.change)].append(pair)
    order = ['Up ' + words for _, words in BANDS] + [NO_CHANGE] + ['Down ' + words for _, words in reversed(BANDS)]
    return [Row({'name': name, 'events': len(found[name]), 'change': sum((pair.change for pair in found[name]), ZERO)})
            for name in order if name in found]


def _largest(priced, ask):
    """The events that move the most, of those the reader may see. The rest are one line without a name."""
    find_visible(ask, [pair.now for pair in priced])
    moved = [pair for pair in priced if pair.change]
    seen = sorted((pair for pair in moved if ask.may_see(pair.now.event.pk)),
                  key=lambda pair: (-abs(pair.change), pair.now.day, pair.now.event.pk))
    rows = []
    for pair in seen[:LARGEST]:
        now, then, event = _part(pair.now), _part(pair.then), pair.now.event
        rows.append(Row({'name': event.event_name, 'day': pair.now.day, 'now': now, 'then': then, 'change': pair.change,
                         'client': pair.now.client.name if pair.now.client is not None else NO_CLIENT,
                         'percent': percent(pair.change, now) if now else None,
                         'funded': pair.payer},
                        url=reverse('events:detail', args=[event.pk]), event_id=event.pk))
    hidden = [pair for pair in moved if not ask.may_see(pair.now.event.pk)]
    if hidden:
        rows.append(Row({'name': "%s you can't see" % plural(len(hidden), 'event', 'events'),
                         'change': sum((pair.change for pair in hidden), ZERO)}, tone='muted'))
    return rows


def _odd_prices(priced, missing):
    """What was booked that the new list has no price for, or that costs something on only one of the two, with how many
    events have it."""
    found = defaultdict(set)
    for pair in priced:
        for before, after in zip(pair.now.lines, pair.then.lines):
            if before.key not in missing and bool(before.amount) != bool(after.amount):
                found[before.key, '$0 on this list' if before.amount else '$0 where it is now'].add(pair.now.event.pk)
    booked = Counter({(key, 'Not on this list, so it keeps the price it had'): count for key, count in missing.items()})
    booked.update({which: len(events) for which, events in found.items()})
    names = {(sort, row.pk): str(getattr(row, field)) for sort, model, field in (
        ('service', Service, 'longname'), ('extra', Extra, 'name'), (activity.DISCOUNT, Discount, 'name'),
        (activity.FEE, Fee, 'name')) for row in (model.objects.only('pk', field) if booked else ())}
    return [Row({'name': names[key], 'sort': SORTS[key[0]], 'why': why, 'events': count})
            for (key, why), count in sorted(booked.items(), key=lambda each: (-each[1], names[each[0][0]]))]


def report(period, ask):
    """What the period's events come to now, and what they would on the price list and percent asked for."""
    pricelist, on_top, problem = _asked(ask)
    held = activity.load_work(period.first, period.last, ask.today, billed=False, related=('kind', 'location__building'))
    work = [item for item in held if getattr(item.event, 'pricelist_id', None)] if pricelist is not None else []
    other = activity.OtherList(pricelist, on_top) if pricelist is not None else None
    priced = [Priced(item, other.priced(item)) for item in work]
    more = '%s %g%%' % ('plus' if on_top > 0 else 'less', abs(on_top)) if on_top else ''
    covers = period.label
    if pricelist is not None:
        covers += ' on the %s price list%s' % (pricelist.name, ', ' + more if more else '')
    name = ' '.join(filter(None, (pricelist.name if pricelist is not None else 'no price list', more)))
    every = _total('All events', priced)
    now, then = every.cells['now'], every.cells['then']

    def section(title, first, rows):
        return Section(title, rows, every, columns=_columns(first, 'Now', 'On ' + name), empty='No events')
    event_columns = [Column('name', 'Event'), Column('day', 'Date', Column.DATE), Column('client', 'Client'),
                     Column('funded', 'Paid by'), *_columns('', 'Now', 'On ' + name)[2:6]]
    odd = _odd_prices(priced, other.missing) if other is not None else []
    sections = [
        section('By client type', 'Client type', _by(priced, client_group)),
        section('By funding', 'Funding', _by(priced, lambda item: 'SGA-funded' if item.is_sga_funded else 'Not SGA-funded')),
        section('By service', 'Service', _by_service(priced)),
        section('By kind', 'Kind', _by(priced, lambda item: item.event.kind.name)),
        section('By building', 'Building', _by(priced, _building)),
        Section('How far each event moves', _bands(priced), columns=[
            Column('name', 'Change'), Column('events', 'Events', Column.NUMBER),
            Column('change', 'Comes to', Column.MONEY, signed=True)], empty='No events'),
        Section('Largest changes', _largest(priced, ask), columns=event_columns, empty='No event changes'),
    ]
    if odd:
        sections.append(Section('Prices to look at', odd, columns=[
            Column('name', 'What was booked'), Column('sort', 'Sort'), Column('why', 'Why'),
            Column('events', 'Events', Column.NUMBER)]))
    left = [item for item in held if not getattr(item.event, 'pricelist_id', None)]
    warnings = [problem] if problem else []
    if pricelist is None:
        warnings.append('There is no price list yet.')
    if left:
        warnings.append("%s worth %s %s on no price list, so %s left out." % (
            plural(len(left), 'event', 'events'), dollars(sum((item.value for item in left), ZERO)),
            *(('is', 'it is') if len(left) == 1 else ('are', 'they are'))))
    stats = [Stat('Events', len(priced), kind=Column.NUMBER), Stat('Now', now), Stat('On ' + name, then),
             Stat('Change', then - now, '%s%%' % percent(then - now, now) if now else ''),
             Stat('Change for clients', every.cells['clients'], 'the change on events a client pays for')]
    return Report('what-if', 'What if', covers, period.dates,
                  '%s-on-%s' % (period.file_part, slugify(name)), sections[0].columns, sections, stats, NOTES, warnings)


def _building(item):
    place = item.event.location
    return place.building.name if place is not None and place.building is not None else NO_PLACE
