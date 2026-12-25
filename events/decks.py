"""The GBM slide decks (``docs/plans/gbm-slides.md``): exec picks events and groups for a general body meeting, orders
them and writes a line on any; everything else on a slide is read from the event each time it is drawn
(``events/slides.py``), so it can't be mistyped or go out of date on the site.

Making and changing decks takes ``events.make_slide_decks`` (the Officer group). Members (``events.view_events``) see a
deck once it is shared, without the slides of events they can't see.
"""
from django.db import transaction
from django.db.models import Q
from django.utils import formats, timezone

from events import calls, crew
from events.models import (BaseEvent, CallChoice, CallOption, Category, CrewCall, DeckSlide, EventGroup, Position,
                           ServiceInstance)
from events.states import NOT_OFF, OFF, State
from events.visibility import LISTED

MAKES = 'events.make_slide_decks'
GENERAL_MEETING = 'General'  # the meeting type of the GBM, as events/home.py reads it


def can_read(user, deck):
    """Whether someone can open a deck: exec always, members once it is shared."""
    return user.has_perm(MAKES) or (deck.shared and user.has_perm('events.view_events'))


def readable_decks(user):
    """The decks someone finds in the list, newest first: every one for exec, the shared ones for members."""
    from events.models import SlideDeck
    if user.has_perm(MAKES):
        return SlideDeck.objects.all()
    if not user.has_perm('events.view_events'):
        return SlideDeck.objects.none()
    return SlideDeck.objects.filter(shared=True)


def next_gbm_title():
    """A new deck's title: the next GBM's date, such as GBM Jan 28, or nothing when none is on the calendar."""
    from meetings.models import Meeting
    meeting = Meeting.objects.filter(meeting_type__name=GENERAL_MEETING, datetime__gte=timezone.now()) \
        .order_by('datetime').first()
    return 'GBM %s' % formats.date_format(timezone.localtime(meeting.datetime), 'M j') if meeting else ''


def item_of(slide):
    """A slide's event (the 2019 event, which knows its services) or group, or None once it was deleted."""
    if slide.event_id:
        return slide.event.get_real_instance()
    return slide.group


def events_in(item):
    """The events a slide is about: its event, or its group's that aren't called off, soonest first."""
    if isinstance(item, EventGroup):
        return list(item.events.filter(NOT_OFF).order_by('datetime_start'))
    return [item] if item is not None else []


def starts(item):
    """When an event or a group starts, for putting slides in date order."""
    if isinstance(item, EventGroup):
        first = item.events.filter(NOT_OFF).order_by('datetime_start').first()
        return first.datetime_start if first else None
    return item.datetime_start if item is not None else None


def members_see(item):
    """Whether members can see the event, or one of the group's: until they can, its slide is left off their view."""
    return any(each.visibility in LISTED for each in events_in(item))


def shown(user, deck):
    """The slides someone sees, in order: all of them for exec, and for members those whose event they can see."""
    slides = [slide for slide in deck.slides.select_related('event', 'group') if slide.event_id or slide.group_id]
    if user.has_perm(MAKES):
        return slides
    return [slide for slide in slides if members_see(item_of(slide))]


def to_come():
    """What can be added to a deck: events still to come that need crew (not films), single events of a group too, and
    the groups."""
    return calls._to_come().order_by('datetime_start'), calls.upcoming_groups()


@transaction.atomic
def add(deck, event=None, group=None):
    """Put an event or a group in a deck, in date order among the slides already there; exec's order of the others is
    kept. One already in the deck isn't added twice."""
    if deck.slides.filter(event=event, group=group).exists():
        return None
    new = DeckSlide(deck=deck, event=event, group=group)
    when = starts(event.get_real_instance() if event else group)
    slides = list(deck.slides.all())
    place = len(slides)
    for index, slide in enumerate(slides):
        other = starts(item_of(slide))
        if when and other and other > when:
            place = index
            break
    slides.insert(place, new)
    _number(slides)
    return new


