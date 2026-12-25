"""The public films page, ``/films/`` (``docs/plans/films.md``, Phase 2): the advertised films and their Public
showings, the ones still to come first, then the past ones by term, newest first. No login needed. It never shows an
event's name or client: only the film's own words and each showing's day, time, place and MyWPI link."""
from dataclasses import dataclass
from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import F, Max, Min, Q
from django.shortcuts import render
from django.utils import timezone

from events import terms
from events.visibility import public, public_q
from projection.models import FilmShowing, Night

PER_PAGE = 20
#: A showing's check-in link shows only from this many days before it: it is no use to anyone further ahead.
CHECK_IN_DAYS = 7
#: The heading of the films still to come.
COMING_UP = "Coming up"


@dataclass
class OnShow:
    """One film on the page: its showings to list, and the heading it goes under."""
    film_showing: object
    nights: list
    heading: str


def film_showings_on_show(now=None):
    """The films the page lists, in order, for the pager: those with a showing still to come, the soonest first, then
    the past ones by their last showing, newest first. A film with no Public showing that isn't called off is left
    out. The database puts them in order, so a page loads only its own films' showings (``on_show``). Each comes with
    its format, which the page prints."""
    now = now or timezone.now()
    shown = public_q('nights__event__')
    return FilmShowing.objects.filter(advertised=True).select_related('format').annotate(
        first=Min('nights__event__datetime_start', filter=shown),
        last=Max('nights__event__datetime_start', filter=shown),
        next=Min('nights__event__datetime_start', filter=shown & Q(nights__event__datetime_end__gte=now)),
    ).filter(last__isnull=False).order_by(F('next').asc(nulls_last=True), '-last', 'first', 'pk')


def on_show(film_showings, now=None):
    """These films as the page shows them. An upcoming film lists only its showings still to come; a past one lists
    all of them and goes under the term of its last."""
    now = now or timezone.now()
    film_showings = list(film_showings)
    nights = {}
    for night in public(Night.objects.filter(film_showing__in=film_showings), 'event__') \
            .select_related('event__location__building').order_by('event__datetime_start', 'pk'):
        nights.setdefault(night.film_showing_id, []).append(night)
    entries = []
    for film_showing in film_showings:
        mine = nights.get(film_showing.pk, [])
        coming = [night for night in mine if night.event.datetime_end >= now]
        if coming:
            entries.append(OnShow(film_showing, coming, COMING_UP))
        elif mine:
            last = mine[-1].event.datetime_start
            period = terms.term_for(last)
            entries.append(OnShow(film_showing, mine, "%s %d" % (period.label, period.year) if period
                                  else str(timezone.localtime(last).year)))
    return entries


def films(request):
    """The public films page. On the first page the next film is the feature, large with its blurb; the rest of
    those coming up are a grid of posters with their showings, and each past term a wall of smaller posters."""
    now = timezone.now()
    page = Paginator(film_showings_on_show(now), PER_PAGE).get_page(request.GET.get('page'))
    entries = on_show(page, now)
    soon = timezone.now() + timedelta(days=CHECK_IN_DAYS)
    for entry in entries:
        for night in entry.nights:
            night.check_in = night.mywpi_url if entry.heading == COMING_UP and night.event.datetime_start <= soon else ''
    feature = entries.pop(0) if page.number == 1 and entries and entries[0].heading == COMING_UP else None
    sections = []
    for entry in entries:
        if not sections or sections[-1]['heading'] != entry.heading:
            sections.append({'heading': entry.heading, 'coming': entry.heading == COMING_UP, 'entries': []})
        sections[-1]['entries'].append(entry)
    return render(request, 'film_showings/films.html', {'page': page, 'feature': feature, 'sections': sections,
                                                 'coming_up': COMING_UP})
