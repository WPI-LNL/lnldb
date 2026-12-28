"""Card access pages, under ``/db/members/access/``: who holds each level, adding and changing access, the bulk
requests to the Student Activities Office, temp IDs and cards, and the lockbox."""
import datetime

import reversion
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST
from django.urls import reverse
from django.utils import timezone

from accounts.perms import open_profiles
from data.templatetags.lnldb_tags import when
from data.views import serve_file
from helpers.moves import VERBS, narrow_log
from helpers.revision import set_revision_comment

from . import bulk, lockbox, reminders, removal, tempids
from .forms import (AccessForm, AddAccessForm, DeclineForm, HandOverForm, MoveForm, PickPersonForm, RemindForm,
                    RemoveAccessForm, TempIDForm)
from .models import (Access, AccessLevel, AccessRequest, BoxEvent, KeyRing, RequestLine, TempCard,
                     TempIDRequest, TempIDSettings)

#: A request page's answer for a line WPI refused that shouldn't be sent again.
DROP = 'drop'

#: How far ahead "Ending soon" looks.
SOON = datetime.timedelta(days=61)


@login_required
@permission_required('access.view_access', raise_exception=True)
def access_list(request):
    """Who holds each level. The Show switch: what is held now (the default), ``?show=soon`` what is held and ends in
    the next two months, to renew, ``?show=ended`` what ran out on its date or was taken away early. ``?level=<id>``
    narrows to one level."""
    show = request.GET.get('show') if request.GET.get('show') in ('soon', 'ended') else ''
    rows = Access.objects.select_related('person', 'level').prefetch_related('reasons')
    if show == 'soon':
        rows = rows.held().filter(ends__lte=timezone.localdate() + SOON)
    elif show == 'ended':
        rows = rows.not_held().order_by('-ends', 'person__last_name')
    else:
        rows = rows.held()
    levels = list(AccessLevel.objects.all())
    level = next((each for each in levels if str(each.pk) == request.GET.get('level')), None)
    if level:
        rows = rows.filter(level=level)
    if show == 'soon':
        rows = rows.order_by('ends', 'person__last_name')
    return render(request, 'access/access_list.html', {
        'rows': rows, 'levels': levels, 'level': level, 'show': show,
        'see_ids': request.user.has_perm('access.change_access')})


def _save(form, request, what):
    with transaction.atomic():
        set_revision_comment(what, form)
        access = form.save()
    messages.success(request, "Saved %s." % access)
    return HttpResponseRedirect(reverse('access:list') + '?level=%d' % access.level_id)


@login_required
@permission_required('access.add_access', raise_exception=True)
def access_new(request):
    """Add someone to one or more levels: first whose (``?person=<id>``), then a row per level with its reasons and end
    date. ``?level=<id>`` ticks one."""
    pk = request.POST.get('person') or request.GET.get('person', '')
    if not pk.isdecimal():
        pick = PickPersonForm(request.GET if request.GET.get('person') == '' else None)
        return render(request, 'form_crispy.html', {
            'form': pick, 'msg': "Add access", 'back_url': reverse('access:list'), 'back_label': "Card access"})
    person = get_object_or_404(get_user_model(), pk=pk)
    form = AddAccessForm(person, request.POST or None, tick=request.GET.get('level'))
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            reversion.set_comment("Added")
            made = form.save()
        messages.success(request, "Added %s to %s." % (person, ', '.join(str(access.level) for access in made)))
        return HttpResponseRedirect(reverse('access:list') + ('?level=%d' % made[0].level_id if len(made) == 1 else ''))
    return render(request, 'access/access_add.html', {'form': form, 'person': person})


@login_required
@permission_required('access.change_access', raise_exception=True)
def access_edit(request, pk):
    """Change someone's reasons, end date or note (``AccessForm``), with *Remove access* in the header while it can be
    taken away, and *Keep access* while a removal waits to be sent."""
    access = get_object_or_404(Access.objects.select_related('person', 'level'), pk=pk)
    form = AccessForm(request.POST or None, instance=access).sent_by(request)
    changed_since = None
    if request.method == 'POST' and form.is_valid() and form.held_back():
        access = Access.objects.select_related('person', 'level').get(pk=pk)  # as saved, without what was typed
        sent, form = form, AccessForm(instance=access)
        changed_since = form.put_back(sent)
    elif request.method == 'POST' and form.is_valid():
        sends = form.sends_new_date
        response = _save(form, request, 'Changed')
        if sends:
            messages.info(request, "The new end date goes to WPI on the next request.")
        return response
    return render(request, 'access/access_edit.html', {
        'form': form, 'msg': str(access), 'access': access, 'back_url': reverse('access:list'),
        'back_label': "Card access", 'may_remove': removal.removable(access),
        'changed_since': changed_since}, status=409 if changed_since else 200)


