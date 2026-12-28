"""The members' pages for film showings (``docs/plans/films.md``): the list, a film showing's page, Add and Edit,
attaching nights, a night's MyWPI link, and filling in the titles the bulk film form left as placeholders. The public
``/films`` page is separate."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, Min, Q, prefetch_related_objects
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from events.models import BaseEvent
from events.states import State
from events.visibility import visible_to
from helpers.util import row_id, row_ids
from projection import film_showings
from projection.forms import EventFilmShowingForm, FilmShowingForm, NightForm
from projection.models import FilmShowing, Night

#: How many film showings the list has on a page.
PER_PAGE = 50


@login_required
@permission_required('projection.view_filmshowing', raise_exception=True)
def film_showing_list(request, errors=None):
    """Every film, the ones still to show first: by the newest showing, newest first, films with none at the top, all
    of them or only those advertised or not (``?advertised=yes`` or ``no``). Above them, for those who may bulk add
    films, the weeks the bulk film form left waiting for a title (``fill_in``). The dates are of the nights the viewer
    may see; the count is of all of them, as on the film showing's page."""
    seen = Q(nights__in=visible_to(request.user, Night.objects.all(), 'event__'))
    found = FilmShowing.objects.annotate(first=Min('nights__event__datetime_start', filter=seen),
                                         last=Max('nights__event__datetime_start', filter=seen), count=Count('nights')) \
        .order_by(F('last').desc(nulls_first=True), 'title', 'pk')
    counts = FilmShowing.objects.aggregate(all=Count('pk'), yes=Count('pk', filter=Q(advertised=True)))
    counts['no'] = counts['all'] - counts['yes']
    advertised = request.GET.get('advertised') if request.GET.get('advertised') in ('yes', 'no') else ''
    if advertised:
        found = found.filter(advertised=advertised == 'yes')
    rows = []
    if request.user.has_perm('projection.add_bulk_events'):
        for events in film_showings.placeholders(request.user):
            first = events[0]
            rows.append({'key': first.pk, 'events': events, 'error': (errors or {}).get(first.pk),
                         'unlisted': film_showings.series_placeholder(first.event_name) is not None,
                         'value': request.POST.get('title-%d' % first.pk, '')})
    return render(request, 'film_showings/list.html', {
        'film_showings': Paginator(found, PER_PAGE).get_page(request.GET.get('page')), 'now': timezone.now(),
        'rows': rows, 'firsts': [row['events'][0] for row in rows], 'advertised': advertised, 'counts': counts})


@login_required
@permission_required('projection.view_filmshowing', raise_exception=True)
def film_showing_detail(request, pk):
    """A film: what the public page says about it, and its showings that the viewer may see."""
    film_showing = get_object_or_404(FilmShowing, pk=pk)
    nights = list(film_showings.nights_of(film_showing).select_related('event__no_bill_needed'))
    # A reviewed night's status says where its bill is (BaseEvent.status): their bills in two queries, not two a night
    prefetch_related_objects([night.event for night in nights if night.event.state == State.REVIEWED],
                             'billings', 'multibillings')
    seen = set(visible_to(request.user, BaseEvent.objects.filter(pk__in=[night.event_id for night in nights]))
               .values_list('pk', flat=True))
    shown = [night for night in nights if night.event_id in seen]
    return render(request, 'film_showings/detail.html', {
        'film_showing': film_showing, 'nights': shown, 'hidden': len(nights) - len(seen),
        'events': [night.event for night in shown]})


def _day(text):
    """The day a search was given, or None for nothing or a day that doesn't exist."""
    try:
        return parse_date(text or '')
    except ValueError:
        return None


def _event_in(request, name):
    """The event an address names by its id (``?from=<id>``, ``?suggest=<id>``), if the person may see it, or None."""
    return visible_to(request.user, BaseEvent.objects.filter(pk=row_id(request.GET.get(name)))).first()


