"""Card access pages, under ``/db/members/access/``: who holds each level, adding and changing access, the bulk
requests to the Student Activities Office, temp IDs and cards, the readers each level opens, and the lockbox."""
import datetime

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Count, Q
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST
from django.urls import reverse

from data.views import serve_file
from helpers.revision import set_revision_comment

from . import bulk, lockbox, readers, reminders, tempids
from .forms import (AccessForm, DeclineForm, HandOverForm, MoveForm, RemindForm, ReportForm, TempCardForm,
                    TempIDForm)
from .models import (Access, AccessLevel, AccessRequest, BoxEvent, KeyRing, Reader, RequestLine, TempCard,
                     TempIDRequest, TempIDSettings, suggest_end)

#: How far ahead "Ending soon" looks.
SOON = datetime.timedelta(days=61)


@login_required
@permission_required('access.view_access', raise_exception=True)
def access_list(request):
    """Who holds each level. The Show switch: what is held now (the default), ``?show=soon`` what is held and ends in
    the next two months, to renew, ``?show=ended`` what ran out on its date or was taken away early. ``?level=<id>``
    narrows to one level."""
    show = request.GET.get('show') if request.GET.get('show') in ('soon', 'ended') else ''
    today = datetime.date.today()
    rows = Access.objects.select_related('person', 'level').prefetch_related('reasons')
    held = Q(status__in=Access.HOLDING) & (Q(ends__isnull=True) | Q(ends__gte=today))
    if show == 'soon':
        rows = rows.filter(held, ends__lte=today + SOON)
    elif show == 'ended':
        rows = rows.exclude(held).order_by('-ends', 'person__last_name')
    else:
        rows = rows.filter(held)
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
        added = _also_add(access) if what == 'Added' else None
    messages.success(request, "Saved %s." % access + (" Also added %s." % added if added else ''))
    return HttpResponseRedirect(reverse('access:list') + '?level=%d' % access.level_id)


def _also_add(access):
    """Add the level that ``access``'s level also adds (``AccessLevel.also_adds``), unless the person has it."""
    other = access.level.also_adds
    if other is None or Access.objects.filter(person=access.person, level=other).exists():
        return None
    reasons = [access.level.also_reason] if access.level.also_reason else list(access.reasons.all())
    extra = Access.objects.create(person=access.person, level=other, status=access.status,
                                  ends=suggest_end(reasons, access.person, datetime.date.today()) or access.ends)
    extra.reasons.set(reasons)
    return extra


@login_required
@permission_required('access.add_access', raise_exception=True)
def access_new(request):
    """Add someone to a level. With a level that also adds another, they get both."""
    form = AccessForm(request.POST or None, initial={'level': request.GET.get('level')})
    if request.method == 'POST' and form.is_valid():
        return _save(form, request, 'Added')
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Add access", 'back_url': reverse('access:list')})


@login_required
@permission_required('access.change_access', raise_exception=True)
def access_edit(request, pk):
    """Change someone's reasons, end date, status or note."""
    access = get_object_or_404(Access, pk=pk)
    form = AccessForm(request.POST or None, instance=access)
    if request.method == 'POST' and form.is_valid():
        return _save(form, request, 'Changed')
    return render(request, 'form_crispy.html', {'form': form, 'msg': str(access),
                                                'back_url': reverse('access:list')})


@login_required
@permission_required('access.view_reader', raise_exception=True)
def reader_list(request):
    """Each level's readers, by building."""
    levels = AccessLevel.objects.prefetch_related('readers')
    return render(request, 'access/readers.html', {'levels': levels,
                                                   'unused': Reader.objects.filter(levels__isnull=True)})


