"""Films and their showings (``docs/plans/films.md``): reading what an old event's name says about its film, the
events that look like the same film's other showings, the events that can be attached to a film, and the film and
event names the bulk movie form uses."""
import datetime
import re

from django.core.exceptions import ValidationError
from django.db.models import Q

from data.dates import midnight
from events.models import BaseEvent
from events.visibility import visible_to

# "LNL Presents: Die Hard (35mm) #1": a prefix that presents, the title, a format or year in brackets, a showing number.
_NUMBER = re.compile(r'\s*#\s*(\d+)\s*$')
_BRACKETS = re.compile(r'\s*\(([^()]*)\)\s*$')
_PRESENTS = re.compile(r'^(?P<who>[^:]*present[^:]*):\s*(?P<rest>.+)$', re.I)
# "Jaws on DCP", "Interstellar on 35mm Film", "Dr. Strangelove in 35mm": only a known kind of format, so a title such as
# "Live on Broadway" keeps its words.
_ON_FORMAT = re.compile(r'\s+(?:on|in)\s+(?P<format>\d{2}\s?mm|DCP|Blu-?ray|digital)(?:\s+film)?\s*$', re.I)

# The bulk form's placeholder for a film not chosen yet, and the events it names: "TBD", "Movie TBD #2".
_TBD = re.compile(r'^\s*(movie\s+)?TBD(\s*#\s*\d+)?\s*$', re.I)
#: What the bulk form names a showing whose film isn't chosen yet.
TBD_NAME = 'Movie TBD'

#: How far either side of an event its film's other showings are looked for.
SIBLING_DAYS = 14
#: The longest an event's name can be.
EVENT_NAME_MAX = BaseEvent._meta.get_field('event_name').max_length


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


def is_tbd(name):
    """Whether a name is the bulk form's placeholder for a film not chosen yet (``TBD``), or an event named from it."""
    return bool(_TBD.match(name or ''))


def film_for(name):
    """The film a name typed in the bulk movie form means, read as ``read_name`` reads an event's name: the one film
    with that title (and year, if typed), or a new, unsaved one made from the name. Of several with the title, no year
    typed means the one without a year. Raises ``ValidationError`` when they all have one, so it has to be typed, and
    when a part is too long to save."""
    from projection.models import Film
    read = read_name(name)
    if not read['title']:
        raise ValidationError("Type the film's title.")
    found = Film.objects.filter(title__iexact=read['title'])
    if 'year' in read:
        found = found.filter(year=read['year'])
    elif found.filter(year=None).count() == 1:
        found = found.filter(year=None)
    found = list(found[:2])
    if len(found) > 1:
        raise ValidationError("More than one film is called %s. Add its year, as in %s (%s)." % (
            read['title'], read['title'], found[0].year or 'year'))
    if found:
        return found[0]
    film = Film(**read)
    try:
        film.clean_fields()
    except ValidationError as error:  # too long to save, such as a sentence in the brackets
        raise ValidationError(['%s: %s' % (Film._meta.get_field(field).verbose_name.capitalize(), message)
                               for field, said in error.message_dict.items() for message in said])
    return film


def showing_name(film, n):
    """The event name of a film's ``n``-th showing: ``LNL Presents: Die Hard (35mm) #1``. The words before the
    format are shortened if the whole would be too long for an event name."""
    tail = '%s #%d' % (' (%s)' % film.format if film.format else '', n)
    head = '%s: ' % film.presents if film.presents else ''
    return (head + film.title)[:EVENT_NAME_MAX - len(tail)] + tail


def rights_name(film):
    """What the rights to show a film are called on the client's bill."""
    return ('Showing rights: %s' % film)[:64]


def next_number(film):
    """The number a film's next showing takes: one past the highest in its showings' names, or past how many there are
    when that is more, since an old event's name may have none. Taking a showing off never makes a number twice."""
    names = film.showings.values_list('event__event_name', flat=True)
    used = [int(found.group(1)) for found in map(_NUMBER.search, names) if found]
    return max(used + [len(names)]) + 1


def base_name(name):
    """An event's name without its showing number: ``LNL Presents: Die Hard (35mm)``."""
    return _NUMBER.sub('', name or '').strip()


def siblings(user, event):
    """The events near ``event`` with its name but for the showing number, that ``user`` may see and that show no
    film yet, soonest first. ``event`` itself is among them. Every week without a film has the same name (*Movie TBD*),
    so for one of those it is only its own week's, which are in its group."""
    near = (event.datetime_start - datetime.timedelta(days=SIBLING_DAYS),
            event.datetime_start + datetime.timedelta(days=SIBLING_DAYS))
    base = base_name(event.event_name)
    found = visible_to(user, BaseEvent.objects.filter(datetime_start__range=near, event_name__startswith=base,
                                                       showing__isnull=True))
    if is_tbd(event.event_name):
        found = found.filter(Q(pk=event.pk) | Q(group__isnull=False, group=event.group_id))
    return [e for e in found.order_by('datetime_start') if base_name(e.event_name) == base]


#: The most events *Attach showings* lists at once.
MOST_FOUND = 100


def candidates(user, film, name='', start=None, end=None):
    """Events ``user`` may see that could be showings of ``film``: any kind (a movie on the quad is an Event), not
    already one of its showings, filtered by words in the name and a range of days. Events showing another film are
    included, so the page can say which. At most ``MOST_FOUND``, newest first: history is filled in backwards."""
    events = BaseEvent.objects.exclude(showing__film=film)
    for word in name.split():
        events = events.filter(event_name__icontains=word)
    if start:
        events = events.filter(datetime_start__gte=midnight(start))
    if end:
        events = events.filter(datetime_start__lt=midnight(end + datetime.timedelta(days=1)))
    if not (name.strip() or start or end):
        return BaseEvent.objects.none()
    return visible_to(user, events).select_related('location', 'kind', 'showing__film') \
        .order_by('-datetime_start')[:MOST_FOUND]


def attach(film, events):
    """Make each event a showing of ``film``, moving it from another film if it showed one. Keeps a showing's MyWPI
    link when it was already this film's. An event still named for a film not chosen yet (``Movie TBD #1``) is renamed
    from the film, with its group and the showing rights on its bill while they say so too; no other name is changed.
    Returns how many were attached."""
    from projection.models import Showing
    n = 0
    for event in events:
        showing = Showing.objects.filter(event=event).first()
        if showing is None:
            if is_tbd(event.event_name):
                event.event_name = showing_name(film, next_number(film))
                event.save(update_fields=['event_name'])
                if event.group is not None and event.group.name == TBD_NAME:
                    event.group.name = film.title
                    event.group.save()
                event.rentals.filter(name=rights_name(TBD_NAME)).update(name=rights_name(film))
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
