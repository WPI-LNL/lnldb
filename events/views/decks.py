"""The pages for the GBM slide decks (``docs/plans/gbm-slides.md``). Exec's (``events.make_slide_decks``): making a deck,
adding events and groups, ordering them, each slide's line and overrides, sharing and the download. Members': the
shared decks. The rules are in ``events/decks.py``, the drawing in ``events/slides.py``.

The picture of an event or a group, which call cards and slides show, is set and sent here too.
"""
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.cache import get_conditional_response
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from data.views import serve_file
from events import calls, decks, groups, slides as drawing
from events.forms import DeckSlideForm, SlideDeckForm
from events.models import CrewCall, DeckSlide, Event2019, EventGroup, SlideDeck
from events.visibility import LISTED, can_view
from helpers.util import row_ids

MAKES = decks.MAKES
#: How many events the page to add them lists, the soonest first. The rest are found by name.
MOST_LISTED = 80


@login_required
@permission_required('events.view_events', raise_exception=True)
def deck_list(request):
    """Every deck for exec, the shared ones for members, newest first."""
    return render(request, 'slide_decks.html', {'decks': decks.readable_decks(request.user),
                                                'makes': request.user.has_perm(MAKES)})


@login_required
@permission_required(MAKES, raise_exception=True)
def deck_edit(request, id=None):
    """Make a deck, its title starting as the next GBM's date, or change its title."""
    deck = get_object_or_404(SlideDeck, pk=id) if id else None
    form = SlideDeckForm(request.POST or None, instance=deck,
                         initial=None if deck else {'title': decks.next_gbm_title()})
    if request.method == 'POST' and form.is_valid():
        made = form.save(commit=False)
        if deck is None:
            made.made_by = request.user
        made.save()
        return HttpResponseRedirect(reverse('events:deck-add', args=[made.pk]) if deck is None
                                    else made.get_absolute_url())
    return render(request, 'event_group_form.html', {
        'form': form, 'title': 'Rename deck' if deck else 'Add deck', 'item': deck,
        'back_url': deck.get_absolute_url() if deck else reverse('events:decks')})


@login_required
def deck(request, id):
    """A deck's slides, one under another and full screen. Exec also sees each slide's warnings and the buttons to
    order and change it."""
    item = get_object_or_404(SlideDeck, pk=id)
    if not decks.can_read(request.user, item):
        raise Http404
    makes = request.user.has_perm(MAKES)
    shown = decks.shown(request.user, item)
    rows, changed = [], 0
    if makes:
        items = [decks.item_of(slide) for slide in shown]
        for slide in shown:
            drawn = decks.slide(slide)
            stale = decks.hidden_changes(slide)
            notes = decks.warnings(slide, items) + stale
            if not drawing.fits(drawn, decks.fingerprint(drawn)):
                notes.append("Doesn't fit, even with smaller type: the bottom is cut off. Leave something off.")
            mark = decks.download_mark(item, slide, drawn)
            changed += bool(mark)
            rows.append((slide, notes, mark, bool(stale)))
        gone = item.slides.filter(event__isnull=True, group__isnull=True)
        rows += [(slide, decks.warnings(slide), None, False) for slide in gone]
    return render(request, 'slide_deck.html', {'deck': item, 'slides': shown, 'rows': rows, 'makes': makes,
                                               'changed': changed})


