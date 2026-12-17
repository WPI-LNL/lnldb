"""The members' pages for films (``docs/plans/films.md``): the list, a film's page, New and Edit, attaching showings,
a showing's MyWPI link, and filling in the titles the bulk movie form left as placeholders. The public ``/movies`` page
is separate."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, Min
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from events.models import BaseEvent
from events.visibility import visible_to
from projection import films
from projection.forms import EventFilmForm, FilmForm, ShowingForm
from projection.models import Film, Showing


@login_required
@permission_required('projection.view_film', raise_exception=True)
def film_list(request, errors=None):
    """Every film, the ones still to show first: by the newest showing, newest first, films with none at the top. Above
    them, for those who may bulk add movies, the weeks the bulk movie form left waiting for a title (``fill_in``)."""
    found = Film.objects.annotate(first=Min('showings__event__datetime_start'),
                                  last=Max('showings__event__datetime_start'), count=Count('showings')) \
        .order_by(F('last').desc(nulls_first=True), 'title')
    rows = []
    if request.user.has_perm('projection.add_bulk_events'):
        rows = [{'key': events[0].pk, 'events': events, 'error': (errors or {}).get(events[0].pk),
                 'unlisted': films.series_placeholder(events[0].event_name) is not None,
                 'value': request.POST.get('title-%d' % events[0].pk, '')} for events in films.placeholders(request.user)]
    return render(request, 'films/list.html', {
        'films': Paginator(found, 50).get_page(request.GET.get('page')), 'now': timezone.now(),
        'rows': rows, 'firsts': [row['events'][0] for row in rows]})


@login_required
@permission_required('projection.view_film', raise_exception=True)
def film_detail(request, pk):
    """A film: what the public page says about it, and its showings that the viewer may see."""
    film = get_object_or_404(Film, pk=pk)
    showings = list(films.showings_of(film))
    seen = set(visible_to(request.user, BaseEvent.objects.filter(pk__in=[s.event_id for s in showings]))
               .values_list('pk', flat=True))
    return render(request, 'films/detail.html', {
        'film': film, 'showings': [s for s in showings if s.event_id in seen],
        'hidden': len(showings) - len(seen), 'events': [s.event for s in showings if s.event_id in seen]})


def _starting_from(request):
    """The event a new film is started from (``?from=<id>``), if the person may see it."""
    pk = request.GET.get('from')
    if not (pk and pk.isdigit()):
        return None
    return visible_to(request.user, BaseEvent.objects.filter(pk=pk)).first()


@login_required
@permission_required('projection.add_film', raise_exception=True)
def film_new(request):
    """A new film. Started from an event (``?from=``), it is filled in from the event's name, and saving goes on to
    attach that event and its film's other showings."""
    event = _starting_from(request)
    if request.method == 'POST':
        form = FilmForm(request.POST, request.FILES)
        if form.is_valid():
            film = form.save()
            messages.success(request, "Film showing added.")
            url = reverse('projection:film-attach', args=[film.pk])
            return HttpResponseRedirect(url + ('?suggest=%d' % event.pk if event else ''))
    else:
        read = films.read_name(event.event_name) if event else {}
        form = FilmForm(initial=dict(read, format=films.format_for(read.get('format'))) if event else None)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "New film showing" + (" from %s" % event.event_name if event else ''),
        'back_url': reverse('events:detail', args=[event.pk]) if event else reverse('projection:films')})


@login_required
@permission_required('projection.change_film', raise_exception=True)
def film_edit(request, pk):
    film = get_object_or_404(Film, pk=pk)
    old = film.format
    before = Film(title=film.title, presents=film.presents, format=film.format)
    form = FilmForm(request.POST or None, request.FILES or None, instance=film)
    if request.method == 'POST' and form.is_valid():
        form.save()
        if film.format != old:  # the showings that can still change swap to the new format
            films.book_format(film, [showing.event for showing in films.showings_of(film)], old=old)
        renamed = films.rename_showings(film, before) if form.cleaned_data.get('rename') else 0
        messages.success(request, "Film showing saved." + (" %d night%s renamed." % (renamed, '' if renamed == 1 else 's')
                                                   if renamed else ''))
        return HttpResponseRedirect(film.get_absolute_url())
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Edit %s" % film,
                                                'back_url': film.get_absolute_url()})


