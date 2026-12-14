"""
Event analytics' editing pages: client types, charge lines and their splits, the rules, the equipment types, leaving an
event out, and the "to check" list. All of them need ``analytics.edit_analytics``.

Whatever a person saves here is theirs: a client's type is marked set by hand, a charge line's classification ``hand``,
and no rule, command or load changes either again. Who saved what is in each row's history (django-reversion) and in
``updated_by`` where the row has one.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from analytics import quality
from analytics.classify import ZERO, Rules, ensure_classified, line_for_stored, stored_lines
from analytics.facts import counted
from analytics.forms import (EquipmentFormSet, ExclusionForm, LineForm, RuleForm, SplitFormSet, SplitNoteForm)
from analytics.models import ChargeClassification, ChargeKind, ClassificationRule, EquipmentType, EventExclusion
from analytics.views import HELP_PATH, analytics_options, figures_for
from events.models import BaseEvent, ClientType, EventArbitrary, Organization, Rental
from finance.models import TYPE_SOURCE_WORDS, MultiBillingCharge, org_client_type

EDIT = 'analytics.edit_analytics'
SOURCES = {ChargeClassification.RENTAL: Rental, ChargeClassification.ONEOFF: EventArbitrary,
           ChargeClassification.MULTIBILL: MultiBillingCharge}


def _back(request, fallback):
    target = request.POST.get('next') or request.GET.get('next') or ''
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return HttpResponseRedirect(target)
    return HttpResponseRedirect(fallback)


def _context(request, **values):
    values.setdefault('HELP_PATH', HELP_PATH)
    values.setdefault('query', request.GET.urlencode())
    return values


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------

CLIENT_VIEWS = (('', 'Every client'), ('unknown', 'Not classified'), ('loaded', 'Loaded, not looked at'),
                ('disagree', 'Type disagrees with the fund'))


@login_required
@permission_required(EDIT, raise_exception=True)
def clients(request):
    """Every client that paid for a counted event in the years, with its type and where that came from. Several can be
    changed at once; a loaded type can be marked as right."""
    options = analytics_options(request)
    facts, _ = figures_for(request, options)
    years = set(options.years)
    events, orgs = {}, {}
    for fact in counted(facts, options.include_not_confirmed):
        if fact.fiscal_year in years and fact.client is not None:
            orgs[fact.client.pk] = fact.client
            events[fact.client.pk] = events.get(fact.client.pk, 0) + 1
    types = list(ClientType.objects.filter(active=True))
    if request.method == 'POST':
        changed = _save_client_types(request, orgs, {str(t.pk): t for t in ClientType.objects.all()})
        messages.success(request, 'Saved %s client type%s.' % (changed, '' if changed == 1 else 's'))
        return HttpResponseRedirect(request.get_full_path())
    show = request.GET.get('show', '')
    rows = []
    for org in sorted(orgs.values(), key=lambda o: (-events[o.pk], o.name)):
        answer = org_client_type(org)
        if show == 'unknown' and answer.type is not None:
            continue
        if show == 'loaded' and org.client_type_source != Organization.TYPE_LOADED:
            continue
        if show == 'disagree' and not quality.disagrees_with_fund(org):
            continue
        rows.append({'org': org, 'events': events[org.pk], 'answer': answer,
                     'source': TYPE_SOURCE_WORDS[answer.source], 'loaded': org.client_type_source == 'loaded'})
    return render(request, 'analytics/clients.html', _context(
        request, rows=rows, types=types, show=show, views=CLIENT_VIEWS, options=options))


def _save_client_types(request, orgs, types):
    changed = 0
    with transaction.atomic():
        for pk, org in orgs.items():
            field = 'type-%s' % pk
            if field not in request.POST:
                continue
            chosen = types.get(request.POST[field])
            looked_at = request.POST.get('right-%s' % pk) == '1'
            if chosen != org.client_type or (looked_at and chosen is not None
                                             and org.client_type_source != Organization.TYPE_SET_BY_HAND):
                org.set_client_type(chosen)
                changed += 1
    return changed


# ---------------------------------------------------------------------------
# Charge lines
# ---------------------------------------------------------------------------

REVIEW_VIEWS = (('', 'Everything to look at'), ('auto', 'Decided by a rule'), ('mixed', 'Mixed, not split'),
                ('other', 'Still Other'), ('vendor', 'Hired in, no vendor'))


def _wants_review(line, show):
    if line.row is None or line.kind is None:
        return False
    mixed = line.equipment_type is not None and line.equipment_type.purpose == EquipmentType.MIXED and not line.splits
    other = line.kind.purpose == ChargeKind.FALLBACK or (
        line.equipment_type is not None and line.equipment_type.purpose == EquipmentType.FALLBACK)
    auto = line.decided_by != ChargeClassification.HAND and not (line.classification and line.classification.reviewed)
    no_vendor = line.kind.purpose == ChargeKind.RENTED_IN and line.vendor is None
    return {'auto': auto, 'mixed': mixed, 'other': other, 'vendor': no_vendor}.get(show, auto or mixed or other)


@login_required
@permission_required(EDIT, raise_exception=True)
def review(request):
    """Charge lines to look at: decided by a rule and not looked at, mixed and not split, or still Other."""
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    show = request.GET.get('show', '')
    years = set(options.years)
    rows = []
    for line in lines:
        if line.fiscal_year not in years or not _wants_review(line, show):
            continue
        if line.fact is not None and options.visible is not None and line.fact.pk not in options.visible:
            continue
        prefix = '%s-%s' % (line.source, line.row.pk)
        rows.append({'line': line, 'form': LineForm(current=line, prefix=prefix, form_id='line-' + prefix),
                     'form_id': 'line-' + prefix,
                     'projection': line.fact is not None and line.fact.pk in options.projection})
    rows.sort(key=lambda row: (-row['line'].amount, row['line'].item))
    return render(request, 'analytics/review.html', _context(
        request, rows=rows, show=show, views=REVIEW_VIEWS, options=options))


def _unchanged(form, stored):
    """Whether the boxes say what the stored classification already does."""
    data = form.cleaned_data
    return (data['kind'], data['equipment_type'], data['vendor']) == (
        stored.kind, stored.equipment_type, stored.vendor)


def _stored(source, pk):
    model = SOURCES.get(source)
    if model is None:
        raise Http404
    return get_object_or_404(model, pk=pk)


def _classification_of(row, source):
    """The line's stored classification, made from the rules' answer if it has none yet."""
    stored = ChargeClassification.objects.filter(**{source: row}).first()
    if stored is None:
        ensure_classified([line_for_stored(row)])
        stored = ChargeClassification.objects.filter(**{source: row}).first()
    if stored is None:
        raise Http404
    return stored


@login_required
@permission_required(EDIT, raise_exception=True)
@require_POST
def charge_edit(request, source, pk):
    """Save one line's kind, equipment type and vendor, or accept the rule's answer as it is.

    The review page has one button for both: *Accept* with the boxes as they were accepts the rule's answer, and with
    any box changed saves the person's choice, whatever the button was called when it was pressed."""
    row = _stored(source, pk)
    stored = _classification_of(row, source)
    form = LineForm(request.POST, prefix='%s-%s' % (source, pk))
    if request.POST.get('action') == 'accept' and (not form.is_valid() or _unchanged(form, stored)):
        stored.reviewed, stored.updated_by = True, request.user
        stored.save()
        messages.success(request, 'Accepted "%s" as %s.' % (line_for_stored(row).item, stored.kind))
        return _back(request, reverse('analytics:review'))
    if form.is_valid():
        stored.kind, stored.equipment_type = form.cleaned_data['kind'], form.cleaned_data['equipment_type']
        stored.vendor = form.cleaned_data['vendor']
        stored.source, stored.updated_by = ChargeClassification.HAND, request.user
        stored.save()
        messages.success(request, 'Saved "%s".' % line_for_stored(row).item)
    else:
        messages.error(request, 'Pick a kind for the line.')
    return _back(request, reverse('analytics:review'))