def _number(slides):
    for order, slide in enumerate(slides, start=1):
        if slide.order != order * 10 or slide.pk is None:
            slide.order = order * 10
            slide.save()


@transaction.atomic
def move(slide, up):
    """Move a slide one place up or down in its deck."""
    slides = list(slide.deck.slides.all())
    index = [each.pk for each in slides].index(slide.pk)
    other = index - 1 if up else index + 1
    if 0 <= other < len(slides):
        slides[index], slides[other] = slides[other], slides[index]
        _number(slides)


def from_call(user, call):
    """A new deck holding a call's events and groups that members see, in the call's order."""
    from events.models import SlideDeck
    with transaction.atomic():
        deck = SlideDeck.objects.create(title=next_gbm_title() or call.title, made_by=user)
        options = calls.shown(call.options.select_related('event', 'group'))
        for order, option in enumerate(options, start=1):
            DeckSlide.objects.create(deck=deck, event=option.event, group=option.group, order=order * 10)
    return deck


def warnings(slide, deck_items=()):
    """What exec should know about a slide, as short sentences. ``deck_items`` are the deck's events and groups, to
    notice a group and one of its events both in."""
    item = item_of(slide)
    if item is None:
        return ["Its event was deleted. Remove the slide."]
    found = []
    events = events_in(item)
    if not events or all(each.state in OFF for each in events):
        found.append("Called off. Its slide says so; remove it if it shouldn't be shown.")
    elif not members_see(item):
        found.append("Members can't see it yet, so it is left off their view of the deck.")
    if events and all(each.datetime_end < timezone.now() for each in events):
        found.append("Already over.")
    if isinstance(item, EventGroup):
        if any(isinstance(other, BaseEvent) and other.group_id == item.pk for other in deck_items):
            found.append("One of its events has a slide of its own too.")
    elif item.group_id and any(isinstance(other, EventGroup) and other.pk == item.group_id for other in deck_items):
        found.append("Its group has a slide too.")
    return found


def short_names(people):
    """What a slide calls each crew chief, by person id: the nickname or first name, with as many letters of the last
    name as it takes to tell apart two people in the deck who would otherwise be called the same."""
    def base(person):
        return (person.nickname or person.first_name or person.username).strip()

    people = {person.pk: person for person in people}
    names = {}
    for pk, person in people.items():
        same = [other for other in people.values() if base(other).lower() == base(person).lower() and other.pk != pk]
        if not same:
            names[pk] = base(person)
            continue
        last = (person.last_name or '').strip()
        letters = 1
        while letters < len(last) and any((other.last_name or '').strip()[:letters].lower() == last[:letters].lower()
                                          for other in same):
            letters += 1
        names[pk] = '%s %s.' % (base(person), last[:letters]) if last else base(person)
    return names


def chiefs_in(slides):
    """Every crew chief on the slides' events and groups, to work out their short names together."""
    events, groups = [], []
    for slide in slides:
        if slide.event_id:
            events.append(slide.event_id)
        elif slide.group_id:
            groups.append(slide.group_id)
    rows = Position.objects.filter(Q(event__in=events) | Q(group__in=groups), tier=Position.CHIEF,
                                   person__isnull=False).select_related('person')
    return {row.person for row in rows}


def _chief_rows(item):
    """The crew chief rows of an event, or of a group's own crew."""
    if isinstance(item, EventGroup):
        return Position.objects.filter(group=item, tier=Position.CHIEF)
    return Position.objects.filter(event=item.pk, tier=Position.CHIEF)


def _card(item):
    """The event's or group's newest card in a call that was ever published, for its pitches."""
    found = CallOption.objects.exclude(call__status=CrewCall.DRAFT)
    found = found.filter(group=item) if isinstance(item, EventGroup) else found.filter(event=item.pk)
    return found.order_by('-call__made_on', '-pk').first()