@login_required
@permission_required('projection.add_filmshowing', raise_exception=True)
def film_showing_new(request):
    """A new film. Started from an event (``?from=``), it is filled in from the event's name, and saving goes on to
    attach that event and its film's other showings."""
    event = _event_in(request, 'from')
    if request.method == 'POST':
        form = FilmShowingForm(request.POST, request.FILES)
        if form.is_valid():
            film_showing = form.save()
            messages.success(request, "Film showing added.")
            url = reverse('projection:film-showing-attach', args=[film_showing.pk])
            return HttpResponseRedirect(url + ('?suggest=%d' % event.pk if event else ''))
    else:
        named = event is not None and not film_showings.waits_for_title(event.event_name)
        read = film_showings.read_name(event.event_name) if named else {}
        form = FilmShowingForm(initial=dict(read, format=film_showings.format_for(read.get('format'))) if named else None)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Add film showing",
        'back_url': reverse('events:detail', args=[event.pk]) if event else reverse('projection:film-showings'),
        'back_label': event.event_name if event else "Film showings"})


@login_required
@permission_required('projection.change_filmshowing', raise_exception=True)
def film_showing_edit(request, pk):
    """Change a film showing. A new format is booked on its nights that can still change, and its nights are renamed if that
    was ticked."""
    film_showing = get_object_or_404(FilmShowing, pk=pk)
    before = FilmShowing(title=film_showing.title, year=film_showing.year, presents=film_showing.presents,
                         format=film_showing.format)
    form = FilmShowingForm(request.POST or None, request.FILES or None, instance=film_showing).sent_by(request)
    changed_since = None
    if form.is_valid() and form.held_back():
        film_showing = FilmShowing.objects.get(pk=pk)  # as saved, without what was typed
        sent, form = form, FilmShowingForm(instance=film_showing)
        changed_since = form.put_back(sent)
        if request.FILES:
            messages.warning(request, "Choose the poster again before you save.")
    elif form.is_valid():
        form.save()
        if film_showing.format != before.format:  # the showings that can still change swap to the new format
            film_showings.book_format(film_showing, [night.event for night in film_showings.nights_of(film_showing)],
                                      old=before.format, editor=request.user)
        renamed = film_showings.rename_nights(film_showing, before) if form.cleaned_data.get('rename') else 0
        messages.success(request, "Film showing saved." + (" %d night%s renamed." % (renamed, '' if renamed == 1 else 's')
                                                   if renamed else ''))
        return HttpResponseRedirect(film_showing.get_absolute_url())
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Edit film showing",
                                                'back_url': film_showing.get_absolute_url(),
                                                'changed_since': changed_since}, status=409 if changed_since else 200)


@login_required
@permission_required('projection.change_filmshowing', raise_exception=True)
def film_showing_attach(request, pk):
    """Find events of any kind and make the ticked ones showings of the film. ``?suggest=<id>`` lists that event's
    film's other showings (the same name but for the number), ticked."""
    film_showing = get_object_or_404(FilmShowing, pk=pk)
    if request.method == 'POST':
        ids = row_ids(request.POST.getlist('event'))
        # Soonest first, the order any named from the film showing are numbered in
        events = list(visible_to(request.user, BaseEvent.objects.filter(pk__in=ids)).order_by('datetime_start'))
        before = film_showings.before_attach(film_showing, events)
        n = film_showings.attach(film_showing, events, request.user)
        messages.success(request, ("%d night%s attached. %s" % (n, '' if n == 1 else 's', film_showings.attached_words(
            film_showing, before))).strip())
        return HttpResponseRedirect(film_showing.get_absolute_url())
    event = _event_in(request, 'suggest')
    suggested = film_showings.siblings(request.user, event) if event is not None else []
    name = request.GET.get('name', '')
    start, end = _day(request.GET.get('from')), _day(request.GET.get('to'))
    found = list(film_showings.candidates(request.user, film_showing, name, start, end))
    cut_off = len(found) == film_showings.MOST_FOUND
    ticked = {e.pk for e in suggested}
    found = suggested + [e for e in found if e.pk not in ticked]
    return render(request, 'film_showings/attach.html', {
        'film_showing': film_showing, 'found': found, 'ticked': ticked, 'searched': bool(name.strip() or start or end or suggested),
        'name': name, 'cut_off': cut_off, 'attach_words': film_showings.ATTACH_WORDS})