@login_required
@permission_required('access.change_access', raise_exception=True)
def access_remove(request, pk):
    """Take access away before its end date, saying why. Access WPI has goes on the next request as *to remove*;
    access never sent is removed at once, with nothing to send, and ended access only loses the new date waiting to be
    sent (``removal.remove``)."""
    access = get_object_or_404(Access.objects.select_related('person', 'level'), pk=pk)
    back = reverse('access:edit', args=[access.pk])
    if not removal.removable(access):
        messages.error(request, "%s can't be removed now: it is %s." % (
            access, "ended" if access.ended else access.get_status_display().lower()))
        return HttpResponseRedirect(back)
    sent = access.held_in_wpi
    form = RemoveAccessForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        why = "Removed early: %s" % form.cleaned_data['why']
        with transaction.atomic():
            reversion.set_comment(why)
            removal.remove(access, why)
        if sent:
            messages.success(request, "%s goes on the next request to WPI, to be removed. Keep access undoes that until "
                                      "then." % access)
        elif access.in_wpi:
            messages.success(request, "%s has ended again: its new date won't be sent to WPI." % access)
        else:
            messages.success(request, "Removed %s. It was never sent to WPI, so nothing goes to them." % access)
        return HttpResponseRedirect(reverse('access:list') + '?level=%d' % access.level_id)
    return render(request, 'access/access_remove.html', {
        'form': form, 'access': access, 'sent': sent, 'back': back})


@login_required
@permission_required('access.change_access', raise_exception=True)
@require_POST
def access_keep(request, pk):
    """Undo a removal that hasn't been sent yet: the access is active again."""
    access = get_object_or_404(Access, pk=pk)
    with transaction.atomic():
        kept = removal.keep(access)
        if kept:
            reversion.set_comment("Kept: the removal was undone before it was sent")
    if kept:
        messages.success(request, "Kept %s: the removal won't be sent." % access)
    else:
        messages.error(request, "The removal of %s has already gone to WPI." % access)
    return HttpResponseRedirect(reverse('access:edit', args=[access.pk]))


@login_required
@permission_required('access.change_access', raise_exception=True)
def request_list(request):
    """What is waiting to be sent, to tick and make a request of (``bulk.make``), and the requests made, those with
    lines still waiting for WPI first. Someone with no WPI ID on record can't be sent."""
    rows = list(bulk.waiting())
    if request.method == 'POST':
        ticked = set(request.POST.getlist('rows'))
        made = bulk.make([row for row in rows if str(row.pk) in ticked], request.user)
        if made is None:
            messages.error(request, "Tick at least one person with a WPI ID on record.")
        else:
            count = made.lines.count()
            messages.success(request, "Made a request of %d line%s. Download it and send it to the Student "
                                      "Activities Office." % (count, '' if count == 1 else 's'))
            return HttpResponseRedirect(made.get_absolute_url())
    made = AccessRequest.objects.select_related('made_by').annotate(
        waiting=Count('lines', filter=Q(lines__outcome=RequestLine.WAITING)), size=Count('lines'))
    return render(request, 'access/requests.html', {
        'rows': rows, 'requests': sorted(made, key=lambda each: not each.waiting)})