def slide(row, names=None):
    """What a slide shows, for ``events.slides.draw``: ``title``, ``when``, ``where``, ``confirmed``, ``off`` (called
    off), ``departments`` (each with ``label``, ``chief``, ``wanted``, ``pitch`` and ``services``), ``parts``, ``line``,
    ``picture`` and ``wanted`` (whether any department still wants a chief). Overrides on the row win. ``names`` are the
    deck's ``short_names``."""
    item = item_of(row)
    events = events_in(item)
    names = names if names is not None else short_names(chiefs_in([row]))
    first, last = (min(e.datetime_start for e in events), max(e.datetime_end for e in events)) if events else (None, None)
    clients = sorted({str(client) for event in events for client in event.org.all()})
    place = item.location
    shown = {
        'row': row, 'item': item,
        'title': row.title or str(item),
        'when': row.when or (_span_days(first, last) if first else ''),
        'where': row.where or ' · '.join([str(place)] * bool(place) + clients),
        'confirmed': bool(events) and all(each.state == State.CONFIRMED for each in events),
        'off': not events or all(each.state in OFF for each in events),
        'parts': calls.parts_of(item) if row.list_parts else [],
        'line': row.line,
        'picture': None if row.hide_picture else (row.picture or calls.picture_of(item)),
    }
    shown['departments'] = _departments(row, item, events, names)
    shown['wanted'] = any(each['wanted'] for each in shown['departments'])
    return shown


def _span_days(first, last):
    """When an event or group is: the start's day and time, and the last day when it runs past the first."""
    starts, ends = timezone.localtime(first), timezone.localtime(last)
    text = formats.date_format(starts, 'D M j, g:i A')
    return text + ' to ' + formats.date_format(ends, 'D M j') if ends.date() != starts.date() else text


def _departments(row, item, events, names):
    """Each department the event books or has a crew chief in, in the departments' order: one line per chief row (a
    split department has one per role), each with its chief, or wanted; the pitch of a line still wanting one; and the
    department's services on its first line."""
    rows = _chief_rows(item).select_related('person').prefetch_related('areas__category').order_by('pk')
    by_department = {}
    for position in rows:
        department = position.department
        if department is not None:
            by_department.setdefault(department, []).append(position)
    booked = {}
    for line in ServiceInstance.objects.filter(event__in=[each.pk for each in events]).select_related(
            'service__category').order_by('service__longname'):
        names_of = booked.setdefault(line.service.category, [])
        if line.service.longname not in names_of:
            names_of.append(line.service.longname)
    hidden = set(row.hidden_departments.values_list('pk', flat=True))
    card = None if row.hide_pitches else _card(item)
    pitches = list(CallChoice.objects.filter(option=card)) if card else []
    found = []
    for department in sorted(set(by_department) | set(booked), key=lambda each: (each.order, each.name)):
        if department.pk in hidden:
            continue
        services = [] if row.hide_services else booked.get(department, [])
        written = (row.chief_lines or {}).get(str(department.pk))
        if written:
            found.append({'label': str(department), 'chief': written, 'wanted': False, 'pitch': '',
                          'services': services})
            continue
        for index, position in enumerate(by_department.get(department) or [None]):
            role = position.role if position else ''
            wanted = position is None or position.person is None
            pitch = ''
            if wanted:
                match = [choice for choice in pitches if choice.department_id == department.pk]
                exact = [choice for choice in match if choice.role and choice.role == role]
                pitch = ((exact or match)[0].pitch if (exact or match) else '')
            found.append({'label': '%s (%s)' % (department, role) if role else str(department),
                          'chief': None if wanted else names.get(position.person_id, str(position.person)),
                          'wanted': wanted, 'pitch': pitch, 'services': services if index == 0 else []})
    return found


def departments_of(row):
    """The departments a slide can show, for hiding them or writing their chief line by hand."""
    item = item_of(row)
    events = events_in(item)
    found = set(Category.objects.filter(crew_areas__position__in=_chief_rows(item)))
    for event in events:
        found |= set(crew.booked(event))
    return sorted(found, key=lambda each: (each.order, each.name))
