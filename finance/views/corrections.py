"""
The pages for the two ways through a fixed rule that had none (see
:mod:`finance.corrections`): removing a Workday line imported by mistake,
and moving a funding request or a budget line to the other side with its
money. Each says what it would do, asks why, and records it.
"""
import reversion
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from finance.corrections import LineRemoval, SideMove, move_side, remove_workday_line, side_name
from finance.filters import filter_context
from finance.locks import locks_books
from finance.models import FRLineItem, FundingRequest, WorkdayTransaction, dollars


class ReasonForm(forms.Form):
    """ The one line both pages ask for. """
    reason = forms.CharField(
        max_length=500, label="Why",
        widget=forms.TextInput(attrs={'class': 'form-control'}),
        help_text="One line for whoever looks at this later. It goes on the Overrides report.",
        error_messages={'required': "Say why."})

    def clean_reason(self):
        reason = ' '.join(self.cleaned_data['reason'].split())
        if not reason:
            raise forms.ValidationError("Say why.")
        return reason


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
@locks_books
def remove_line(request, pk):
    """ Take a Workday line imported by mistake out of the ledger, with its entries. """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    plan = LineRemoval(txn, request.user)
    form = ReasonForm(request.POST or None)
    if request.method == 'POST' and not plan.blocked and form.is_valid():
        label = '%s, %s' % (txn.reference or txn.description, dollars(txn.net_amount))
        with reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Workday line %s removed: %s" % (label, form.cleaned_data['reason']))
            notes = remove_workday_line(txn, form.cleaned_data['reason'], request.user)
        messages.success(request, "Removed the Workday line %s. It is on the Overrides report. Importing "
                                  "an export that has it brings it back." % label)
        for note in notes:
            messages.warning(request, note)
        return HttpResponseRedirect(reverse('finance:ledger'))
    context = {'h2': "Remove this Workday line?", 'txn': txn, 'plan': plan, 'form': form}
    context.update(filter_context(request))
    return render(request, 'finance/remove_line.html', context)


@login_required
@permission_required(('finance.view_subledger', 'finance.view_fundingrequest'), raise_exception=True)
@locks_books
def move_to_other_side(request, pk, line_pk=None):
    """ Move a funding request, or a budget's line, to the other side with every entry on it. """
    funding = get_object_or_404(FundingRequest, pk=pk)
    record = get_object_or_404(FRLineItem, pk=line_pk, funding_request=funding) if line_pk else funding
    plan = SideMove(record, request.user)
    form = ReasonForm(request.POST or None)
    back = funding.get_absolute_url()
    if request.method == 'POST' and not plan.blocked and form.is_valid():
        with reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Moved to %s with its money: %s" % (side_name(plan.to),
                                                                      form.cleaned_data['reason']))
            done = move_side(record, form.cleaned_data['reason'], request.user)
        messages.success(request, "Moved %s to %s, with %s entr%s." % (
            done.name, side_name(done.to), len(done.entries), 'y' if len(done.entries) == 1 else 'ies'))
        if done.closed_years:
            messages.warning(request, "Some of it is in %s, which is closed: that year's figures on the "
                                      "Balances tab now differ from what was closed." % done.closed_year_names)
        return HttpResponseRedirect(back)
    context = {'h2': "Move to %s?" % side_name(plan.to), 'title_of': plan.name, 'plan': plan, 'form': form,
               'back': back, 'funding': funding}
    context.update(filter_context(request))
    return render(request, 'finance/move_side.html', context)
