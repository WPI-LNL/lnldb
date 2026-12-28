"""
Balance checkpoints, fund transfers, opening balances and closing a year.
"""
import datetime

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.formats import date_format

from finance.checks import check_form
from finance.forms.fields import finance_form_helper
from finance.models import (ZERO, BalanceCheckpoint, FundSource, FundTransfer, PartitionCode, dollars,
                            fiscal_year_bounds, money)


def _money_field(label, help_text='', required=False, **kwargs):
    """ A two-decimal amount box, styled like the rest of the finance forms. """
    return forms.DecimalField(
        label=label, help_text=help_text, required=required, max_digits=12,
        decimal_places=2, widget=forms.NumberInput(attrs={'step': '0.01',
                                                          'class': 'form-control'}),
        **kwargs)


class BalanceCheckpointForm(forms.ModelForm):
    """ Write down what Workday says one account holds on one day. """

    class Meta:
        model = BalanceCheckpoint
        fields = ('account', 'as_of', 'balance', 'note')
        widgets = {'as_of': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        """ Default to today: the figure a Treasurer usually has open is today's. """
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields['as_of'].initial = timezone.localdate()
        self.fields['account'].queryset = PartitionCode.objects.order_by('code')
        self.helper = finance_form_helper()


class FundTransferForm(forms.ModelForm):
    """
    Move money between two funds inside one account.

    Only the ordinary kind is made here. Opening splits and year-end transfers
    are written by their own pages, which know what they are replacing.
    """

    class Meta:
        model = FundTransfer
        fields = ('account', 'date', 'from_fund', 'to_fund', 'amount', 'description')
        widgets = {'date': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        """ Offer only funds still in use. """
        self.books_start = kwargs.pop('books_start', None)
        super().__init__(*args, **kwargs)
        funds = FundSource.objects.active()
        self.fields['from_fund'].queryset = funds
        self.fields['to_fund'].queryset = funds
        self.fields['account'].queryset = PartitionCode.objects.order_by('code')
        self.helper = finance_form_helper()

    def clean_date(self):
        """
        Refuse a date before the books start.

        Nothing before that day is counted, so a transfer dated earlier would
        silently do nothing. What each fund held on the first day is the
        opening split, which has a page of its own.
        """
        date = self.cleaned_data['date']
        if self.books_start and date < self.books_start:
            raise ValidationError(
                "The books start on %s, and nothing before that counts. To say what each "
                "fund held on that day, use Opening balances instead."
                % date_format(self.books_start, 'M j, Y'))
        return date

    def clean(self):
        """
        Check a fund held in another account, unless it has money in this one (finance.checks: it can be saved past).

        The transfer moves money inside the account it names. A fund held in
        another account has nothing here to move: the transfer would give the
        other fund a row on this account and leave its real balance untouched,
        and the money would appear out of nowhere. The exception is a fund this
        account's own lines were charged to (a funding request paid out of
        315-AG, say) whose row here the year-end close squares the same way.
        """
        cleaned = super().clean()
        account = cleaned.get('account')
        if account is None:
            return cleaned
        elsewhere = [(name, cleaned[name]) for name in ('from_fund', 'to_fund')
                     if cleaned.get(name) is not None
                     and cleaned[name].account_id not in (None, account.pk)]
        if not elsewhere:
            return cleaned
        from finance.balances import Books

        here, _, _ = Books().positions(account.code, cleaned.get('date') or timezone.localdate())
        for name, fund in elsewhere:
            if fund.pk not in here:
                check_form(self, name, 'transfer-fund-elsewhere',
                           "%s is held in %s, and nothing in %s is charged to it, so it normally has "
                           "nothing here to move. A transfer is normally between funds held in %s, or "
                           "recorded on %s."
                           % (fund, fund.account.code, account.code, account.code, fund.account.code),
                           fingerprint='%s|%s' % (account.pk, fund.pk))
        return cleaned


class OpeningBalancesForm(forms.Form):
    """
    What each account held the night before the books started, and how it split.

    One amount per account, which is a Workday balance, and one per fund held
    in that account other than its own money. The own fund is never asked for:
    it is whatever the others leave, which is what makes the split add up to
    Workday's figure whatever is typed.
    """

    def __init__(self, *args, **kwargs):
        """ One section per account that has money of its own to split. """
        self.books_start = kwargs.pop('books_start')
        accounts = kwargs.pop('accounts')
        super().__init__(*args, **kwargs)
        night_before = self.books_start - datetime.timedelta(days=1)
        self.sections = []
        for account, own, funds, cash, existing in accounts:
            cash_name = 'cash_%s' % account.pk
            self.fields[cash_name] = _money_field(
                "Workday balance at the end of %s" % date_format(night_before, 'M j, Y'),
                help_text='Leave blank if you only have a later balance: enter that as a Workday balance and this is '
                          'worked out from it.',
                initial=cash)
            names = []
            for fund in funds:
                name = 'fund_%s_%s' % (account.pk, fund.pk)
                self.fields[name] = _money_field(
                    fund.name, initial=existing.get(fund.pk) or None,
                    help_text=("Negative for spending SGA had not reimbursed yet."
                               if fund.is_reimbursed else ''))
                names.append((fund, name))
            # Bound fields for the template, names for section_values().
            self.sections.append({'account': account, 'own': own, 'cash_name': cash_name,
                                  'cash': self[cash_name], 'fund_names': names,
                                  'funds': [(fund, self[name]) for fund, name in names]})

    def section_values(self):
        """ ``[(account, own fund, cash or None, {fund: amount})]`` once valid. """
        out = []
        for section in self.sections:
            amounts = {fund: money(self.cleaned_data.get(name))
                       for fund, name in section['fund_names']}
            out.append((section['account'], section['own'],
                        self.cleaned_data.get(section['cash_name']), amounts))
        return out


class YearCloseForm(forms.Form):
    """
    The few answers closing a year needs from a person.

    Each account's Workday balance on June 30, so the close can say whether the
    ledger agrees with the bank; whether to cover each budget overspend from
    the account's own money; and how much of each unpaid reimbursement, if any,
    to give up on.
    """
    notes = forms.CharField(
        required=False, label="Notes",
        widget=forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        help_text="Anything the next Treasurer should know about this year.")

    def __init__(self, *args, **kwargs):
        """ Build one question per account, and one per balance that needs an answer. """
        self.year = kwargs.pop('year')
        self.proposals = kwargs.pop('proposals')
        super().__init__(*args, **kwargs)
        year_end = fiscal_year_bounds(self.year.fiscal_year)[1]
        self.workday_fields = []
        for account in self.year.accounts:
            name = 'workday_%s' % account.account.pk
            existing = next((row.checkpoint.balance for row in account.checkpoints
                             if row.checkpoint.as_of == year_end), None)
            self.fields[name] = _money_field(
                "%s on %s" % (account.code, date_format(year_end, 'M j, Y')), initial=existing,
                help_text="Type Workday's balance here. Optional, but it's the only check that no line is missing.")
            self.workday_fields.append((account, name))

        for proposal in self.proposals:
            key = '%s_%s' % (proposal['account'].account.pk, proposal['row'].fund.pk)
            if proposal['kind'] == 'cover':
                proposal['field'] = 'cover_%s' % key
                self.fields[proposal['field']] = forms.BooleanField(
                    required=False, initial=True,
                    label="Cover the %s overspend from %s" % (
                        dollars(proposal['amount']), proposal['account'].own_fund))
            else:
                proposal['field'] = 'write_off_%s' % key
                self.fields[proposal['field']] = _money_field(
                    "Write off", min_value=ZERO, max_value=money(proposal['amount']),
                    help_text="Only what SGA will not pay. The rest carries forward, still "
                              "owed to LNL.")
            proposal['bound_field'] = self[proposal['field']]

    @property
    def workday_rows(self):
        """ ``[(account statement, bound field)]`` for the template. """
        return [(account, self[name]) for account, name in self.workday_fields]

    def workday_balances(self):
        """ ``[(account statement, balance)]`` for each balance typed in. """
        return [(account, self.cleaned_data.get(name)) for account, name in self.workday_fields
                if self.cleaned_data.get(name) is not None]

    def transfers(self):
        """ ``[(account statement, fund, amount, description)]`` the close should make. """
        short_year = str(self.year.fiscal_year)[-2:]
        out = []
        for proposal in self.proposals:
            account, row = proposal['account'], proposal['row']
            if proposal['kind'] == 'cover':
                if self.cleaned_data.get(proposal['field']):
                    out.append((account, row.fund, money(proposal['amount']),
                                "FY%s %s overspend covered from %s"
                                % (short_year, row.fund, account.own_fund)))
            else:
                amount = money(self.cleaned_data.get(proposal['field']))
                if amount > 0:
                    out.append((account, row.fund, amount,
                                "FY%s %s that SGA will not reimburse, written off to %s"
                                % (short_year, row.fund, account.own_fund)))
        return out
