"""The Secretary's *Terms and meetings*, a view of the Secretary tab beside *Membership*: one academic year's terms with
each term's weekly meetings and calendar notes, the rooms still to book, and the pages that change them: a term's days
of classes, a new academic year's terms, a term's weekly meetings (``meetings/terms.py``), making a weekly meeting's
meetings for the whole term, and moving those not changed by hand when its day, time or room changes.

Seeing it needs the Secretary tab's permission (``accounts.change_membership``). Changing anything needs the officers'
permission to edit terms (``events.change_term``) as well, and adding a year ``events.add_term`` too. Someone with only
the terms permission still has the Django admin, as before. Making meetings needs ``meetings.create_mtg`` too, and
moving them ``meetings.edit_mtg``.
"""
import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.forms import modelformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.formats import date_format
from django.urls import reverse

from events import terms
from events.forms import TermForm, TermYearForm
from events.models import Term
from helpers.revision import set_revision_comment
from meetings import notices as meeting_notices, terms as meeting_terms
from meetings.forms import BaseTermMeetingFormSet, TermMeetingForm
from meetings.models import TermMeeting
from meetings.views import invite_failure_message, send_invites

EDIT_TERMS = ('accounts.change_membership', 'events.change_term')


def back_to(term):
    """*Terms and meetings*, at the year and card of ``term``."""
    return '%s?year=%d#term-%s' % (reverse('accounts:secretary-terms'), terms.academic_year(term), term.code)


@login_required
@permission_required('accounts.change_membership', raise_exception=True)
def terms_page(request):
    """One academic year (``?year=``, the year it starts in; else the year of the term now), chosen in the filter bar
    from the years with terms typed in: a card for each term with its days of classes, weekly meetings and calendar
    notes, and above them the rooms still to book. The edit buttons show only to someone who may change them."""
    try:
        year = int(request.GET.get('year'))
    except (TypeError, ValueError):
        year = meeting_terms.default_year()
    to_book, typed_in_to = meeting_terms.rooms_to_book()
    user = request.user
    return render(request, 'secretary_terms.html', {
        'year': year, 'year_label': '%d to %d' % (year, year + 1),
        'here': '%s?year=%d' % (reverse('accounts:secretary-terms'), year),
        'term_cards': meeting_terms.year_cards(year),
        'years': sorted({terms.academic_year(term) for term in Term.objects.only('term', 'year')} | {year}),
        'has_year_after': terms.terms_of_year(year + 1).exists(),
        'to_book': to_book, 'typed_in_to': typed_in_to,
        'may_edit_terms': user.has_perm('events.change_term'),
        'may_make': user.has_perm('events.change_term') and user.has_perm('meetings.create_mtg'),
        'may_add_terms': user.has_perm('events.change_term') and user.has_perm('events.add_term'),
        'may_add_notes': user.has_perm('events.add_calendarnote'),
        'may_edit_notes': user.has_perm('events.change_calendarnote'),
    })


@login_required
@permission_required(EDIT_TERMS, raise_exception=True)
def edit_term(request, pk):
    """A term's first and last day of classes, and the day it counts from if this year is split differently."""
    term = get_object_or_404(Term, pk=pk)
    form = TermForm(request.POST or None, instance=term)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Changed the days of classes', None)
        form.save()
        messages.success(request, "Saved %s's days of classes." % term.code)
        return HttpResponseRedirect(back_to(term))
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Edit days of classes", 'sub': "%s %d" % (term.get_term_display(), term.year),
        'back_url': back_to(term), 'back_label': 'Terms and meetings'})


