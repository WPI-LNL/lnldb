"""Calendar notes from the Calendar page: adding several at once, and changing or deleting one by clicking it on the
calendar. The admin keeps the rest, such as copying a year's notes forward."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.forms import modelformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from events.forms import CalendarNoteForm
from events.models import CalendarNote
from helpers.revision import set_revision_comment

#: Empty rows the Add notes page starts with. More come from its Add a line button.
ROWS = 3


@login_required
@permission_required('events.add_calendarnote', raise_exception=True)
def add_notes(request):
    """Several notes at once, a row each, such as a term's academic days. Empty rows are left out. Back to the page it
    was opened from (``?next=``, such as the Secretary page), else to the calendar at the first new note's month."""
    rows = modelformset_factory(CalendarNote, form=CalendarNoteForm, extra=ROWS, can_delete=True)
    formset = rows(request.POST or None, queryset=CalendarNote.objects.none(), prefix='notes')
    asked = request.POST.get('next') or request.GET.get('next')
    back = _back(request)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Added calendar notes', None)
        made = formset.save()
        if not made:
            messages.info(request, "Nothing was added: every row was empty.")
            return HttpResponseRedirect(back)
        messages.success(request, 'Added %d note%s.' % (len(made), '' if len(made) == 1 else 's'))
        if asked and back == asked:
            return HttpResponseRedirect(back)
        first = min(note.start for note in made)
        return HttpResponseRedirect('%s?date=%s' % (reverse('events:calendar'), first.isoformat()))
    return render(request, 'calendar_notes_add.html', {
        'formset': formset, 'back': back, 'back_label': _back_label(back), 'next': asked if asked and back == asked else ''})


def _back(request):
    """Where to go after a note: the calendar it was clicked on (``?next=``, at the month it showed), if it is one of
    ours, else the Calendar page."""
    asked = request.POST.get('next') or request.GET.get('next')
    if asked and url_has_allowed_host_and_scheme(asked, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure()):
        return asked
    return reverse('events:calendar')


def _back_label(back):
    """The back link's words: the page it goes to, as every back link says."""
    for name, words in (('events:calendar', 'Calendar'), ('accounts:secretary-terms', 'Terms and meetings')):
        if back.startswith(reverse(name)):
            return words
    return 'Back'


@login_required
def edit_note(request, id):
    """One note already on the calendar: change it, or delete it. Back to the calendar it was clicked on."""
    note = get_object_or_404(CalendarNote, pk=id)
    if not request.user.has_perm('events.change_calendarnote'):
        raise PermissionDenied
    back = _back(request)
    if request.method == 'POST' and 'delete' in request.POST:
        if not request.user.has_perm('events.delete_calendarnote'):
            raise PermissionDenied
        note.delete()
        messages.success(request, 'Deleted "%s".' % note.title)
        return HttpResponseRedirect(back)
    form = CalendarNoteForm(request.POST or None, instance=note)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Changed the note', None)
        note = form.save()
        messages.success(request, 'Saved "%s".' % note.title)
        return HttpResponseRedirect(back)
    return render(request, 'calendar_note.html', {
        'form': form, 'note': note, 'title': 'Edit note', 'back': back,
        'back_label': _back_label(back),
        'may_delete': request.user.has_perm('events.delete_calendarnote')})
