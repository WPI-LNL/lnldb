"""Saying what a charge was for: the list of charges, and the page for one. For someone with ``analytics.edit_analytics`` and
``analytics.view_analytics``.

The rules place every charge without saving anything (``charges.py``). Saving here makes a ``ChargeChoice``, which no rule
changes, and *Let the rules decide* takes it back.
"""
import reversion
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.forms import inlineformset_factory
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from data.forms import LinesInlineFormSet
from data.since_opened import LineSinceOpened
from events.models import Rental
from finance.models import ZERO, dollars, money

from .charges import TABLES, Charge, Rules, bill_totals, load
from .charts import Choice, asked, visible
from .models import ChargeChoice, ChargeKind, ChargeSplit
from .views import bar

#: How many charges are on a page of the list.
PAGE = 50
SHOW = Choice('show', 'Show', (('unsure', 'Not placed or mixed'), ('all', 'Every charge'), ('person', 'Set by somebody')))


class ChoiceForm(LineSinceOpened, forms.ModelForm):
    """What one charge was for."""

    class Meta:
        model = ChargeChoice
        fields = ('kind', 'equipment', 'split_note')
        widgets = {'kind': forms.Select(attrs={'class': 'form-select'}),
                   'equipment': forms.Select(attrs={'class': 'form-select'}),
                   'split_note': forms.TextInput(attrs={'class': 'form-control'})}
        labels = {'kind': 'What it was for'}
        help_texts = {'split_note': "Only when the parts don't add up to the charge."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        kinds = self.fields['kind'].queryset = ChargeKind.objects.exclude(purpose=ChargeKind.Purpose.UNKNOWN)
        #: The kinds that are gear, as data-shown-for reads them: the only ones with an equipment type and parts.
        self.for_gear = 'kind:' + ','.join(str(kind.pk) for kind in kinds if kind.takes_equipment)
        self.fields['equipment'].widget.attrs['data-shown-for'] = self.for_gear

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get('kind')
        if kind is not None and not kind.takes_equipment:
            cleaned['equipment'], cleaned['split_note'] = None, ''
        elif kind is not None and cleaned.get('equipment') is None:
            self.add_error('equipment', 'Say what sort of gear it was.')
        return cleaned


Splits = inlineformset_factory(
    ChargeChoice, ChargeSplit, formset=LinesInlineFormSet, fields=('equipment', 'amount'),
    widgets={'equipment': forms.Select(attrs={'class': 'form-select'}),
             'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})})


@login_required
@permission_required(('analytics.view_analytics', 'analytics.edit_analytics'), raise_exception=True)
def charges(request):
    """The charges of the years asked for and what each was for, the largest first. It opens on the ones a person should
    look at (``Charge.unsure``)."""
    ask = asked(request)
    show = SHOW.of(ask)
    found = [charge for charge in load(ask.first_day, ask.today) if charge.pk is not None and (
        show == 'all' or (charge.unsure if show == 'unsure' else charge.chosen))]
    found.sort(key=lambda charge: (-abs(charge.amount), charge.day))
    page = Paginator(found, PAGE).get_page(request.GET.get('page'))
    seen = visible(request.user, {charge.event_pk for charge in page} - {None})
    for charge in page:
        charge.event_id = charge.event_pk if charge.event_pk in seen else None  # what projection_marks reads
    return render(request, 'analytics/charges.html', {
        'page': page, 'count': len(found), 'seen': seen, 'selects': [SHOW.select(ask)],
        **bar(request, ask)})


def _about(source, row):
    """``(its name, what it comes to, its event or None)``. A percentage on a multi-bill is of what its events come to."""
    if source == 'rental':
        return row.name, money(row.totalcost), row.event
    if source == 'oneoff':
        return row.key_name, money(row.totalcost), row.event
    totals = bill_totals({row.multibilling_id}) if row.kind == row.PERCENT else {}
    return row.description, row.amounts(totals.get(row.multibilling_id, ZERO))[0], None


def _by_the_rules(source, name, amount, event):
    """What the rules make of a charge, to start its form on. Nothing is saved until a person saves it."""
    found = Charge(source, name, amount, event.event_name if event is not None else '',
                   by_gear=event is not None and event.kind.priced_by_gear)
    Rules().place(found)
    unknown = found.kind is None or found.kind.purpose == ChargeKind.Purpose.UNKNOWN
    return {'kind': None if unknown else found.kind.pk, 'equipment': found.equipment.pk if found.equipment else None}


def _parts_dont_add_up(splits, amount):
    """How far the parts typed in are from the charge, or 0 with none."""
    parts = [form.cleaned_data['amount'] for form in splits.forms
             if form.cleaned_data.get('amount') is not None and not form.cleaned_data.get('DELETE')]
    return amount - sum(parts, ZERO) if parts else ZERO


def _save(form, splits, user):
    """Save what a person said, and the parts if it is gear. Nothing else has parts, so any it had go. The parts sent are
    all there are: ones saved since the page was opened go too, or a form sent twice would have each part twice."""
    with reversion.create_revision():
        reversion.set_user(user)
        saved = form.save(commit=False)
        saved.chosen_by = user
        saved.save()
        if saved.kind.takes_equipment:
            splits.instance = saved
            splits.save()
            saved.splits.exclude(pk__in=[form.instance.pk for form in splits.forms if form.instance.pk]).delete()
        else:
            saved.splits.all().delete()
    return saved


def _back_to_the_rules(choice, user):
    """Take back what a person said about a charge, its parts too, so the rules place it again. Nothing to do when
    nobody said anything."""
    if choice is not None:
        with reversion.create_revision():
            reversion.set_user(user)
            choice.delete()


@login_required
@permission_required(('analytics.view_analytics', 'analytics.edit_analytics'), raise_exception=True)
def charge(request, source, pk):
    """Say what one charge was for, and split a mixed one into its sorts of gear. Parts that don't add up save only with a
    reason, and what is left over stays under the charge's own type. Only gear has parts. The address keeps the list's
    filters, so saving goes back to the same list."""
    if source not in TABLES:
        raise Http404
    row = get_object_or_404(TABLES[source], pk=pk)
    name, amount, event = _about(source, row)
    choice = ChargeChoice.objects.filter(**{source: row}).first()
    back = reverse('analytics:charges') + ('?' + request.GET.urlencode() if request.GET else '')
    if request.method == 'POST' and 'rules' in request.POST:
        _back_to_the_rules(choice, request.user)
        messages.success(request, '%s goes by the rules again.' % name)
        return HttpResponseRedirect(back)
    editing = choice or ChargeChoice(**{source: row})
    # A rental on a multi-bill is a rental to the rules.
    rules_source = 'rental' if getattr(row, 'kind', '') == 'rental' else source
    initial = None if choice else _by_the_rules(rules_source, name, amount, event)
    form = ChoiceForm(request.POST or None, instance=editing, initial=initial)
    splits = Splits(request.POST or None, instance=editing, prefix='parts')
    is_gear = form.is_valid() and form.cleaned_data['kind'].takes_equipment
    if request.method == 'POST' and form.is_valid() and (not is_gear or splits.is_valid()):
        gap = _parts_dont_add_up(splits, amount) if is_gear else ZERO
        if gap and not form.cleaned_data['split_note']:
            form.add_error('split_note', "The parts come to %s %s than the charge. Fix them, or say why." % (
                dollars(abs(gap)), 'less' if gap > 0 else 'more'))
        else:
            saved = _save(form, splits, request.user)
            messages.success(request, '%s is saved as %s.' % (name, saved.equipment or saved.kind))
            return HttpResponseRedirect(back)
    return render(request, 'analytics/charge.html', {
        'form': form, 'splits': splits, 'back': back, 'name': name, 'amount': amount, 'choice': choice,
        'event': event if event is not None and event.pk in visible(request.user, {event.pk}) else None})


def keep_on_copy(sender, original, copy, **kwargs):
    """Give a copied charge what a person said about the original, its parts too."""
    column = 'rental' if sender is Rental else 'oneoff'
    kept = ChargeChoice.objects.filter(**{column: original}).prefetch_related('splits').first()
    if kept is None:
        return
    new = ChargeChoice.objects.create(kind=kept.kind, equipment=kept.equipment, split_note=kept.split_note,
                                      chosen_by=kept.chosen_by, **{column: copy})
    ChargeSplit.objects.bulk_create(ChargeSplit(choice=new, equipment=part.equipment, amount=part.amount)
                                    for part in kept.splits.all())
