"""``helpers.admin.VersionAdmin``: putting back an old version in the admin changes that record and nothing else."""
import datetime
from decimal import Decimal

import reversion
from django.contrib.auth.models import Permission
from django.db.models.fields.files import FieldFile
from django.urls import reverse
from reversion.models import Version

from access.models import Access, AccessLevel, AccessRequest, KeyRing, RequestLine, TempCard, TempIDRequest
from analytics.models import ChargeKind
from data.tests.util import ViewTestCase
from events.models import ClientCategory
from events.tests.generators import Event2019Factory, OrgFactory
from finance.corrections import move_side
from finance.models import (BalanceCheckpoint, BudgetCategory, Encumbrance, FRLineItem, FiscalYearClose, FundingRequest,
                            FundSource, FundTransfer, MultiBilling, MultiBillingCharge, ParsedTransaction,
                            PartitionCode, ProjectTag, SpendCategory, SuggestionRule, WorkdayFund, WorkdayTransaction)

DAY = datetime.date(2026, 9, 15)


def saved(*rows):
    """The rows saved together, as one request saves them. Gives the first one's version."""
    with reversion.create_revision():
        for row in rows:
            row.save()
    return Version.objects.get_for_object(rows[0])[0]


class GoesBack(ViewTestCase):
    """Opens a version in the admin and presses Save, as the browser does."""

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def go_back(self, version, name='revision'):
        """What it said if it was refused, and nothing if it was saved."""
        opts = version._model._meta
        url = reverse('admin:%s_%s_%s' % (opts.app_label, opts.model_name, name),
                      args=[version.object_id, version.pk] if name == 'revision' else [version.pk])
        page = self.client.get(url)
        if page.status_code != 200:
            return self.said(url)
        data = {}
        sheets = [page.context['adminform'].form]
        for inline in page.context['inline_admin_formsets']:
            sheets += [inline.formset.management_form, *inline.formset.forms]
        for box in (box for sheet in sheets for box in sheet):
            shown, parts = box.field.prepare_value(box.value()), getattr(box.field.widget, 'widgets', None)
            for name, value in ((box.html_name + '_%d' % n, part) for n, part in enumerate(
                    box.field.widget.decompress(shown))) if parts else ((box.html_name, shown),):
                if value is True:
                    data[name] = 'on'
                elif value not in (None, '') and value is not False and not isinstance(value, FieldFile):
                    data[name] = [getattr(one, 'pk', one) for one in value] if isinstance(value, list) else value
        answer = self.client.post(url, data)
        if answer.status_code != 302:
            errors = [sheet.errors for sheet in [answer.context['adminform'].form]
                      + [form for inline in answer.context['inline_admin_formsets'] for form in inline.formset.forms]]
            return str([error for error in errors if error])
        return ''

    def said(self, url):
        return ' '.join(map(str, self.client.get(url, follow=True).context['messages']))