@login_required
@permission_required('access.change_access', raise_exception=True)
def request_detail(request, pk):
    """One request: its file, and each line to mark as WPI answers (``bulk.settle``): done, or refused (with why) and
    either sent again or dropped, back to what WPI's system has."""
    made = get_object_or_404(AccessRequest.objects.select_related('made_by'), pk=pk)
    lines = list(made.lines.select_related('access__person', 'access__level'))
    if request.method == 'POST':
        moved, left, missing = 0, [], []
        for line in lines:
            outcome = request.POST.get('outcome-%d' % line.pk)
            again = outcome != DROP
            outcome = RequestLine.REFUSED if outcome == DROP else outcome
            if line.outcome != RequestLine.WAITING or outcome not in (RequestLine.DONE, RequestLine.REFUSED):
                continue
            note = request.POST.get('note-%d' % line.pk, '').strip()[:200]
            if outcome == RequestLine.REFUSED and not note:
                missing.append(str(line.access.person))
                continue
            if bulk.settle(line, outcome, note, again):
                moved += 1
            else:
                left.append(str(line.access))
        if moved:
            messages.success(request, "Saved %d line%s." % (moved, '' if moved == 1 else 's'))
        if left:
            messages.warning(request, "Marked, but changed by hand since it was sent, so left as it is: %s."
                             % ', '.join(left))
        if missing:
            messages.error(request, "Say why WPI refused it: %s." % ', '.join(missing))
        return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'access/request_detail.html', {
        'made': made, 'lines': lines, 'waiting': any(line.outcome == RequestLine.WAITING for line in lines),
        'opens': open_profiles(request.user, [line.access.person for line in lines])})


@login_required
@require_GET
@permission_required('access.change_access', raise_exception=True)
def request_file(request, pk):
    """A request's spreadsheet, as it was made."""
    made = get_object_or_404(AccessRequest, pk=pk)
    return serve_file(request, made.file, forced_name=made.download_name)


def _may_see_temp_ids(user):
    return tempids.may_ask(user) or user.has_perm('access.approve_tempidrequest') or \
        user.has_perm('access.put_in_tempidrequest')


@login_required
def temp_id_list(request):
    """Temp IDs: those waiting for approval, the physical temp IDs to hand over and the crew chiefs of coming events with
    no temp ID (for those who approve), those approved and waiting to be put in, each marked new or an extension (for
    those who put them in), and the person's own."""
    if not _may_see_temp_ids(request.user):
        raise PermissionDenied
    settings = TempIDSettings.load()
    level = settings.level
    everything = TempIDRequest.objects.select_related('person', 'asked_by').prefetch_related('events')
    to_approve = to_put_in = to_hand_over = no_cover = None
    approved = everything.filter(status=TempIDRequest.APPROVED).order_by('starts')
    if request.user.has_perm('access.approve_tempidrequest'):
        to_approve = everything.filter(status=TempIDRequest.ASKED).order_by('starts')
        to_hand_over = approved.filter(physical=True)
        no_cover = [(position, office, reminders.ask_url(position.event, position.person))
                    for position, office in reminders.uncovered(settings)]
    if request.user.has_perm('access.put_in_tempidrequest'):
        to_put_in = list(approved.filter(physical=False))
        holds = tempids.held_by([each.person_id for each in to_put_in], level) if level else {}
        to_put_in = [(each, tempids.what_it_does(each, level, holds)) for each in to_put_in]
    mine = everything.select_related('card').prefetch_related('card__log').filter(  # what a card's status reads
        Q(person=request.user) | Q(asked_by=request.user))[:20]
    return render(request, 'access/temp_ids.html', {
        'to_approve': to_approve, 'to_put_in': to_put_in, 'to_hand_over': to_hand_over, 'no_cover': no_cover,
        'mine': mine,
        'chiefs': [position for position, _, _ in no_cover or []],
        'opens': open_profiles(request.user, [position.person for position, _, _ in no_cover or []]),
        'acts': to_approve is not None or to_put_in is not None,
        'set_up': level is not None, 'office': settings.office})


@login_required
def temp_id_new(request):
    """Ask for a temp ID, for yourself; those who approve may ask for someone else (``?person=<id>`` picks whose
    events are offered). ``?event=<id>`` ticks one of them."""
    if not tempids.may_ask(request.user):
        raise PermissionDenied
    others = tempids.may_ask_for_others(request.user)
    person = request.user
    if others and (request.POST.get('person') or request.GET.get('person', '')).isdecimal():
        person = get_object_or_404(get_user_model(), pk=request.POST.get('person') or request.GET['person'])
    initial = {'person': person.pk, 'events': [request.GET['event']] if request.GET.get('event', '').isdecimal() else []}
    form = TempIDForm(request.POST or None, person=person, ask_for_others=others, initial=initial)
    if request.method == 'POST' and form.is_valid():
        made = form.save(commit=False)
        made.person = form.cleaned_data.get('person') or request.user
        made.asked_by = request.user
        made.physical = made.physical or tempids.needs_card(made.person)
        made.save()
        form.save_m2m()
        if tempids.asked(made):
            messages.success(request, "Asked. Exec are told, and you'll hear when it is approved.")
        else:
            messages.warning(request, "Asked, but nobody holds the positions that are told. Let an officer know.")
        return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Ask for a temp ID", 'back_url': reverse('access:temp-ids'), 'back_label': "Temp IDs",
        'intro': "Your WPI ID is added to LNL's loaner access for some dates, usually to crew chief events."})


