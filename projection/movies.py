"""The public movies page, ``/movies/`` (``docs/plans/films.md``, Phase 2): the advertised films and their Public
showings, the ones still to come first, then the past ones by term, newest first. No login needed. It never shows an
event's name or client: only the film's own words and each showing's day, time, place and MyWPI link."""
from dataclasses import dataclass
from datetime import timedelta

from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone

from events import terms
from events.visibility import public
from projection.models import Showing

PER_PAGE = 20
#: A showing's check-in link shows only from this many days before it: it is no use to anyone further ahead.
CHECK_IN_DAYS = 7
#: The heading of the films still to come.
COMING_UP = "Coming up"


@dataclass
class OnShow:
    """One film on the page: its showings to list, and the heading it goes under."""
    film: object
    showings: list
    heading: str


def films_on_show(now=None):
    """The films the page lists, in order. An upcoming film lists only its showings still to come; a past one lists
    all of them and goes under the term of its last. A film with no Public showing that isn't called off is left out."""
    now = now or timezone.now()
    rows = public(Showing.objects.filter(film__advertised=True), 'event__') \
        .select_related('film', 'event__location__building').order_by('event__datetime_start', 'pk')
    by_film = {}
    for showing in rows:
        by_film.setdefault(showing.film, []).append(showing)
    upcoming, past = [], []
    for film, showings in by_film.items():
        coming = [s for s in showings if s.event.datetime_end >= now]
        if coming:
            upcoming.append(OnShow(film, coming, COMING_UP))
        else:
            last = showings[-1].event.datetime_start
            period = terms.term_for(last)
            past.append(OnShow(film, showings, "%s %d" % (period.label, period.year) if period else str(last.year)))
    upcoming.sort(key=lambda entry: entry.showings[0].event.datetime_start)
    past.sort(key=lambda entry: entry.showings[-1].event.datetime_start, reverse=True)
    # shortcut: builds every film in Python before paging; fine for hundreds of films, move to SQL if it reaches thousands.
    return upcoming + past


def movies(request):
    """The public movies page. On the first page the next film is the feature, large with its blurb; the rest of
    those coming up are a grid of posters with their showings, and each past term a wall of smaller posters."""
    page = Paginator(films_on_show(), PER_PAGE).get_page(request.GET.get('page'))
    entries = list(page)
    soon = timezone.now() + timedelta(days=CHECK_IN_DAYS)
    for entry in entries:
        for showing in entry.showings:
            showing.check_in = showing.mywpi_url if entry.heading == COMING_UP and showing.event.datetime_start <= soon else ''
    feature = entries.pop(0) if page.number == 1 and entries and entries[0].heading == COMING_UP else None
    sections = []
    for entry in entries:
        if not sections or sections[-1]['heading'] != entry.heading:
            sections.append({'heading': entry.heading, 'coming': entry.heading == COMING_UP, 'entries': []})
        sections[-1]['entries'].append(entry)
    return render(request, 'films/movies.html', {'page': page, 'feature': feature, 'sections': sections,
                                                 'coming_up': COMING_UP})