class UndoTests(GoesBack):
    def test_records_saved_with_it_stay_as_they_are(self):
        kind, other = ChargeKind.objects.create(name='Kites'), ChargeKind.objects.create(name='Lanterns')
        version = saved(kind, other)
        ChargeKind.objects.filter(pk=kind.pk).update(name='Box kites')
        ChargeKind.objects.filter(pk=other.pk).update(name='Paper lanterns')
        self.assertEqual(self.go_back(version), '')
        kind.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((kind.name, other.name), ('Kites', 'Paper lanterns'))
        entry = Version.objects.get_for_object(kind)[0].revision
        self.assertIn('Reverted to previous version', entry.get_comment())
        self.assertEqual([row.object for row in entry.version_set.all()], [kind])

    def test_what_is_read_only_stays(self):
        """Where a card or a ring is changes on its own page, which logs it."""
        for row in (TempCard.objects.create(label='T1'), KeyRing.objects.create(label='R1')):
            version = saved(row)
            type(row).objects.filter(pk=row.pk).update(holder=self.user, since=DAY, label='New')
            self.assertEqual(self.go_back(version), '')
            now = type(row).objects.get(pk=row.pk)
            self.assertEqual((now.holder, now.since, now.label), (self.user, DAY, row.label))

    def test_a_field_added_since_keeps_its_value(self):
        org = OrgFactory.create(name='Paper Lantern Society', user_in_charge=self.user, address='1 Road',
                                phone='5085550100', email='a@example.com', exec_email='a@example.com')
        org.associated_users.add(self.user)
        version = saved(org)
        version.serialized_data = version.serialized_data.replace('"category":', '"was_category":')
        version.save()
        was = org.category = ClientCategory.objects.exclude(pk=org.category_id).first()
        org.name = 'Renamed'
        org.save()
        self.assertEqual(self.go_back(version), '')
        org.refresh_from_db()
        self.assertEqual((org.name, org.category), ('Paper Lantern Society', was))

    def test_a_temp_id_request_does_not_bring_back_the_card(self):
        card = TempCard.objects.create(label='T2', state='out', holder=self.user)
        asked = TempIDRequest.objects.create(person=self.user, asked_by=self.user, starts=DAY, ends=DAY, status='done',
                                             card=card)
        version = saved(asked, card)
        TempCard.objects.filter(pk=card.pk).update(state='stored', holder=None)
        self.assertEqual(self.go_back(version), '')
        card.refresh_from_db()
        self.assertEqual(card.state, 'stored')

    def test_an_access_request_comes_back_with_its_lines(self):
        """The site writes a new request's lines after its first version, so that one holds none and takes none away."""
        made = AccessRequest.objects.create(made_by=self.user, file='access/x.xlsx')
        first = saved(made)
        lines = [RequestLine.objects.create(request=made, access=Access.objects.create(
            person=self.user, level=AccessLevel.objects.create(name=name, short_name=name)))
            for name in ('Loft', 'Booth', 'Shop')]
        version = saved(made)
        lines[0].delete()
        for asked, count in ((first, 2), (version, 3)):
            self.assertEqual(self.go_back(asked), '')
            self.assertEqual(made.lines.count(), count)
        made.delete()
        self.assertEqual(self.go_back(version, 'recover'), '')
        self.assertEqual(RequestLine.objects.filter(request=version.object_id).count(), 3)