def _temp_id_for(request, pk):
    made = get_object_or_404(TempIDRequest.objects.select_related('person', 'asked_by', 'decided_by', 'put_in_by'),
                             pk=pk)
    if request.user not in (made.person, made.asked_by) and not (
            request.user.has_perm('access.approve_tempidrequest')
            or request.user.has_perm('access.put_in_tempidrequest')):
        raise PermissionDenied
    return made


@login_required
def temp_id_detail(request, pk):
    """One request: its dates, events and where it stands, with what the person looking may do next."""
    made = _temp_id_for(request, pk)
    level = TempIDSettings.load().level
    return render(request, 'access/temp_id.html', {
        'made': made, 'does': tempids.what_it_does(made, level) if level else None, 'set_up': level is not None,
        'may_approve': tempids.may(request.user, made, 'approve'),
        # No button until the level is set in the admin; a press then is told to set it (temp_id_step).
        'may_put_in': level is not None and tempids.may(request.user, made, 'put-in'),
        'may_hand_over': tempids.may(request.user, made, 'hand-over'),
        'may_withdraw': tempids.may(request.user, made, 'withdraw')})


@login_required
@require_POST
def temp_id_step(request, pk, step):
    """Approve, put in or withdraw, each only from the status it follows and by whoever may (``tempids.may``). A press
    that comes after someone else's answer changes nothing and says where the request stands."""
    made = _temp_id_for(request, pk)
    if not tempids.whose(request.user, made, step):
        raise PermissionDenied
    if not tempids.may(request.user, made, step):
        messages.error(request, tempids.moved_on(made))
        return HttpResponseRedirect(made.get_absolute_url())
    try:
        _take_step(request, made, step)
    except ValueError as error:  # answered between this page being asked for and the step
        messages.error(request, str(error))
    return HttpResponseRedirect(made.get_absolute_url())


def _take_step(request, made, step):
    """Take the step and say what it did."""
    if step == 'approve':
        if tempids.approve(made, request.user) == []:
            messages.warning(request, "Approved, but nobody holds the positions that are told to put it in.")
        else:
            messages.success(request, "Approved. %s is told." % made.person if made.physical else
                             "Approved. Whoever puts temp IDs in is told.")
    elif step == 'put-in':
        if TempIDSettings.load().level is None:
            messages.error(request, "Set the temp ID level in the admin first (Access, Temp ID settings).")
        else:
            access = tempids.put_in(made, request.user)
            messages.success(request, "Marked put in. %s now has %s %s." % (
                made.person, access.level, "until %s" % when(access.ends) if access.ends else "for good"))
    else:  # 'withdraw': declining and handing over have their own pages, which ask why and which card
        tempids.withdraw(made)
        messages.success(request, "Withdrawn.")


@login_required
@permission_required('access.approve_tempidrequest', raise_exception=True)
def temp_id_decline(request, pk):
    """Decline a request waiting for approval, saying why; the person is told."""
    made = _temp_id_for(request, pk)
    if not tempids.may(request.user, made, 'decline'):
        messages.error(request, "Only a request waiting for approval can be declined.")
        return HttpResponseRedirect(made.get_absolute_url())
    form = DeclineForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            tempids.decline(made, request.user, form.cleaned_data['because'])
        except ValueError as error:  # answered between this page being asked for and the step
            messages.error(request, str(error))
        else:
            messages.success(request, "Declined. %s is told why." % made.person)
        return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Decline temp ID",
                                                'back_url': made.get_absolute_url(), 'back_label': str(made)})


@login_required
@permission_required('access.approve_tempidrequest', raise_exception=True)
def temp_id_hand_over(request, pk):
    """Hand a stored physical temp ID over for an approved request that asked for one, which finishes it."""
    made = _temp_id_for(request, pk)
    if not tempids.may(request.user, made, 'hand-over'):
        messages.error(request, "Only an approved request for a physical temp ID can have one handed over.")
        return HttpResponseRedirect(made.get_absolute_url())
    form = HandOverForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            tempids.hand_over(made, form.cleaned_data['card'], request.user)
        except ValueError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "%s has card %s." % (made.person, form.cleaned_data['card']))
            return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Hand over a physical temp ID", 'back_url': made.get_absolute_url(),
        'back_label': str(made), 'sub': "%s – %s" % (when(made.starts), when(made.ends))})


