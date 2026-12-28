"""Film showings and their nights (``docs/plans/films.md``): reading what an old event's name says about its film, the
events that look like the same run's other nights, the events that can be attached, the formats and the services they
book, the names the bulk film form gives, and the placeholders it leaves for the titles to be filled in later."""
import datetime
import re

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from data.dates import day_end, midnight
from events.edits import tell_of_charges
from events.models import BaseEvent, EventGroup, Rental, Service
from events.states import SETTLED
from events.visibility import visible_to
from events.workflow import is_billed

# "LNL Presents: Die Hard in 35mm #1" or, typed or older, "LNL Presents: Die Hard (35mm) #1": a prefix that presents, the
# title, a format ("in 35mm", or in brackets) or a year in brackets, a showing number.
_NUMBER = re.compile(r'\s*#\s*(\d+)\s*$')
_BRACKETS = re.compile(r'\s*\(([^()]*)\)\s*$')
_PRESENTS = re.compile(r'^(?P<who>[^:]*present[^:]*):\s*(?P<rest>.+)$', re.I)
# "Jaws on DCP", "Interstellar on 35mm Film", "Dr. Strangelove in 35mm": only a known kind of format, so a title such as
# "Live on Broadway" keeps its words.
_ON_FORMAT = re.compile(r'\s+(?:on|in)\s+(?P<format>\d{2}\s?mm|DCP|Blu-?ray|digital)(?:\s+film)?\s*$', re.I)

# The bulk form's placeholder for a film not chosen yet, and the events it names: "TBD", "Film TBD #2", and the
# "Movie TBD #2" it named them before films were called films.
_TBD = re.compile(r'^\s*((film|movie)\s+)?TBD(\s*#\s*\d+)?\s*$', re.I)
# A name-only batch's showing still waiting for its title: "CS Social Movie: TBD".
_SERIES_TBD = re.compile(r'^(?P<series>.+):\s*TBD\s*$', re.I)
#: What the bulk form names a showing whose film isn't chosen yet.
TBD_NAME = 'Film TBD'
# Every name the placeholder has had: weeks made before films were called films say Movie TBD.
TBD_NAMES = (TBD_NAME, 'Movie TBD')

#: How far either side of an event its film's other showings are looked for.
SIBLING_DAYS = 14
#: How far back the film list's Waiting for a title section still offers a placeholder, for one forgotten on the day.
PLACEHOLDER_DAYS = 14
#: The longest an event's name can be.
EVENT_NAME_MAX = BaseEvent._meta.get_field('event_name').max_length
#: The longest the name of an event's group, and of a rental on its bill, can be.
GROUP_NAME_MAX = EventGroup._meta.get_field('name').max_length
RENTAL_NAME_MAX = Rental._meta.get_field('name').max_length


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


_GAUGE = re.compile(r'(\d+)\s?mm', re.I)


def formats():
    """What a film can be shown in: the Projection services still offered (16mm, 35mm, 70mm, Digital Projection)."""
    return Service.objects.filter(category__is_projection=True, enabled_event2019=True)


def is_gauge(service):
    """Whether a format is a film gauge (a service named like 35mm), which goes in the showings' names; digital doesn't."""
    return bool(service) and bool(_GAUGE.fullmatch(service.longname.strip()))


def format_for(text):
    """The format a typed one means: a gauge (35mm, 35 mm) the service of that gauge, anything else (DCP, Blu-ray,
    digital) the one that isn't a gauge. None for nothing typed or nothing that fits."""
    if not text:
        return None
    gauge = _GAUGE.search(text)
    for service in formats().order_by('pk'):
        if gauge and is_gauge(service) and _GAUGE.search(service.longname).group(1) == gauge.group(1):
            return service
        if not gauge and not is_gauge(service):
            return service
    return None


def _settled(event):
    """Whether an event keeps the services and name it has: it is closed, or a bill for it is out."""
    return event.closed or event.costs_billed or is_billed(event)


def book_format(film_showing, events, old=None, editor=None):
    """Book the film's format on each event that can still change (not closed or billed), unless it already has it, so
    the crew and the bill show it. ``old``, a format the film or event had before, is taken off first. Other
    projection services booked by hand, such as 16mm for one night, are left alone. With ``editor``, the person doing
    it, the Treasurer hears of each event already reviewed for billing whose services changed."""
    for event in events:
        if _settled(event):
            continue
        changed = False
        if old is not None and old != film_showing.format:
            changed = bool(event.serviceinstance_set.filter(service=old).delete()[0])
        if film_showing.format is not None and not event.serviceinstance_set.filter(service=film_showing.format).exists():
            event.serviceinstance_set.create(service=film_showing.format)
            changed = True
        if changed and editor is not None and event.reviewed:
            # The event as its own kind, which the email needs: a night's event comes as the plain base row
            tell_of_charges(event.get_real_instance(), editor, 'Services')