@login_required
@permission_required(MAKES, raise_exception=True)
def deck_add(request, id):
    """Put events and groups in a deck: anything still to come, single events of a group too."""
    item = get_object_or_404(SlideDeck, pk=id)
    events, group_choices = calls.theirs(request.user, *decks.to_come())
    asked = request.GET.get('q', '').strip()
    if asked:
        events, group_choices = events.filter(event_name__icontains=asked), group_choices.filter(name__icontains=asked)
    if request.method == 'POST':
        added = 0
        for event in events.filter(pk__in=row_ids(request.POST.getlist('events'))):
            added += bool(decks.add(item, event=event))
        for group in group_choices.filter(pk__in=row_ids(request.POST.getlist('groups'))):
            added += bool(decks.add(item, group=group))
        if added:
            item.save()  # its changed date
        messages.success(request, "Added %d." % added)
        return HttpResponseRedirect(item.get_absolute_url())
    taken = item.slides.values_list('event', 'group')
    return render(request, 'slide_deck_add.html', {
        'deck': item, 'events': events.select_related('location', 'group')[:MOST_LISTED], 'groups': group_choices,
        'asked': asked, 'more': events.count() > MOST_LISTED,
        'taken_events': {event for event, _ in taken if event}, 'taken_groups': {group for _, group in taken if group},
        'listed': LISTED})


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def deck_share(request, id):
    """Share a deck with members, or take it back to a draft."""
    item = get_object_or_404(SlideDeck, pk=id)
    item.shared = not item.shared
    item.save()
    messages.success(request, "Shared: members can open it now." if item.shared else "Back to a draft.")
    return HttpResponseRedirect(item.get_absolute_url())


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def deck_delete(request, id):
    """Delete a deck. Nothing else depends on one."""
    item = get_object_or_404(SlideDeck, pk=id)
    item.delete()
    messages.info(request, "Deleted %s." % item)
    return HttpResponseRedirect(reverse('events:decks'))


@login_required
@permission_required(MAKES, raise_exception=True)
def deck_zip(request, id):
    """The slides members see, as pictures in a zip file to paste into the meeting's PowerPoint, numbered as on the
    deck's page, which counts those left off too. With ``?changed=1``, only those changed or new since the last download. Each download notes what
    its slides said, for the next comparison."""
    item = get_object_or_404(SlideDeck, pk=id)
    numbered = [(number, slide, decks.slide(slide)) for number, slide in enumerate(
        decks.shown(request.user, item), start=1) if decks.members_see(decks.item_of(slide))]
    if request.GET.get('changed'):
        numbered = [each for each in numbered if decks.download_mark(item, each[1], each[2])]
    response = HttpResponse(drawing.deck([(number, drawn) for number, _, drawn in numbered]),
                            content_type='application/zip')
    decks.downloaded(item, [(slide, drawn) for _, slide, drawn in numbered])
    name = slugify(item.title) or 'deck'
    response['Content-Disposition'] = 'attachment; filename="%s%s-slides.zip"' % (
        name, '-changed' if request.GET.get('changed') else '')
    return response


def _slide_or_404(user, id):
    """A slide someone may see: exec any, members one of a shared deck whose event they can see."""
    slide = next(iter(decks.load(DeckSlide.objects.select_related('deck').filter(pk=id))), None)
    if slide is None:
        raise Http404
    if not decks.can_read(user, slide.deck) or decks.item_of(slide) is None:
        raise Http404
    if not (user.has_perm(MAKES) and calls.sees_all(user)) and not decks.members_see(decks.item_of(slide)):
        raise Http404
    return slide


def _slide_to_change(user, id):
    """A slide this maker may change: any for whoever sees every event, else one members see, as on the deck."""
    slide = get_object_or_404(DeckSlide.objects.select_related('deck'), pk=id)
    if not calls.sees_all(user) and not decks.members_see(decks.item_of(slide)):
        raise Http404
    return slide


@login_required
def slide_image(request, id):
    """One slide as a picture. A browser keeps it but asks each time, so it is checked again who may see it and sent
    again only when the slide, or the code that draws it, has changed."""
    drawn = decks.slide(_slide_or_404(request.user, id))
    mark = decks.fingerprint(drawn)
    etag = '"%s-%s"' % (mark, settings.GIT_RELEASE[:12])
    response = get_conditional_response(request, etag=etag)
    if response is None:
        data, kind = drawing.for_page(drawn, mark)
        response = HttpResponse(data, content_type=kind, headers={'ETag': etag})
    response['Cache-Control'] = 'private, no-cache'
    return response


@login_required
def slide_picture(request, id):
    """A slide's own picture."""
    slide = _slide_or_404(request.user, id)
    if not slide.picture:
        raise Http404
    return serve_file(request, slide.picture)