@login_required
@permission_required(EDIT, raise_exception=True)
def split(request, source, pk):
    """Split one line across equipment types. Splits that don't add up to the line save only with a reason."""
    row = _stored(source, pk)
    stored = _classification_of(row, source)
    line = line_for_stored(row)
    if request.method == 'POST':
        formset = SplitFormSet(request.POST, instance=stored)
        note = SplitNoteForm(request.POST)
        if formset.is_valid() and note.is_valid():
            kept = [form.cleaned_data for form in formset.forms
                    if form.cleaned_data and not form.cleaned_data.get('DELETE')]
            gap = line.amount - sum((data['amount'] for data in kept), ZERO) if kept else None
            reason = note.cleaned_data['split_note'].strip()
            if gap and not reason:
                note.add_error('split_note', "The splits come to %s, not %s. Say why to save them anyway."
                               % (line.amount - gap, line.amount))
            else:
                with transaction.atomic():
                    formset.save()
                    stored.split_note = reason if gap else ''
                    stored.source, stored.updated_by = ChargeClassification.HAND, request.user
                    stored.save()
                messages.success(request, 'Saved the split of "%s".' % line.item)
                return _back(request, reverse('analytics:review'))
    else:
        formset = SplitFormSet(instance=stored)
        note = SplitNoteForm(initial={'split_note': stored.split_note})
    return render(request, 'analytics/split.html', _context(
        request, line=line, stored=stored, formset=formset, note=note, next=request.GET.get('next', '')))


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