def is_tbd(name):
    """Whether a name is the bulk form's placeholder for a film not chosen yet (``TBD``), or an event named from it."""
    return bool(_TBD.match(name or ''))


def waits_for_title(name):
    """Whether an event is named as a placeholder, on the films page or not: ``Film TBD #1`` or ``CS Social Movie: TBD``."""
    return is_tbd(name) or series_placeholder(name) is not None


def new_run(name):
    """A new, unsaved film for one run of the title typed in ``name``, read as ``read_name`` reads an event's name. A
    title shown before starts with its last run's year, blurb, rating and runtime; the poster, format and presents line
    are the run's own (F22). Raises ``ValidationError`` when the name has no title, or a part too long to save."""
    from projection.models import FilmShowing
    read = read_name(name)
    if not read['title']:
        raise ValidationError("Type the film's title.")
    film_showing = FilmShowing(**dict(read, format=format_for(read.get('format'))))
    try:
        film_showing.clean_fields(exclude=['format'])
    except ValidationError as error:  # too long to save, such as a sentence in the brackets
        raise ValidationError(['%s: %s' % (FilmShowing._meta.get_field(field).verbose_name.capitalize(), message)
                               for field, said in error.message_dict.items() for message in said]) from error
    last = FilmShowing.objects.filter(title__iexact=read['title'])
    if 'year' in read:
        last = last.filter(year=read['year'])
    last = last.order_by('-pk').first()
    if last is not None:
        film_showing.year = film_showing.year or last.year
        film_showing.blurb, film_showing.rating, film_showing.runtime = last.blurb, last.rating, last.runtime
    return film_showing


def run_for(title, series=None):
    """A new, unsaved film showing for ``title`` (``new_run``). For a batch not on the films page, ``series`` (*CS
    Social Movie*) is its presents line and it is not advertised."""
    from projection.models import FilmShowing
    film_showing = new_run(title)
    if series:
        film_showing.presents = series[:FilmShowing._meta.get_field('presents').max_length]
        film_showing.advertised = False
    return film_showing


def series_placeholder(name):
    """The series of a name-only showing still waiting for its title (``CS Social Movie: TBD`` gives *CS Social
    Movie*), or None."""
    match = _SERIES_TBD.match(name or '')
    return match.group('series').strip() if match else None


def series_name(series, title=None):
    """A name-only showing's event name: ``CS Social Movie: Jaws``, or ``CS Social Movie: TBD`` before the title is
    known."""
    return ('%s: %s' % (series, title or 'TBD'))[:EVENT_NAME_MAX]


def placeholders(user, now=None):
    """The weeks still waiting for a title, soonest first, for the film list's Waiting for a title section: each a list of the events ``user``
    may see that a bulk batch named as placeholders (``Film TBD #1`` or ``CS Social Movie: TBD``) and that show no film,
    grouped by their group (a week). From ``PLACEHOLDER_DAYS`` ago on, so one forgotten on the day is still there, and
    none that is called off, closed or billed."""
    since = (now or timezone.now()) - datetime.timedelta(days=PLACEHOLDER_DAYS)
    events = visible_to(user, BaseEvent.objects.filter(
        datetime_start__gte=since, event_name__icontains='TBD', night__isnull=True, costs_billed=False,
        billings__isnull=True, multibillings__isnull=True)
        .exclude(state__in=SETTLED)).select_related('location').order_by('datetime_start', 'pk')
    weeks = {}
    for event in events:
        if waits_for_title(event.event_name):
            weeks.setdefault(event.group_id or 'e%d' % event.pk, []).append(event)
    return list(weeks.values())


def fill_in(events, title, editor=None):
    """Give a week's placeholders their title: a new film showing for the run (``run_for``), its nights attached and
    named from it. A week not on the films page (``CS Social Movie: TBD``) gets one that is not advertised, presented
    by its name. Returns the film showing, or None when no event was a placeholder."""
    waiting = [event for event in events if waits_for_title(event.event_name)]
    if not waiting:
        return None
    film_showing = run_for(title, series_placeholder(waiting[0].event_name))
    film_showing.save()
    attach(film_showing, waiting, editor)
    return film_showing