@login_required
@permission_required(MAKES, raise_exception=True)
def slide_edit(request, id):
    """One slide: the VP's line, listing its parts, and the overrides."""
    slide = _slide_to_change(request.user, id)
    item = decks.item_of(slide)
    if item is None:
        raise Http404
    data, files = (request.POST, request.FILES) if request.method == 'POST' else (None, None)
    form = DeckSlideForm(data, files, instance=slide, departments=decks.departments_of(slide),
                         parts=bool(calls.parts_of(item)))
    before = decks.overrides_of(slide)
    if request.method == 'POST' and form.is_valid():
        row = form.save(commit=False)
        decks.note_overrides(row, before)
        row.save()
        form.save_m2m()
        slide.deck.save()  # its changed date
        return HttpResponseRedirect(slide.deck.get_absolute_url() + '#slide-%d' % slide.pk)
    return render(request, 'slide_deck_slide.html', {'slide': slide, 'deck': slide.deck, 'item': item, 'form': form})


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def slide_checked(request, id):
    """Exec checked the overrides hiding a change and keeps them: what the event says now becomes what they replace."""
    slide = _slide_to_change(request.user, id)
    slide.override_basis = {}
    decks.note_overrides(slide)
    slide.save()
    return HttpResponseRedirect(slide.deck.get_absolute_url() + '#slide-%d' % slide.pk)


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def slide_move(request, id, to):
    """Move a slide one place up or down."""
    slide = _slide_to_change(request.user, id)
    decks.move(slide, up=to == 'up')
    slide.deck.save()
    return HttpResponseRedirect(slide.deck.get_absolute_url() + '#slide-%d' % slide.pk)


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def slide_remove(request, id):
    """Take a slide out of its deck."""
    slide = _slide_to_change(request.user, id)
    slide.delete()
    slide.deck.save()
    messages.info(request, "Took %s out of the deck." % slide)
    return HttpResponseRedirect(slide.deck.get_absolute_url())


@login_required
@permission_required(MAKES, raise_exception=True)
@require_POST
def from_call(request, id):
    """A new deck of a call's events and groups that members see, in the call's order."""
    made = decks.from_call(request.user, get_object_or_404(CrewCall, pk=id))
    messages.success(request, "Made %s from the call. Add or order its slides here." % made)
    return HttpResponseRedirect(made.get_absolute_url())


def _may_set_pictures(user):
    return user.has_perm(MAKES) or user.has_perm(calls.MAKES)


@login_required
def picture(request, id):
    """An event's picture, for whoever can see the event."""
    event = get_object_or_404(Event2019, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    if not event.picture:
        raise Http404
    return serve_file(request, event.picture)


@login_required
@permission_required('events.view_events', raise_exception=True)
def group_picture(request, group_id):
    """A group's picture, for whoever can open the group, and whoever sets it."""
    group = get_object_or_404(EventGroup, pk=group_id)
    if not (_may_set_pictures(request.user) and calls.sees_all(request.user) or groups.can_open(request.user, group)):
        raise PermissionDenied
    if not group.picture:
        raise Http404
    return serve_file(request, group.picture)


@login_required
def picture_edit(request, id=None, group_id=None):
    """Set or clear an event's or a group's picture, for its call cards and its GBM slides. Taken by whoever makes calls
    or decks."""
    if not _may_set_pictures(request.user):
        raise PermissionDenied
    item = get_object_or_404(EventGroup, pk=group_id) if group_id else get_object_or_404(Event2019, pk=id)
    if not (groups.sees_all(request.user, item) if group_id else can_view(request.user, item)):
        raise PermissionDenied
    form = forms.modelform_factory(type(item), fields=('picture',))(
        request.POST or None, request.FILES or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "Saved the picture." if item.picture else "Took the picture off.")
        return HttpResponseRedirect(item.get_absolute_url())
    return render(request, 'event_picture.html', {'item': item, 'form': form})