@login_required
@permission_required('projection.change_filmshowing', raise_exception=True)
def event_film_showing(request, pk):
    """Attach one event, of any kind, to a film, from the event's page: a film on the quad is attached where it is
    booked. An event that already shows a film moves to the one chosen."""
    event = get_object_or_404(visible_to(request.user, BaseEvent.objects.all()), pk=pk)
    current = Night.objects.filter(event=event).values_list('film_showing_id', flat=True).first()
    form = EventFilmShowingForm(request.POST or None, initial={'film_showing': current}, user=request.user,
                                event=event, every=bool(request.GET.get('every')), current=current)
    if request.method == 'POST' and form.is_valid():
        film_showing = form.cleaned_data['film_showing']
        before = film_showings.before_attach(film_showing, [event])
        film_showings.attach(film_showing, [event], request.user)
        messages.success(request, ("%s is a night of %s. %s" % (
            BaseEvent.objects.get(pk=event.pk).event_name, film_showing,
            film_showings.attached_words(film_showing, before))).strip())
        return HttpResponseRedirect(reverse('events:detail', args=[event.pk]))
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Attach to a film showing",
                                                'intro': film_showings.ATTACH_WORDS,
                                                'back_url': reverse('events:detail', args=[event.pk]),
                                                'back_label': event.event_name})


@login_required
@permission_required('projection.change_filmshowing', raise_exception=True)
def night_edit(request, pk):
    """A showing's MyWPI link."""
    night = get_object_or_404(visible_to(request.user, Night.objects.select_related('film_showing', 'event'), 'event__'), pk=pk)
    form = NightForm(request.POST or None, instance=night)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "MyWPI link saved.")
        return HttpResponseRedirect(night.film_showing.get_absolute_url())
    return render(request, 'form_crispy.html', {'form': form, 'msg': "MyWPI link",
                                                'sub': '%s · %s' % (night.event.event_name, night.event.datetime_nice),
                                                'back_url': night.film_showing.get_absolute_url(),
                                                'back_label': night.film_showing})


@login_required
@require_POST
@permission_required('projection.change_filmshowing', raise_exception=True)
def night_remove(request, pk):
    """Take an event off a film. The event itself is untouched."""
    night = get_object_or_404(visible_to(request.user, Night.objects.select_related('film_showing'), 'event__'), pk=pk)
    film_showing = night.film_showing
    night.delete()
    messages.success(request, "Night removed. The event is unchanged.")
    return HttpResponseRedirect(film_showing.get_absolute_url())


@login_required
@require_POST
@permission_required('projection.delete_filmshowing', raise_exception=True)
def film_showing_delete(request, pk):
    """Delete a film and its showings' links to it. The events are untouched."""
    film_showing = get_object_or_404(FilmShowing, pk=pk)
    film_showing.delete()
    messages.success(request, "Film showing deleted. Its events are unchanged.")
    return HttpResponseRedirect(reverse('projection:film-showings'))


@login_required
@permission_required('projection.add_bulk_events', raise_exception=True)
def fill_in(request):
    """Saves the Waiting for a title section of the film list: typing a week's title makes its film showing and
    attaches its nights (``film_showings.fill_in``), not advertised for a week not on the films page. Rows left empty stay as they are. A bad title
    shows the list again with its error."""
    if request.method != 'POST':  # nothing to save
        return HttpResponseRedirect(reverse('projection:film-showings'))
    errors, filled = {}, 0
    for events in film_showings.placeholders(request.user):
        title = request.POST.get('title-%d' % events[0].pk, '').strip()
        if not title or film_showings.is_tbd(film_showings.read_name(title)['title']):
            continue
        try:
            with transaction.atomic():
                film_showings.fill_in(events, title, request.user)
        except ValidationError as error:
            errors[events[0].pk] = error.messages[0]
            continue
        filled += 1
    if filled:
        messages.success(request, "%d week%s filled in." % (filled, '' if filled == 1 else 's'))
    if errors:
        return film_showing_list(request, errors)
    return HttpResponseRedirect(reverse('projection:film-showings'))