class BooksUndoTests(GoesBack):
    def test_finances_lists_go_back(self):
        account = PartitionCode.objects.create(code='999-AG', notes='Kites')
        source = FundSource.objects.create(name='Kites', slug='kites', description='Kites')
        for row, name in ((account, 'notes'), (source, 'description'),
                          (WorkdayFund.objects.create(number=999, name='Kites'), 'name'),
                          (SuggestionRule.objects.create(match_field='memo', match_mode='word', pattern='Kites',
                                                         spend_category=SpendCategory.objects.first()), 'pattern')):
            with self.subTest(model=type(row).__name__):
                version = saved(row)
                type(row).objects.filter(pk=row.pk).update(**{name: 'Lanterns'})
                self.assertEqual(self.go_back(version), '')
                self.assertEqual(getattr(type(row).objects.get(pk=row.pk), name), 'Kites')

    def test_a_spend_category_goes_back_with_its_rules(self):
        kind = SpendCategory.objects.create(name='Kites', slug='kites')
        rule = SuggestionRule.objects.create(match_field='memo', match_mode='word', pattern='string',
                                             spend_category=kind)
        version = saved(kind)
        kind.delete()
        self.assertEqual(self.go_back(version, 'recover'), '')
        self.assertEqual(SpendCategory.objects.get(slug='kites').suggestion_rules.get().pattern, rule.pattern)

    def test_order_changed_in_the_list_is_in_the_history(self):
        fund = WorkdayFund.objects.get(number=220)
        listed = WorkdayFund.objects.all()
        data = {'form-TOTAL_FORMS': len(listed), 'form-INITIAL_FORMS': len(listed), '_save': 'Save'}
        for n, row in enumerate(listed):
            data.update({'form-%d-id' % n: row.pk, 'form-%d-sort_order' % n: 5 if row == fund else row.sort_order,
                         'form-%d-is_active' % n: 'on'})
        self.client.post(reverse('admin:finance_workdayfund_changelist'), data)
        self.assertEqual([v.field_dict['sort_order'] for v in Version.objects.get_for_object(fund)], [5])

    def test_a_multi_bill_goes_back_with_the_charges_its_total_is_of(self):
        bill = MultiBilling.objects.create(name='Kites', amount=20, date_billed=DAY, org=OrgFactory.create())
        bill.events.add(Event2019Factory.create())

        def charge(name):
            return MultiBillingCharge.objects.create(multibilling=bill, kind=MultiBillingCharge.ONE_OFF,
                                                     description=name, quantity=1, unit_price=20)
        kept = charge('String')
        version = saved(bill)
        charge('Reel')
        MultiBillingCharge.objects.filter(pk=kept.pk).update(unit_price=30)
        MultiBilling.objects.filter(pk=bill.pk).update(amount=50)
        self.assertEqual(self.go_back(version), '')
        bill.refresh_from_db()
        self.assertEqual((bill.amount, [(row.description, row.unit_price) for row in bill.charges.all()]),
                         (20, [('String', 20)]))

    def request_with_money(self, kind='request'):
        """A request, or a budget, with one line, and that line's version."""
        fr = FundingRequest.objects.create(name='FY27 Kites', kind=kind, fiscal_year=2027,
                                           reference='' if kind == 'budget' else 'F.27.1')
        line = FRLineItem.objects.create(funding_request=fr, name='String', amount_awarded=100, amount_requested=100,
                                         number='4521' if kind == 'budget' else '')
        return fr, line, saved(fr)

    def entry(self, amount, op=None, **more):
        """An entry, on a Workday line of its own if ``op`` names one."""
        if op:
            more['parent_transaction'] = WorkdayTransaction.objects.create(
                operational_transaction=op, accounting_date=DAY, net_amount=Decimal(amount), worktags_json={})
        line = more.get('fr_line_target')
        fund = (FundSource.objects.filter(draws_on=line.funding_request.kind).first() if line
                else FundSource.objects.get(slug='legacy'))
        return ParsedTransaction.objects.create(
            amount=Decimal(amount), effective_date=DAY, fund_source=fund,
            lnl_spend_category=SpendCategory.objects.get(slug='consumables'), **more)

    def test_a_project_goes_back_in_a_sound_tree(self):
        ours, theirs = ProjectTag.objects.create(name='Kites'), ProjectTag.objects.create(name='Lanterns')
        tag = ProjectTag.objects.create(name='String', parent=ours)
        version = saved(ProjectTag.objects.get(pk=tag.pk))
        ProjectTag.objects.get(pk=tag.pk).move_to(ProjectTag.objects.get(pk=theirs.pk))
        ProjectTag.objects.create(name='Aprons')
        for way in ('revision', 'recover'):
            self.assertEqual(self.go_back(version, way), '')
            self.assertEqual([list(ProjectTag.objects.get(pk=one.pk).get_descendants()) for one in (ours, theirs)],
                             [[tag], []])
            ProjectTag.objects.get(pk=tag.pk).delete()

    def test_a_project_does_not_go_under_one_that_is_under_it_now(self):
        ours = ProjectTag.objects.create(name='Kites')
        tag = ProjectTag.objects.create(name='String', parent=ours)
        version = saved(ProjectTag.objects.get(pk=tag.pk))
        ProjectTag.objects.get(pk=tag.pk).move_to(None)
        ProjectTag.objects.get(pk=ours.pk).move_to(ProjectTag.objects.get(pk=tag.pk))
        self.assertIn('is under it now', self.go_back(version))
        self.assertEqual(ProjectTag.objects.get(pk=tag.pk).parent, None)

    def test_a_request_goes_back_with_the_lines_it_had(self):
        fr, line, _ = self.request_with_money('budget')
        line.category = BudgetCategory.objects.create(funding_request=fr, name='Rope')
        saved(line)
        version = saved(fr)
        older = Version.objects.get_for_object(line)[0]
        older.serialized_data = older.serialized_data.replace('"undergraduates"', '"was_undergraduates"')
        older.save()
        line.category.delete()
        FRLineItem.objects.filter(pk=line.pk).update(name='Twine', undergraduates=12)
        new = FRLineItem.objects.create(funding_request=fr, name='Reel', number='4522')
        self.assertEqual(self.go_back(version), '')
        line = fr.line_items.get()
        self.assertEqual((line.name, line.category.name, line.undergraduates), ('String', 'Rope', 12))
        self.assertFalse(FRLineItem.objects.filter(pk=new.pk).exists())

    def test_a_line_added_since_with_money_on_it_stops_a_request(self):
        fr, line, version = self.request_with_money()
        self.entry('-60', 'A', status='settled',
                   fr_line_target=FRLineItem.objects.create(funding_request=fr, name='Reel', amount_awarded=100))
        self.assertIn("can't be opened. Money is charged to a line added since", self.go_back(version))
        self.assertEqual(fr.line_items.count(), 2)

    def test_a_request_and_a_budget_line_keep_the_side_their_money_took(self):
        for kind in ('request', 'budget'):
            fr, line, version = self.request_with_money(kind)
            entry = self.entry('-60', kind, status='settled', fr_line_target=line)
            move_side(fr if kind == 'request' else FRLineItem.objects.get(pk=line.pk), 'It was for films', self.user)
            self.assertIn('its side has changed since', self.go_back(version))
            entry.refresh_from_db()
            self.assertEqual((entry.is_projection, entry.fr_line_target.side_is_projection), (True, True))

    def test_an_entry_whose_money_changed_since_goes_back_with_a_warning(self):
        header = Encumbrance.objects.create(description='Kites')
        entry = self.entry('-100', encumbrance=header, description='Kites')
        version = saved(entry)
        entry.description = 'Box kites'
        entry.save()
        self.assertEqual(self.go_back(version), '')
        self.entry('-60', 'B', status='settled', encumbrance=header)
        ParsedTransaction.objects.filter(pk=entry.pk).update(amount=-40)
        url = reverse('admin:finance_parsedtransaction_revision', args=[entry.pk, version.pk])
        self.assertContains(self.client.get(url), 'put them right by hand', count=1)
        entry.refresh_from_db()
        self.assertEqual(entry.amount, -40)  # looking changes nothing
        self.assertEqual(self.go_back(version), '')
        self.assertIn('put them right by hand', self.said(reverse('admin:index')))
        entry.refresh_from_db()
        self.assertEqual(entry.amount, -100)
        # The rest of the encumbrance is as it was, which is what the warning is about.
        self.assertEqual(sum(line.amount for line in header.lines.all()), Decimal('-160'))

    def test_an_entry_goes_back_only_to_what_the_form_takes(self):
        entry = self.entry('-100', 'A', status='settled')
        version = saved(entry)
        ParsedTransaction.objects.filter(pk=entry.pk).update(amount=-40)
        ParsedTransaction.objects.create(
            parent_transaction=entry.parent_transaction, amount=-60, status='settled', description='The rest',
            fund_source=entry.fund_source, lnl_spend_category=entry.lnl_spend_category, effective_date=DAY)
        self.assertNotEqual(self.go_back(version), '')
        entry.refresh_from_db()
        self.assertEqual(entry.amount, -40)

    def test_a_receipt_stays_for_someone_who_may_not_see_receipts(self):
        entry = self.entry('-100', description='Kites', receipt_file='finance/receipts/old.pdf')
        version = saved(entry)
        ParsedTransaction.objects.filter(pk=entry.pk).update(description='Rope', receipt_file='finance/receipts/new.pdf')
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=[
            'change_parsedtransaction', 'view_hidden_event', 'event_view_sensitive', 'view_event_billing']))
        self.assertEqual(self.go_back(version), '')
        entry = ParsedTransaction.objects.get(pk=entry.pk)
        self.assertEqual((entry.description, entry.receipt_file.name), ('Kites', 'finance/receipts/new.pdf'))

    def test_recovering_a_year_end_transfer_does_not_close_the_year_again(self):
        own, other = FundSource.objects.all()[:2]
        close = FiscalYearClose(fiscal_year=2019)
        with reversion.create_revision():
            close.save()
            made = FundTransfer.objects.create(account=PartitionCode.objects.first(), date=DAY, amount=10, from_fund=own,
                                               to_fund=other, kind='year_end', description='Close',
                                               fiscal_year_close=close)
        version = Version.objects.get_for_object(made)[0]
        close.delete()
        self.assertNotEqual(self.go_back(version, 'recover'), '')
        self.assertFalse(FiscalYearClose.objects.exists() or FundTransfer.objects.exists())

    def test_one_whose_place_is_taken_says_so(self):
        balance = BalanceCheckpoint(account=PartitionCode.objects.first(), as_of=DAY, balance=10)
        version = saved(balance)
        balance.delete()
        BalanceCheckpoint.objects.create(account=balance.account, as_of=DAY, balance=20)
        self.assertIn('It clashes with a record made since', self.go_back(version, 'recover'))