@login_required
@permission_required('access.change_reader', raise_exception=True)
def reader_upload(request):
    """Load the card access report (``readers.load``)."""
    form = ReportForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        try:
            saved, levels, skipped = readers.load(form.cleaned_data['report'])
        except readers.ReportError as error:
            form.add_error('report', str(error))
        else:
            messages.success(request, "Loaded %d reader%s on %d level%s." % (
                saved, '' if saved == 1 else 's', levels, '' if levels == 1 else 's'))
            for name, count in skipped.items():
                messages.info(request, "Skipped %d row%s for %s, which isn't a level here." % (
                    count, '' if count == 1 else 's', name))
            return HttpResponseRedirect(reverse('access:readers'))
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Upload the card access report",
                                                'back_url': reverse('access:readers')})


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
    """One request: its file, and each line to mark done or refused (with why) as WPI answers (``bulk.settle``)."""
    made = get_object_or_404(AccessRequest.objects.select_related('made_by'), pk=pk)
    lines = list(made.lines.select_related('access__person', 'access__level'))
    if request.method == 'POST':
        moved, left, missing = 0, [], []
        for line in lines:
            outcome = request.POST.get('outcome-%d' % line.pk)
            if line.outcome != RequestLine.WAITING or outcome not in (RequestLine.DONE, RequestLine.REFUSED):
                continue
            note = request.POST.get('note-%d' % line.pk, '').strip()[:200]
            if outcome == RequestLine.REFUSED and not note:
                missing.append(str(line.access.person))
                continue
            if bulk.settle(line, outcome, note):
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
        'made': made, 'lines': lines, 'waiting': any(line.outcome == RequestLine.WAITING for line in lines)})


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
    """Temp IDs: those waiting for approval and the crew chiefs of coming events with no temp ID (for those who
    approve), those approved and waiting to be put in, each marked new or an extension (for those who put them in), and
    the person's own."""
    if not _may_see_temp_ids(request.user):
        raise PermissionDenied
    level = TempIDSettings.load().level
    everything = TempIDRequest.objects.select_related('person', 'asked_by').prefetch_related('events')
    to_approve = to_put_in = to_hand_over = no_cover = None
    approved = everything.filter(status=TempIDRequest.APPROVED).order_by('starts')
    if request.user.has_perm('access.approve_tempidrequest'):
        to_approve = everything.filter(status=TempIDRequest.ASKED).order_by('starts')
        to_hand_over = approved.filter(physical=True)
        no_cover = [(position, office, reminders.ask_url(position.event, position.person))
                    for position, office in reminders.uncovered()]
    if request.user.has_perm('access.put_in_tempidrequest'):
        to_put_in = [(each, tempids.what_it_does(each, level))
                     for each in approved.filter(physical=False)]
    mine = everything.filter(Q(person=request.user) | Q(asked_by=request.user))[:20]
    return render(request, 'access/temp_ids.html', {
        'to_approve': to_approve, 'to_put_in': to_put_in, 'to_hand_over': to_hand_over, 'no_cover': no_cover,
        'mine': mine,
        'chiefs': [position for position, _, _ in no_cover or []],
        'set_up': level is not None, 'office': TempIDSettings.load().office,
        'may_ask': tempids.may_ask(request.user)})


@login_required
def temp_id_new(request):
    """Ask for a temp ID, for yourself; those who approve may ask for someone else (``?person=<id>`` picks whose
    events are offered). ``?event=<id>`` ticks one of them."""
    if not tempids.may_ask(request.user):
        raise PermissionDenied
    others = tempids.may_ask_for_others(request.user)
    person = request.user
    if others and (request.POST.get('person') or request.GET.get('person', '')).isdigit():
        person = get_object_or_404(get_user_model(), pk=request.POST.get('person') or request.GET['person'])
    initial = {'person': person.pk, 'events': [request.GET['event']] if request.GET.get('event', '').isdigit() else []}
    form = TempIDForm(request.POST or None, person=person, ask_for_others=others, initial=initial)
    if request.method == 'POST' and form.is_valid():
        made = form.save(commit=False)
        made.person = form.cleaned_data.get('person') or request.user
        made.asked_by = request.user
        made.physical = made.physical or tempids.needs_card(made.person)
        made.save()
        form.save_m2m()
        tempids.asked(made)
        messages.success(request, "Asked. Exec are told, and you'll hear when it is approved.")
        return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Ask for a temp ID", 'back_url': reverse('access:temp-ids'),
        'sub': "Your WPI ID added to LNL's loaner access for some dates, usually to crew chief events."})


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
        'may_approve': made.status == TempIDRequest.ASKED and request.user.has_perm('access.approve_tempidrequest'),
        'may_put_in': made.status == TempIDRequest.APPROVED and not made.physical and level is not None
        and request.user.has_perm('access.put_in_tempidrequest'),
        'may_hand_over': made.status == TempIDRequest.APPROVED and made.physical
        and request.user.has_perm('access.approve_tempidrequest'),
        'may_withdraw': made.status in TempIDRequest.OPEN and request.user in (made.person, made.asked_by)})


@login_required
@require_POST
def temp_id_step(request, pk, step):
    """Approve, put in or withdraw, each only from the status it follows."""
    made = _temp_id_for(request, pk)
    if step == 'approve' and made.status == TempIDRequest.ASKED and \
            request.user.has_perm('access.approve_tempidrequest'):
        tempids.approve(made, request.user)
        messages.success(request, "Approved. Whoever puts temp IDs in is told.")
    elif step == 'put-in' and made.status == TempIDRequest.APPROVED and not made.physical and \
            request.user.has_perm('access.put_in_tempidrequest'):
        if TempIDSettings.load().level is None:
            messages.error(request, "Set the temp ID level in the admin first (Access, Temp ID settings).")
        else:
            access = tempids.put_in(made, request.user)
            messages.success(request, "Marked put in. %s now has %s until %s." % (
                made.person, access.level, access.ends or 'it never ends'))
    elif step == 'withdraw' and made.status in TempIDRequest.OPEN and request.user in (made.person, made.asked_by):
        made.status = TempIDRequest.WITHDRAWN
        made.save()
        messages.success(request, "Withdrawn.")
    else:
        raise PermissionDenied
    return HttpResponseRedirect(made.get_absolute_url())