@login_required
@permission_required(EDIT, raise_exception=True)
def rules(request):
    """Every rule, in the order they are read."""
    return render(request, 'analytics/rules.html', _context(
        request, rules=ClassificationRule.objects.select_related('kind', 'equipment_type', 'event_kind')))


@login_required
@permission_required(EDIT, raise_exception=True)
def rule_edit(request, pk=None):
    """Add or change a rule. *Preview* shows which lines it would change, and saves nothing; saving runs the rules
    again on every line a rule decided, never on one a person set."""
    rule = get_object_or_404(ClassificationRule, pk=pk) if pk else None
    preview = None
    if request.method == 'POST':
        form = RuleForm(request.POST, instance=rule)
        if form.is_valid():
            if request.POST.get('action') == 'preview':
                preview = _preview(form)
            else:
                with transaction.atomic():
                    saved = form.save()
                    changed = ensure_classified(stored_lines(everything=True), Rules())
                messages.success(request, 'Saved the rule. %s line%s changed.' % (
                    len(changed), '' if len(changed) == 1 else 's'))
                return HttpResponseRedirect(reverse('analytics:rule-edit', args=[saved.pk]))
    else:
        form = RuleForm(instance=rule)
    return render(request, 'analytics/rule_form.html', _context(request, form=form, rule=rule, preview=preview))


def _preview(form):
    """What saving the rule would change: ``[(line, before, after)]``, worked out and thrown away."""
    with transaction.atomic():
        form.save()
        changed = ensure_classified(stored_lines(everything=True), Rules(), dry_run=True)
        transaction.set_rollback(True)
    return changed


@login_required
@permission_required(EDIT, raise_exception=True)
@require_POST
def rule_switch(request, pk):
    """Switch a rule off, or on again, and run the rules again."""
    rule = get_object_or_404(ClassificationRule, pk=pk)
    with transaction.atomic():
        rule.active = not rule.active
        rule.save()
        changed = ensure_classified(stored_lines(everything=True), Rules())
    messages.success(request, 'Switched the rule %s. %s line%s changed.' % (
        'on' if rule.active else 'off', len(changed), '' if len(changed) == 1 else 's'))
    return HttpResponseRedirect(reverse('analytics:rules'))


# ---------------------------------------------------------------------------
# Equipment types
# ---------------------------------------------------------------------------

@login_required
@permission_required(EDIT, raise_exception=True)
def equipment(request):
    """What buying each sort of gear would take: price, upkeep and the share of hiring it would replace."""
    queryset = EquipmentType.objects.exclude(purpose__in=(EquipmentType.MIXED, EquipmentType.FALLBACK))
    if request.method == 'POST':
        formset = EquipmentFormSet(request.POST, queryset=queryset)
        if formset.is_valid():
            formset.save()
            messages.success(request, 'Saved.')
            return HttpResponseRedirect(reverse('analytics:equipment'))
    else:
        formset = EquipmentFormSet(queryset=queryset)
    return render(request, 'analytics/equipment.html', _context(request, formset=formset))


# ---------------------------------------------------------------------------
# Leaving an event out
# ---------------------------------------------------------------------------

@login_required
@permission_required(EDIT, raise_exception=True)
@require_POST
def exclude(request, pk):
    """Leave an event out of analytics with a reason, or put it back."""
    event = get_object_or_404(BaseEvent, pk=pk)
    fallback = event.get_absolute_url()
    if request.POST.get('action') == 'put-back':
        EventExclusion.objects.filter(event=event).delete()
        messages.success(request, '%s counts in analytics again.' % event)
        return _back(request, fallback)
    form = ExclusionForm(request.POST)
    if form.is_valid():
        values = {'reason': form.cleaned_data['reason'], 'added_by': request.user}
        EventExclusion.objects.update_or_create(event=event, defaults=values)
        messages.success(request, '%s is left out of analytics.' % event)
    else:
        messages.error(request, 'Say why it is left out.')
    return _back(request, fallback)


# ---------------------------------------------------------------------------
# To check
# ---------------------------------------------------------------------------

@login_required
@permission_required(EDIT, raise_exception=True)
def to_check(request):
    """What makes the figures less trustworthy, each with where to fix it."""
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    items = quality.find(facts, lines, options)
    # What has something in it comes first; what is all clear is listed once at the end; and what is only to look
    # over by eye, not a problem, sits between.
    found = [item for item in items if item.count and item.countable]
    by_eye = [item for item in items if not item.countable and (item.count or item.fix_url)]
    clear = [item for item in items if not item.count and item.countable]
    return render(request, 'analytics/quality.html', _context(
        request, items=items, found=found, by_eye=by_eye, clear=clear, total=quality.count(items), options=options))
