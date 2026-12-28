"""The GBM slide decks (``docs/plans/gbm-slides.md``): exec picks events and groups for a general body meeting, orders
them and writes a line on any; everything else on a slide is read from the event each time it is drawn
(``events/slides.py``), so it can't be mistyped or go out of date on the site.

Making and changing decks takes ``events.make_slide_decks`` (the Officer group). Members (``events.view_events``) see a
deck once it is shared, without the slides of events they can't see.
"""
import copy
import hashlib
import json

from django.db import transaction
from django.db.models import Count, Q
from django.utils import formats, timezone

from events import calls, crew
from events.models import BaseEvent, CallOption, Category, CrewCall, DeckSlide, EventGroup, Position
from events.states import AGREED, OFF
from events.visibility import LISTED

MAKES = 'events.make_slide_decks'
GENERAL_MEETING = 'General'  # the meeting type of the GBM, as events/home.py reads it


def can_read(user, deck):
    """Whether someone can open a deck: exec always, members once it is shared."""
    return user.has_perm(MAKES) or (deck.shared and user.has_perm('events.view_events'))


def readable_decks(user):
    """The decks someone finds in the list, newest first: every one for exec, each with how many ``pictures`` (slides) it
    has, and the shared ones for members."""
    from events.models import SlideDeck
    if user.has_perm(MAKES):
        return SlideDeck.objects.annotate(pictures=Count('slides'))
    if not user.has_perm('events.view_events'):
        return SlideDeck.objects.none()
    return SlideDeck.objects.filter(shared=True)


def next_gbm_title():
    """A new deck's title: the next GBM's date, such as GBM Jan 28, or nothing when none is on the calendar."""
    from meetings.models import Meeting
    meeting = Meeting.objects.filter(meeting_type__name=GENERAL_MEETING, datetime__gte=timezone.now()) \
        .order_by('datetime').first()
    return 'GBM %s' % formats.date_format(timezone.localtime(meeting.datetime), 'M j') if meeting else ''


def load(slides):
    """A deck's slides as a list, with everything ``slide`` and ``warnings`` read of their events read at once."""
    slides = list(slides.select_related('event', 'group__location').prefetch_related(
        'hidden_departments', 'group__positions__areas__category', 'group__positions__person'))
    calls.load_events(slides, *crew.CHIEFS_AND_SERVICES)
    cards = {}
    for card in _published_cards().filter(Q(event__in=[row.event_id for row in slides if row.event_id]) |
                                          Q(group__in=[row.group_id for row in slides if row.group_id])
                                          ).prefetch_related('choices'):
        cards.setdefault((card.event_id, card.group_id), card)  # the newest comes first
    for row in slides:
        row.loaded_card = cards.get((row.event_id, row.group_id))
    return slides


def item_of(slide):
    """A slide's event (the 2019 event, which knows its services) or group, or None once it was deleted."""
    if hasattr(slide, 'loaded_event'):
        return slide.loaded_event
    if slide.event_id:
        return slide.event.get_real_instance()
    return slide.group


def events_in(item):
    """The events a slide is about: its event, or its group's that aren't called off, soonest first."""
    if isinstance(item, EventGroup):
        return calls.group_events(item)
    return [item] if item is not None else []


def starts(item):
    """When an event or a group starts, for putting slides in date order."""
    events = events_in(item)
    return events[0].datetime_start if events else None


def members_see(item):
    """Whether members can see the event, or one of the group's: until they can, its slide is left off their view."""
    return any(each.visibility in LISTED for each in events_in(item))


def shown(user, deck):
    """The slides someone sees, in order: all of them for exec, and for members those whose event they can see."""
    slides = load(deck.slides.filter(Q(event__isnull=False) | Q(group__isnull=False)))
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
    slides = list(deck.slides.select_related('group'))
    calls.load_events(slides)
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
        options = calls.shown(calls.load(call.options.all()))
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


def _chief_rows(item):
    """The crew chief rows of an event, or of a group's own crew."""
    if isinstance(item, EventGroup):
        return Position.objects.filter(group=item, tier=Position.CHIEF)
    return Position.objects.filter(event=item.pk, tier=Position.CHIEF)


def _published_cards():
    """The cards in calls that were ever published, newest first."""
    return CallOption.objects.exclude(call__status=CrewCall.DRAFT).order_by('-call__made_on', '-pk')


def _card(row):
    """The newest published card of a slide's event or group, for its pitches."""
    if hasattr(row, 'loaded_card'):
        return row.loaded_card
    return _published_cards().filter(event=row.event_id, group=row.group_id).first()


def slide(row):
    """What a slide shows, for ``events.slides.draw``: ``title``, ``when``, ``where``, ``confirmed``, ``off`` (called
    off), ``departments`` (each with ``label``, ``chief``, ``wanted``, ``pitch`` and ``services``), ``parts``, ``line``,
    ``picture`` and ``wanted`` (whether any department still wants a chief). Overrides on the row win."""
    item = item_of(row)
    events = events_in(item)
    first, last = (min(e.datetime_start for e in events), max(e.datetime_end for e in events)) if events else (None, None)
    clients = sorted({str(client) for event in events for client in event.org.all()})
    place = item.location
    shown = {
        'row': row, 'item': item,
        'title': row.title or str(item),
        'when': row.when or (_span_days(first, last) if first else ''),
        'where': row.where or ' · '.join([str(place)] * bool(place) + clients),
        'confirmed': bool(events) and all(each.state in AGREED for each in events),
        'off': not events or all(each.state in OFF for each in events),
        'parts': calls.parts_of(item) if row.list_parts else [],
        'line': row.line,
        'picture': None if row.hide_picture else (row.picture or calls.picture_of(item)),
    }
    shown['departments'] = _departments(row, item, events)
    shown['wanted'] = any(each['wanted'] for each in shown['departments'])
    return shown