@login_required
@permission_required('access.approve_tempidrequest', raise_exception=True)
def temp_id_decline(request, pk):
    """Decline a request waiting for approval, saying why; the person is told."""
    made = _temp_id_for(request, pk)
    if made.status != TempIDRequest.ASKED:
        messages.error(request, "Only a request waiting for approval can be declined.")
        return HttpResponseRedirect(made.get_absolute_url())
    form = DeclineForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        tempids.decline(made, request.user, form.cleaned_data['because'])
        messages.success(request, "Declined. %s is told why." % made.person)
        return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Decline the temp ID for %s" % made.person,
                                                'back_url': made.get_absolute_url()})


@login_required
@permission_required('access.approve_tempidrequest', raise_exception=True)
def temp_id_hand_over(request, pk):
    """Hand a stored physical card over for an approved request that asked for one, which finishes it."""
    made = _temp_id_for(request, pk)
    if made.status != TempIDRequest.APPROVED or not made.physical:
        messages.error(request, "Only an approved request for a physical card can have one handed over.")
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
        'form': form, 'msg': "Hand a temp card to %s" % made.person, 'back_url': made.get_absolute_url(),
        'sub': "%s to %s" % (made.starts, made.ends)})


@login_required
@permission_required('access.view_tempcard', raise_exception=True)
def temp_cards(request):
    """The physical temp cards: where each is, who has it and until when, and its log. Officers mark them returned,
    lost or found, and add new ones."""
    form = TempCardForm(request.POST or None) if request.user.has_perm('access.add_tempcard') else None
    if request.method == 'POST' and form is not None and form.is_valid():
        form.save()
        messages.success(request, "Card %s added." % form.instance)
        return HttpResponseRedirect(reverse('access:temp-cards'))
    cards = TempCard.objects.select_related('holder').prefetch_related('log__by', 'log__holder')
    return render(request, 'access/temp_cards.html', {
        'cards': [(card, card.loan) for card in cards], 'form': form,
        'may_change': request.user.has_perm('access.change_tempcard')})


@login_required
@require_POST
@permission_required('access.change_tempcard', raise_exception=True)
def temp_card_change(request, pk, change):
    """Mark a card returned, lost or found."""
    card = get_object_or_404(TempCard, pk=pk)
    if not tempids.change_card(card, change, request.user):
        messages.error(request, "Card %s can't be marked %s from where it is." % (card, change))
    elif change == 'lost':
        messages.warning(request, "Card %s is marked lost. Email campus card access to have it deactivated." % card)
    elif change == 'found':
        messages.success(request, "Card %s is back in storage. Email campus card access to have it turned back on."
                         % card)
    else:
        messages.success(request, "Card %s is back in storage." % card)
    return HttpResponseRedirect(reverse('access:temp-cards'))


@login_required
@permission_required('access.use_keyring', raise_exception=True)
def keys(request):
    """The key rings: where each is, its keys and its reminder, with Check out, Check in and Hand off; and the lockbox
    log, narrowed to one ring with ``?ring=<id>`` or one person with ``?person=<id>``."""
    flagged = lockbox.flagged()
    rings = KeyRing.objects.select_related('officer', 'holder').prefetch_related('keys')
    log = BoxEvent.objects.select_related('ring', 'by', 'to').prefetch_related('missing')
    ring_id, person_id = request.GET.get('ring', ''), request.GET.get('person', '')
    if ring_id.isdigit():
        log = log.filter(ring=ring_id)
    if person_id.isdigit():
        log = log.filter(Q(by=person_id) | Q(to=person_id))
    return render(request, 'access/keys.html', {
        'rings': [(ring, ring in flagged, lockbox.may_set_reminder(request.user, ring)) for ring in rings],
        'log': log[:100], 'narrowed': ring_id.isdigit() or person_id.isdigit()})


@login_required
@permission_required('access.use_keyring', raise_exception=True)
def key_move(request, pk, kind):
    """Check a ring out, in or hand it off, ticking the rings in the box."""
    ring = get_object_or_404(KeyRing, pk=pk)
    back = reverse('access:keys')
    if not lockbox.allowed(ring, kind):
        messages.error(request, "Key ring %s is %s." % (ring, "in the box" if ring.holder is None else "out"))
        return HttpResponseRedirect(back)
    form = MoveForm(ring, kind, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            event = lockbox.move(ring, kind, request.user, data['in_box'], to=data.get('to'),
                                 seal_there=data.get('seal_there'))
        except ValueError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "Key ring %s %s." % (ring, event.get_kind_display().lower()))
            if event.missing.exists() or event.seal_there is False:
                messages.warning(request, "Exec have been told what wasn't in the box.")
            return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "%s key ring %s" % (lockbox.VERBS[kind], ring), 'back_url': back,
        'sub': "With %s" % ring.holder if ring.holder else "In the box"})


@login_required
def key_remind(request, pk):
    """Set how long a ring may be out before whoever has it is reminded: its officer's choice (A16)."""
    ring = get_object_or_404(KeyRing.objects.select_related('officer'), pk=pk)
    if not lockbox.may_set_reminder(request.user, ring):
        raise PermissionDenied
    form = RemindForm(request.POST or None, instance=ring)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, "Reminder for %s saved." % ring)
        return HttpResponseRedirect(reverse('access:keys'))
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Reminder for key ring %s" % ring, 'back_url': reverse('access:keys')})