@login_required
@permission_required(EDIT_TERMS + ('events.add_term',), raise_exception=True)
def add_year(request):
    """A new academic year's terms, typed in from WPI's academic calendar. ``?year=`` is the year it starts in."""
    try:
        year = int(request.GET.get('year') or request.POST.get('year'))
    except (TypeError, ValueError):
        year = meeting_terms.default_year() + 1
    back = '%s?year=%d' % (reverse('accounts:secretary-terms'), year)
    form = TermYearForm(year, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        made = form.save()
        if made:
            messages.success(request, "Added %s." % ', '.join(term.code for term in made))
        else:
            messages.info(request, "Nothing was added: every term was left empty.")
        return HttpResponseRedirect(back)
    return render(request, 'secretary_term_year.html', {'form': form, 'year': year, 'back': back})


def _rows_to_start_from(request, term):
    """For a term with no weekly meetings yet: the rows its table opens with, the earlier term they can be copied
    from (or None), and whether they are that term's (``?copy=<term>``) and not a row for each public type."""
    source = meeting_terms.earlier_with_meetings(term)
    copy_from = request.GET.get('copy')
    if not (copy_from and source and copy_from == str(source.pk)):
        return [{'meeting_type': kind.pk} for kind in meeting_terms.public_types()], source, False
    # Not when saving: a new row the same as the one it started from would be left out as untouched.
    initial = [] if request.method == 'POST' else [
        {'meeting_type': row.meeting_type_id, 'day': row.day, 'start': row.start, 'end': row.end,
         'location': row.location_id} for row in TermMeeting.objects.filter(term=source)]
    return initial, source, True


def _with_meetings_to_move(before, waiting):
    """The saved rows whose day, time or room changed and that have meetings to move, as the row's id to how it was:
    as it was before this save (``before``), or before an earlier one whose "Move them?" was never answered
    (``waiting``)."""
    changed = {}
    for row in TermMeeting.objects.filter(pk__in=before).select_related('term'):
        for was in (before[row.pk], waiting.get(str(row.pk))):
            if was and meeting_terms.moved(was, row) and meeting_terms.moves(row, was).to_move:
                changed[str(row.pk)] = was
                break
    return changed


@login_required
@permission_required(EDIT_TERMS, raise_exception=True)
def term_meetings(request, pk):
    """When and where each type of meeting is held every week of one term. With none set yet, it starts with a row for
    each public type, or, with ``?copy=<term>``, the rows of an earlier term to change and save."""
    term = get_object_or_404(Term, pk=pk)
    rows = TermMeeting.objects.filter(term=term).select_related('meeting_type')
    saved = rows.exists()
    initial, source, copying = ([], None, False) if saved else _rows_to_start_from(request, term)
    # Saved rows open with no blank one under them, as every table of lines does (its Add button makes one); with
    # none saved, the rows to start from.
    formset_class = modelformset_factory(TermMeeting, form=TermMeetingForm, formset=BaseTermMeetingFormSet,
                                         extra=0 if saved else max(len(initial), 1), can_delete=True)
    formset = formset_class(request.POST or None, queryset=rows, initial=initial, prefix='meetings')
    before = {row.pk: meeting_terms.snapshot(row) for row in rows}
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment("Changed the term's meetings", None)
        for form in formset.forms:
            form.instance.term = term
        formset.save()
        messages.success(request, "Saved %s's meetings." % term.code)
        changed = _with_meetings_to_move(before, request.session.get(MOVES_KEY) or {})
        if changed:
            request.session[MOVES_KEY] = changed
            return HttpResponseRedirect(reverse('accounts:secretary-term-move', args=[term.pk]))
        return HttpResponseRedirect(back_to(term))
    return render(request, 'secretary_term_meetings.html', {
        'formset': formset, 'term': term, 'source': source, 'copying': copying, 'back': back_to(term)})


#: Where the rows' day, times and room before a save wait for the page that offers to move their meetings.
MOVES_KEY = 'secretary-term-moves'


def _ticked_days(request, row):
    """The weeks ticked on the form that are days of ``row``. Anything else sent is dropped."""
    offered, days = set(meeting_terms.days_of(row)), []
    for value in request.POST.getlist('on'):
        try:
            day = datetime.date.fromisoformat(value)
        except ValueError:
            continue
        if day in offered:
            days.append(day)
    return days


@login_required
@permission_required(EDIT_TERMS + ('meetings.create_mtg',), raise_exception=True)
def make_meetings(request, pk):
    """Make one weekly meeting's meetings for its whole term: a preview of every week, ticked unless it is past or
    already has that meeting, with the calendar notes on each day beside it; then the ticked ones, each with its
    invite. Any of them can be changed afterwards like any meeting."""
    row = get_object_or_404(TermMeeting.objects.select_related('term', 'meeting_type', 'location'), pk=pk)
    back = back_to(row.term)
    if request.method != 'POST':
        return render(request, 'secretary_make_meetings.html', {
            'row': row, 'weeks': meeting_terms.weeks(row), 'back': back})
    days = _ticked_days(request, row)
    if not days:
        messages.info(request, "Nothing was made: no week was ticked.")
        return HttpResponseRedirect(back)
    made = meeting_terms.make(row, days)
    failed = send_invites(made)
    if failed:
        messages.warning(request, invite_failure_message(made, failed))
    if made:
        messages.success(request, "Made %d %s meeting%s for %s, %s to %s." % (
            len(made), row.meeting_type, '' if len(made) == 1 else 's', row.term.code,
            _day(made[0]), _day(made[-1])))
    else:
        messages.info(request, "Nothing was made: those weeks already have the meeting.")
    return HttpResponseRedirect(back)


@login_required
@permission_required(EDIT_TERMS + ('meetings.edit_mtg',), raise_exception=True)
def move_meetings(request, pk):
    """After a term's meetings were saved with a new day, time or room: the meetings yet to come that were made from
    them and are still as they were, to move with them, and those that stay (``meetings.terms.Moves``). Moving sends
    each moved meeting's update to its invitees."""
    term = get_object_or_404(Term, pk=pk)
    back = back_to(term)
    waiting = request.session.get(MOVES_KEY) or {}
    rows = TermMeeting.objects.filter(term=term, pk__in=[int(key) for key in waiting]).select_related(
        'term', 'meeting_type', 'location')
    found = [meeting_terms.moves(row, waiting[str(row.pk)]) for row in rows]
    found = [each for each in found if each.to_move]
    if request.method == 'POST' or not found:
        request.session.pop(MOVES_KEY, None)
        if request.method == 'POST' and 'move' in request.POST and found:
            done = [meeting for each in found for meeting in meeting_terms.move(each)]
            failed = send_invites(done, is_update=True)
            if failed:
                messages.warning(request, "The calendar updates for %d meeting%s could not be sent. The meetings are "
                                          "moved." % (len(failed), '' if len(failed) == 1 else 's'))
            messages.success(request, "Moved %d meeting%s." % (len(done), '' if len(done) == 1 else 's'))
            meeting_notices.warn_after_moving(request, done)
        return HttpResponseRedirect(back)
    return render(request, 'secretary_move_meetings.html', {'term': term, 'found': found, 'back': back})


def _day(meeting):
    return date_format(timezone.localtime(meeting.datetime).date(), 'M j')