@login_required
@permission_required('access.view_tempcard', raise_exception=True)
def physical_temp_ids(request):
    """The physical temp IDs: where each is, who has it and until when, and its log. Officers mark them returned,
    lost or found. Cards are added in the admin."""
    cards = TempCard.objects.select_related('holder').prefetch_related('log__by', 'log__holder', Prefetch(
        'loans', TempIDRequest.objects.order_by('-put_in_on'), to_attr='newest_loans'))  # as TempCard.loan, in one query
    return render(request, 'access/physical_temp_ids.html', {
        'cards': [(card, card.newest_loans[0] if card.state == TempCard.OUT and card.newest_loans else None)
                  for card in cards],
        'may_change': request.user.has_perm('access.change_tempcard')})


def _number(card):
    """The card's number and WPI ID, for the message saying to email campus card access."""
    ids = []
    if card.number:
        ids.append("card number %s" % card.number)
    if card.wpi_id:
        ids.append("WPI ID %s" % card.wpi_id)
    return " (%s)" % ", ".join(ids) if ids else ""


@login_required
@require_POST
@permission_required('access.change_tempcard', raise_exception=True)
def physical_temp_id_change(request, pk, change):
    """Mark a card returned, lost or found."""
    card = get_object_or_404(TempCard, pk=pk)
    if not tempids.change_card(card, change, request.user):
        messages.error(request, "Card %s can't be marked %s from where it is." % (card, change))
    elif change == 'lost':
        messages.warning(request, "Card %s is marked lost. Email campus card access to have it deactivated%s." % (
            card, _number(card)))
    elif change == 'found':
        messages.success(request, "Card %s is back in storage. Email campus card access to have it turned back on%s."
                         % (card, _number(card)))
    else:
        messages.success(request, "Card %s is back in storage." % card)
    return HttpResponseRedirect(reverse('access:physical-temp-ids'))


@login_required
@permission_required('access.use_keyring', raise_exception=True)
def keys(request):
    """The key rings: where each is and its reminder, with Check out, Check in and Hand off; and the lockbox
    log, narrowed to one ring with ``?ring=<id>`` or one person with ``?person=<id>``."""
    flagged = lockbox.flagged()
    rings = KeyRing.objects.select_related('owner', 'holder')
    log = BoxEvent.objects.select_related('ring', 'by', 'to').prefetch_related('missing')
    log, narrowed = narrow_log(log, request, 'ring')
    rings = [(ring, ring in flagged, lockbox.may_set_reminder(request.user, ring)) for ring in rings]
    rings.sort(key=lambda row: (row[0].holder is None, not row[1]))  # out, then missing, then the rest in order
    return render(request, 'access/keys.html', {
        'rings': rings, 'log': log, 'narrowed': narrowed})


@login_required
@permission_required('access.use_keyring', raise_exception=True)
def key_move(request, pk, kind):
    """Check a ring out, in or hand it off, ticking the rings in the box."""
    ring = get_object_or_404(KeyRing, pk=pk)
    back = reverse('access:keys')
    if not lockbox.allowed(ring, kind):
        messages.error(request, lockbox.where_it_is(ring))
        return HttpResponseRedirect(back)
    form = MoveForm(ring, kind, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            event = lockbox.move(ring, kind, request.user, data.get('in_box', []), to=data.get('to'),
                                 shown=data.get('shown'))
        except ValueError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "%s %s." % (ring, event.get_kind_display().lower()))
            if event.missing.exists():
                messages.warning(request, "The President has been told what wasn't in the box.")
            return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "%s %s" % (VERBS[kind], ring), 'back_url': back,
        'sub': "With %s" % ring.holder if ring.holder else "In the box"})


@login_required
def key_remind(request, pk):
    """Set how long a ring may be out before its owner is reminded who has it: the owner's choice (A16)."""
    ring = get_object_or_404(KeyRing, pk=pk)
    if not lockbox.may_set_reminder(request.user, ring):
        raise PermissionDenied
    form = RemindForm(request.POST or None, instance=ring)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "Reminder for %s saved." % ring)
        return HttpResponseRedirect(reverse('access:keys'))
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Reminder for %s" % ring, 'back_url': reverse('access:keys')})