def night_name(film_showing, n=None):
    """The event name of a film's ``n``-th showing: ``LNL Presents: Die Hard in 35mm #1``, with the format only for a
    film gauge (``LNL Presents: Die Hard #1`` in digital), and no number for a run of one night (``n`` None). The
    words before the format are shortened if the whole would be too long for an event name."""
    tail = (' in %s' % film_showing.format.longname if is_gauge(film_showing.format) else '') + \
        (' #%d' % n if n else '')
    head = '%s: ' % film_showing.presents if film_showing.presents else ''
    return (head + film_showing.title)[:EVENT_NAME_MAX - len(tail)] + tail


def rights_name(film_showing):
    """What the rights to show a film are called on the client's bill."""
    return ('Showing rights: %s' % film_showing)[:RENTAL_NAME_MAX]


def next_number(film_showing):
    """The number a film's next night takes: one past the highest in its nights' names, or past how many there are
    when that is more, since an old event's name may have none. Taking a night off never makes a number twice."""
    names = film_showing.nights.values_list('event__event_name', flat=True)
    used = [int(found.group(1)) for found in map(_NUMBER.search, names) if found]
    return max(used + [len(names)]) + 1


def rename_nights(film_showing, before):
    """Name each of the film's showings from it, numbered soonest first (``LNL Presents: Jaws in 35mm #2``; one alone
    has no number), and its week's group with the title (after the series, if it had one) when the group was named for
    the film's old title (``before``) or the event's. The showing rights on its bill take the title too, while they are
    named for the old one. Called when the film is saved with *Rename its nights to match* ticked. An event closed or
    billed keeps its name and its bill. Returns how many were renamed."""
    n = 0
    nights = list(nights_of(film_showing).select_related('event__group'))
    for number, night in enumerate(nights, start=1):
        event = night.event
        if _settled(event):
            continue
        event.rentals.filter(name=rights_name(before)).update(name=rights_name(film_showing))
        name = night_name(film_showing, number if len(nights) > 1 else None)
        if event.event_name == name:
            continue
        old_title = read_name(event.event_name)['title']
        event.event_name = name
        event.save(update_fields=['event_name'])
        n += 1
        if event.group_id is None:
            continue
        # A batch not on the films page has its series before the title in its group's name too
        series = before.presents and event.group.name.startswith(before.presents + ': ')
        was = (series_name(before.presents, before.title)[:GROUP_NAME_MAX], before.title[:GROUP_NAME_MAX],
               old_title[:GROUP_NAME_MAX])
        new = (series_name(film_showing.presents, film_showing.title) if series else film_showing.title)[:GROUP_NAME_MAX]
        if event.group.name in was and event.group.name != new:
            event.group.name = new
            event.group.save(update_fields=['name'])
    return n


def base_name(name):
    """An event's name without its showing number: ``LNL Presents: Die Hard in 35mm``."""
    return _NUMBER.sub('', name or '').strip()


def siblings(user, event):
    """The events near ``event`` with its name but for the showing number, that ``user`` may see and that show no
    film yet, soonest first. ``event`` itself is among them. Every week without a film has the same name (*Film TBD*,
    or *CS Social Movie: TBD* in its series), so for one of those it is only its own week's, which are in its group."""
    near = (event.datetime_start - datetime.timedelta(days=SIBLING_DAYS),
            event.datetime_start + datetime.timedelta(days=SIBLING_DAYS))
    base = base_name(event.event_name)
    found = visible_to(user, BaseEvent.objects.filter(datetime_start__range=near, event_name__startswith=base,
                                                       night__isnull=True))
    if waits_for_title(event.event_name):
        found = found.filter(Q(pk=event.pk) | Q(group__isnull=False, group=event.group_id))
    return [e for e in found.order_by('datetime_start') if base_name(e.event_name) == base]


#: The most events *Attach nights* lists at once.
MOST_FOUND = 100


def candidates(user, film_showing, name='', start=None, end=None):
    """Events ``user`` may see that could be showings of the film: any kind (a film on the quad is an Event), not
    already one of its showings, filtered by words in the name and a range of days. Events showing another film are
    included, so the page can say which. At most ``MOST_FOUND``, newest first: history is filled in backwards."""
    events = BaseEvent.objects.exclude(night__film_showing=film_showing)
    for word in name.split():
        events = events.filter(event_name__icontains=word)
    if start:
        events = events.filter(datetime_start__gte=midnight(start))
    if end:
        events = events.filter(datetime_start__lt=day_end(end))
    if not (name.strip() or start or end):
        return BaseEvent.objects.none()
    return visible_to(user, events).select_related('location', 'kind', 'night__film_showing') \
        .order_by('-datetime_start')[:MOST_FOUND]


