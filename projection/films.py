"""Films and their showings (``docs/plans/films.md``): reading what an old event's name says about its film, the
events that look like the same film's other showings, and the events that can be attached to a film."""
import datetime
import re

from events.models import BaseEvent
from events.visibility import visible_to

# "LNL Presents: Die Hard (35mm) #1": a prefix that presents, the title, a format or year in brackets, a showing number.
_NUMBER = re.compile(r'\s*#\s*\d+\s*$')
_BRACKETS = re.compile(r'\s*\(([^()]*)\)\s*$')
_PRESENTS = re.compile(r'^(?P<who>[^:]*present[^:]*):\s*(?P<rest>.+)$', re.I)
# "Jaws on DCP", "Interstellar on 35mm Film", "Dr. Strangelove in 35mm": only a known kind of format, so a title such as
# "Live on Broadway" keeps its words.
_ON_FORMAT = re.compile(r'\s+(?:on|in)\s+(?P<format>\d{2}\s?mm|DCP|Blu-?ray|digital)(?:\s+film)?\s*$', re.I)

#: How far either side of an event its film's other showings are looked for.
SIBLING_DAYS = 14


def read_name(name):
    """What an event's name says about its film, for a new film's form: ``title``, and ``presents``, ``format`` and
    ``year`` when the name has them. ``LNL Presents: Die Hard (35mm) #1`` gives *LNL Presents*, *Die Hard* and
    *35mm*, as do ``Die Hard on 35mm Film`` and ``Die Hard in 35mm``; a four-figure bracket such as ``(1988)`` is the
    year. A colon only splits off the presents line when the part before it presents something, so
    ``Star Wars: A New Hope`` keeps its colon."""
    found = {}
    rest = _NUMBER.sub('', name or '').strip()
    match = _PRESENTS.match(rest)
    if match:
        found['presents'], rest = match.group('who').strip(), match.group('rest').strip()
    while True:
        on = _ON_FORMAT.search(rest)
        if on and on.start() > 0:
            found.setdefault('format', on.group('format'))
            rest = rest[:on.start()].strip()
            continue
        bracket = _BRACKETS.search(rest)
        if not bracket or bracket.start() == 0:
            break
        inside = bracket.group(1).strip()
        if re.fullmatch(r'(19|20)\d\d', inside):
            found.setdefault('year', int(inside))
        else:
            found.setdefault('format', inside)
        rest = rest[:bracket.start()].strip()
    found['title'] = rest
    return found


def base_name(name):
    """An event's name without its showing number: ``LNL Presents: Die Hard (35mm)``."""
    return _NUMBER.sub('', name or '').strip()


def siblings(user, event):
    """The events near ``event`` with its name but for the showing number, that ``user`` may see and that show no
    film yet, soonest first. ``event`` itself is among them."""
    near = (event.datetime_start - datetime.timedelta(days=SIBLING_DAYS),
            event.datetime_start + datetime.timedelta(days=SIBLING_DAYS))
    base = base_name(event.event_name)
    found = visible_to(user, BaseEvent.objects.filter(datetime_start__range=near, event_name__startswith=base,
                                                       showing__isnull=True))
    return [e for e in found.order_by('datetime_start') if base_name(e.event_name) == base]


def candidates(user, film, name='', start=None, end=None, limit=100):
    """Events ``user`` may see that could be showings of ``film``: any kind (a movie on the quad is an Event), not
    already one of its showings, filtered by words in the name and a range of days. Events showing another film are
    included, so the page can say which. At most ``limit``, newest first: history is filled in backwards."""
    events = BaseEvent.objects.exclude(showing__film=film)
    for word in name.split():
        events = events.filter(event_name__icontains=word)
    if start:
        events = events.filter(datetime_start__date__gte=start)
    if end:
        events = events.filter(datetime_start__date__lte=end)
    if not (name.strip() or start or end):
        return BaseEvent.objects.none()
    return visible_to(user, events).select_related('location', 'kind', 'showing__film') \
        .order_by('-datetime_start')[:limit]


def attach(film, events):
    """Make each event a showing of ``film``, moving it from another film if it showed one. Keeps a showing's MyWPI
    link when it was already this film's. Returns how many were attached."""
    from projection.models import Showing
    n = 0
    for event in events:
        showing = Showing.objects.filter(event=event).first()
        if showing is None:
            Showing.objects.create(event=event, film=film)
        elif showing.film_id != film.pk:
            showing.film, showing.mywpi_url = film, ''
            showing.save()
        else:
            continue
        n += 1
    return n


def showings_of(film):
    """A film's showings with their events, soonest first."""
    return film.showings.select_related('event__location__building', 'event__kind').order_by('event__datetime_start')