@login_required
@permission_required('projection.change_film', raise_exception=True)
def film_attach(request, pk):
    """Find events of any kind and make the ticked ones showings of the film. ``?suggest=<id>`` lists that event's
    film's other showings (the same name but for the number), ticked."""
    film = get_object_or_404(Film, pk=pk)
    if request.method == 'POST':
        ids = [pk for pk in request.POST.getlist('event') if pk.isdigit()]
        n = films.attach(film, visible_to(request.user, BaseEvent.objects.filter(pk__in=ids)))
        messages.success(request, "%d night%s attached." % (n, '' if n == 1 else 's'))
        return HttpResponseRedirect(film.get_absolute_url())
    suggested = []
    pk = request.GET.get('suggest')
    if pk and pk.isdigit():
        event = visible_to(request.user, BaseEvent.objects.filter(pk=pk)).first()
        if event is not None:
            suggested = films.siblings(request.user, event)
    name = request.GET.get('name', '')
    start, end = parse_date(request.GET.get('from') or ''), parse_date(request.GET.get('to') or '')
    found = list(films.candidates(request.user, film, name, start, end))
    ticked = {e.pk for e in suggested}
    found = suggested + [e for e in found if e.pk not in ticked]
    return render(request, 'films/attach.html', {
        'film': film, 'found': found, 'ticked': ticked, 'searched': bool(name.strip() or start or end or suggested),
        'name': name})


@login_required
@permission_required('projection.change_film', raise_exception=True)
def event_film(request, pk):
    """Attach one event, of any kind, to a film, from the event's page: a movie on the quad is attached where it is
    booked. An event that already shows a film moves to the one chosen."""
    event = get_object_or_404(visible_to(request.user, BaseEvent.objects.all()), pk=pk)
    current = Showing.objects.filter(event=event).select_related('film').first()
    form = EventFilmForm(request.POST or None, initial={'film': current.film_id if current else None})
    if request.method == 'POST' and form.is_valid():
        film = form.cleaned_data['film']
        films.attach(film, [event])
        messages.success(request, "%s is a night of %s." % (BaseEvent.objects.get(pk=event.pk).event_name, film))
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    # shortcut: a plain list of every film; swap for a search box if the list grows past a few hundred.
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Attach %s to a film showing" % event.event_name,
                                                'back_url': reverse('events:detail', args=[event.pk])})


@login_required
@permission_required('projection.change_film', raise_exception=True)
def showing_edit(request, pk):
    """A showing's MyWPI link."""
    showing = get_object_or_404(Showing.objects.select_related('film', 'event'), pk=pk)
    form = ShowingForm(request.POST or None, instance=showing)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "MyWPI link saved.")
        return HttpResponseRedirect(showing.film.get_absolute_url())
    return render(request, 'form_crispy.html', {'form': form, 'msg': "%s: MyWPI link" % showing.event,
                                                'back_url': showing.film.get_absolute_url()})


@login_required
@require_POST
@permission_required('projection.change_film', raise_exception=True)
def showing_remove(request, pk):
    """Take an event off a film. The event itself is untouched."""
    showing = get_object_or_404(Showing.objects.select_related('film'), pk=pk)
    film = showing.film
    showing.delete()
    messages.success(request, "Night removed. The event is unchanged.")
    return HttpResponseRedirect(film.get_absolute_url())


@login_required
@require_POST
@permission_required('projection.delete_film', raise_exception=True)
def film_delete(request, pk):
    """Delete a film and its showings' links to it. The events are untouched."""
    film = get_object_or_404(Film, pk=pk)
    film.delete()
    messages.success(request, "Film showing deleted. Its events are unchanged.")
    return HttpResponseRedirect(reverse('projection:films'))


@login_required
@permission_required('projection.add_bulk_events', raise_exception=True)
def fill_in(request):
    """Saves the Waiting for a title section of the film list: typing a week's title makes its film and attaches its
    showings, or renames a name-only week's events (``films.fill_in``). Rows left empty stay as they are. A bad title
    shows the list again with its error."""
    weeks = films.placeholders(request.user)
    errors = {}
    if request.method == 'POST':
        filled = 0
        for events in weeks:
            title = request.POST.get('title-%d' % events[0].pk, '').strip()
            if not title or films.is_tbd(title):
                continue
            try:
                with transaction.atomic():
                    films.fill_in(events, title)
            except ValidationError as error:
                errors[events[0].pk] = error.messages[0]
                continue
            filled += 1
        if filled:
            messages.success(request, "%d week%s filled in." % (filled, '' if filled == 1 else 's'))
        if errors:
            return film_list(request, errors)
    return HttpResponseRedirect(reverse('projection:films'))