#: What attaching an event to a film changes, said on both pages that attach one.
ATTACH_WORDS = (
    "Any event can be a night, of any kind. Attaching it books the film's format as a service. One that was a night "
    "of another film moves here, and loses that film's format and its MyWPI link. One still named Film TBD (or CS "
    "Social Movie: TBD) takes the film's name, and so do its group and the showing rights on its bill. Nothing else "
    "changes: not its kind, time, place, crew or a name typed by hand. An event closed or billed keeps its services.")


def before_attach(film_showing, events):
    """Each event's name and whether it has the film's format, before ``attach``, for ``attached_words``."""
    return {event.pk: (event.event_name, film_showing.format_id is not None
                       and event.serviceinstance_set.filter(service=film_showing.format).exists()) for event in events}


def attached_words(film_showing, before):
    """What ``attach`` changed on the events in ``before`` (``before_attach``), for the message after: the names it
    gave and the format it booked, or an empty string."""
    after = list(BaseEvent.objects.filter(pk__in=before).order_by('datetime_start', 'pk'))
    renamed = [event.event_name for event in after if event.event_name != before[event.pk][0]]
    booked = film_showing.format_id is not None and any(
        not before[event.pk][1] and event.serviceinstance_set.filter(service=film_showing.format).exists()
        for event in after)
    words = []
    if renamed:
        words.append("Renamed %s." % (', '.join(renamed) if len(renamed) <= 3 else
                                      "%d events from the film" % len(renamed)))
    if booked:
        words.append("%s booked." % film_showing.format)
    return ' '.join(words)


def attach(film_showing, events, editor=None):
    """Make each event a showing of the film, moving it from another film if it showed one. Keeps a showing's MyWPI
    link when it was already this film's. An event still named for a film not chosen yet (``Film TBD #1``, ``CS Social
    Movie: TBD``) is renamed from the film, with its group and the showing rights on its bill while they say so too,
    unless it is closed or billed; no other name is changed. A run of one night has no number, and its night takes #1 once another joins it.
    ``editor`` is the person doing it, for ``book_format``. Returns how many were attached."""
    from projection.models import Night
    n = 0
    for event in events:
        night = Night.objects.filter(event=event).first()
        if night is not None and night.film_showing_id == film_showing.pk:
            continue  # already a night of this film
        n += 1
        if night is not None:  # a night of another film, which it leaves
            old = night.film_showing.format
            night.film_showing, night.mywpi_url = film_showing, ''
            night.save()
            book_format(film_showing, [event], old=old, editor=editor)
            continue
        series = series_placeholder(event.event_name)
        if (is_tbd(event.event_name) or series is not None) and not _settled(event):
            event.event_name = night_name(film_showing, next_number(film_showing))
            event.save(update_fields=['event_name'])
            group = event.group
            if group is not None and (group.name in TBD_NAMES or series_placeholder(group.name) is not None):
                group.name = (series_name(series, film_showing.title) if series
                              else film_showing.title)[:GROUP_NAME_MAX]
                group.save(update_fields=['name'])
            event.rentals.filter(name__in=[rights_name(name) for name in TBD_NAMES]).update(
                name=rights_name(film_showing))
        Night.objects.create(event=event, film_showing=film_showing)
        book_format(film_showing, [event], editor=editor)
    if n:
        settle_number(film_showing)
    return n


def settle_number(film_showing):
    """A run of one night is named without a number, and a night named that way takes #1 once others join it."""
    nights = list(nights_of(film_showing))
    alone, first = night_name(film_showing), night_name(film_showing, 1)
    for night in nights:
        event = night.event
        name = first if len(nights) > 1 else alone
        # Only one night takes #1: once one has it, the rest keep their names
        if event.event_name in (alone, first) and event.event_name != name \
                and not _settled(event) \
                and not (len(nights) > 1 and any(other.event.event_name == first for other in nights)):
            event.event_name = name
            event.save(update_fields=['event_name'])


def nights_of(film_showing):
    """A film's showings with their events, soonest first."""
    return film_showing.nights.select_related('event__location__building', 'event__kind').order_by('event__datetime_start')