def _span_days(first, last):
    """When an event or group is: the start's day and time, and the last day when it runs past the first."""
    starts, ends = timezone.localtime(first), timezone.localtime(last)
    text = formats.date_format(starts, 'D, M j, g:i A')
    return text + ' to ' + formats.date_format(ends, 'D, M j') if ends.date() != starts.date() else text


def _departments(row, item, events):
    """Each department the event books or has a crew chief in, in the departments' order: one line per chief row (a
    split department has one per role), each with its chief, or wanted; the pitch of a line still wanting one; and the
    department's services on its first line."""
    by_department = {}
    for position in item.positions.all():  # crew chiefs first, in the order they were added
        if position.tier != Position.CHIEF:
            continue
        department = position.department
        if department is not None:
            by_department.setdefault(department, []).append(position)
    booked = {}
    lines = [line for event in events for line in event.serviceinstance_set.all()]
    for line in sorted(lines, key=lambda line: line.service.longname.lower()):
        names_of = booked.setdefault(line.service.category, [])
        if line.service.longname not in names_of:
            names_of.append(line.service.longname)
    hidden = {department.pk for department in row.hidden_departments.all()}
    card = None if row.hide_pitches else _card(row)
    pitches = list(card.choices.all()) if card else []
    found = []
    for department in sorted(set(by_department) | set(booked), key=lambda each: (each.order, each.name)):
        if department.pk in hidden:
            continue
        services = [] if row.hide_services else booked.get(department, [])
        written = (row.chief_lines or {}).get(str(department.pk))
        if written:
            found.append({'department': department, 'label': str(department), 'chief': written, 'wanted': False,
                          'role': '', 'pitch': '', 'services': services})
            continue
        for index, position in enumerate(by_department.get(department) or [None]):
            role = position.role if position else ''
            wanted = position is None or position.person is None
            pitch = ''
            if wanted:
                match = [choice for choice in pitches if choice.department_id == department.pk]
                exact = [choice for choice in match if choice.role and choice.role == role]
                pitch = ((exact or match)[0].pitch if (exact or match) else '')
            found.append({'department': department,
                          'label': '%s (%s)' % (department, role) if role else str(department),
                          'chief': None if wanted else (position.person.get_full_name() or position.person.username),
                          'role': role, 'wanted': wanted, 'pitch': pitch, 'services': services if index == 0 else []})
    return found


def departments_of(row):
    """The departments a slide can show, for hiding them or writing their chief line by hand."""
    item = item_of(row)
    events = events_in(item)
    found = set(Category.objects.filter(crew_areas__position__in=_chief_rows(item)))
    for event in events:
        found |= set(crew.booked(event))
    return sorted(found, key=lambda each: (each.order, each.name))


#: The overrides whose replaced value is watched, with what the deck page calls them.
WATCHED = {'title': 'name', 'when': 'when', 'where': 'where'}


def plain(row):
    """What a slide would say without its overrides: its name, when and where, and each department's chief line
    (``chief_<department id>``), for noticing later that the event has changed under an override."""
    bare = copy.copy(row)
    bare.title = bare.when = bare.where = ''
    bare.chief_lines = {}
    shown = slide(bare)
    found = {field: shown[field] for field in WATCHED}
    for line in shown['departments']:
        key = 'chief_%d' % line['department'].pk
        found[key] = '; '.join(filter(None, [found.get(key), '%s: %s' % (line['label'], line['chief'] or 'wanted')]))
    return found


def overrides_of(row):
    """The overrides a slide has now, by the keys ``plain`` uses."""
    found = {field: getattr(row, field) for field in WATCHED if getattr(row, field)}
    found.update({'chief_%s' % pk: text for pk, text in (row.chief_lines or {}).items() if text})
    return found


def note_overrides(row, before=None):
    """Remember what the event said under each override that is new or rewritten; drop those cleared. ``before`` is
    the overrides the slide had until now. Saves nothing."""
    before = before or {}
    now = overrides_of(row)
    basis = {key: value for key, value in (row.override_basis or {}).items() if key in now}
    changed = [key for key in now if now[key] != before.get(key) or key not in basis]
    if changed:
        under = plain(row)
        basis.update({key: under.get(key, '') for key in changed})
    row.override_basis = basis


def hidden_changes(row):
    """The overrides hiding a change in the event since they were written, as sentences for exec."""
    if not row.override_basis:
        return []
    under = plain(row)
    found = []
    for key, was in row.override_basis.items():
        now = under.get(key, '')
        if now != was:
            if key in WATCHED:
                label = 'Your %s' % WATCHED[key]
            else:
                department = Category.objects.filter(pk=key.split('_', 1)[1]).first()
                label = 'Your %s chief line' % (department or 'department')
            found.append('%s hides a change: it now says "%s".' % (label, now or 'nothing'))
    return found


def fingerprint(shown):
    """A short mark of everything a drawn slide says, to notice it changing after a download."""
    what = {key: shown[key] for key in ('title', 'when', 'where', 'confirmed', 'off', 'parts', 'line', 'wanted')}
    what['picture'] = getattr(shown['picture'], 'name', '') or ''
    what['departments'] = [[line['label'], line['chief'], line['pitch'], line['services']]
                           for line in shown['departments']]
    return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()


def downloaded(deck, pairs):
    """Remember what each slide said in a download, as (row, what ``slide`` gave), and when the deck was downloaded."""
    for row, shown in pairs:
        DeckSlide.objects.filter(pk=row.pk).update(downloaded=fingerprint(shown))
    type(deck).objects.filter(pk=deck.pk).update(downloaded_on=timezone.now())

