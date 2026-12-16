"""The Secretary's *Terms and meetings*, a view of the Secretary tab beside *Membership*: one academic year's terms with
each term's weekly meetings and calendar notes, the rooms still to book, and the pages that change them: a term's days
of classes, a new academic year's terms, and a term's weekly meetings (``meetings/terms.py``).

Seeing it needs the Secretary tab's permission (``accounts.change_membership``). Changing anything needs the officers'
permission to edit terms (``events.change_term``) as well, and adding a year ``events.add_term`` too. Someone with only
the terms permission still has the Django admin, as before.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.forms import modelformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from events import terms
from events.forms import TermForm, TermYearForm
from events.models import Term
from helpers.revision import set_revision_comment
from meetings import terms as meeting_terms
from meetings.forms import BaseTermMeetingFormSet, TermMeetingForm
from meetings.models import TermMeeting

EDIT_TERMS = ('accounts.change_membership', 'events.change_term')


def back_to(term):
    """*Terms and meetings*, at the year and card of ``term``."""
    return '%s?year=%d#term-%s' % (reverse('accounts:secretary-terms'), terms.academic_year(term), term.code)


@login_required
@permission_required('accounts.change_membership', raise_exception=True)
def terms_page(request):
    """One academic year (``?year=``, the year it starts in; else the year of the term now): a card for each term with
    its days of classes, weekly meetings and calendar notes, and above them the rooms still to book. The edit buttons
    show only to someone who may change them."""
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
        'has_year_before': terms.terms_of_year(year - 1).exists(),
        'has_year_after': terms.terms_of_year(year + 1).exists(),
        'to_book': to_book, 'typed_in_to': typed_in_to,
        'may_edit_terms': user.has_perm('events.change_term'),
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
        'form': form, 'msg': "%s %d (%s)" % (term.get_term_display(), term.year, term.code),
        'back_url': back_to(term)})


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


@login_required
@permission_required(EDIT_TERMS, raise_exception=True)
def term_meetings(request, pk):
    """When and where each type of meeting is held every week of one term. With none set yet, it starts with a row for
    each public type, or, with ``?copy=<term>``, the rows of an earlier term to change and save."""
    term = get_object_or_404(Term, pk=pk)
    rows = TermMeeting.objects.filter(term=term).select_related('meeting_type')
    initial, source, copying = [], None, False
    if not rows.exists():
        source = meeting_terms.earlier_with_meetings(term)
        copy_from = request.GET.get('copy')
        if copy_from and source and copy_from == str(source.pk):
            copying = True
            initial = [{'meeting_type': row.meeting_type_id, 'day': row.day, 'start': row.start, 'end': row.end,
                        'location': row.location_id} for row in TermMeeting.objects.filter(term=source)]
        else:
            initial = [{'meeting_type': kind.pk} for kind in meeting_terms.public_types()]
    formset_class = modelformset_factory(TermMeeting, form=TermMeetingForm, formset=BaseTermMeetingFormSet,
                                         extra=max(len(initial), 1), can_delete=True)
    formset = formset_class(request.POST or None, queryset=rows, initial=initial, prefix='meetings')
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment("Changed the term's meetings", None)
        for form in formset.forms:
            form.instance.term = term
        formset.save()
        messages.success(request, "Saved %s's meetings." % term.code)
        return HttpResponseRedirect(back_to(term))
    return render(request, 'secretary_term_meetings.html', {
        'formset': formset, 'term': term, 'source': source, 'copying': copying, 'back': back_to(term)})
