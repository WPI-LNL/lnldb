"""
Two people with one page open (data.since_opened): an entry's own page, a split and an encumbrance. A save is held back
only when both changed the same box, and what the other person saved in the rest is kept.
"""
import datetime
from decimal import Decimal

from django.urls import reverse

from finance.models import FRLineItem, FundingRequest, ParsedTransaction, ProjectTag, TransactionStatus
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund

DAY = datetime.date(2025, 9, 1)


def sheet(*forms):
    """ What the browser sends for these forms, as the page drew them. """
    data = {}
    for form in forms:
        data[form.add_prefix('opened')] = form.opened_with
        for box in form:
            value = box.field.prepare_value(box.value())
            if value is True:
                data[box.html_name] = 'on'
            elif value not in (None, '', False):
                data[box.html_name] = str(value)
    return data


class TwoAtOnceTests(FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.tag = ProjectTag.objects.create(name='New rig')

    def entry(self, amount, **more):
        return ParsedTransaction.objects.create(
            amount=Decimal(amount), effective_date=DAY, description='Tape', fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), **more)

    def meanwhile(self, entry, **values):
        """ What someone else saves while the page is open. """
        ParsedTransaction.objects.filter(pk=entry.pk).update(**values)

    def test_an_entry(self):
        entry = self.entry('-60.00', parent_transaction=self.make_txn('OT-1', '-60.00'))
        url = reverse('finance:entry-detail', args=[entry.pk])

        def typed(**values):
            page = sheet(self.client.get(url).context['form'])
            return dict(page, **values)
        # Different boxes: both are kept, and nobody is stopped.
        data = typed(description='Spike tape')
        self.meanwhile(entry, project_tag=self.tag, lnl_spend_category=category('repairs'))
        self.assertEqual(self.client.post(url, data).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual((entry.description, entry.project_tag, entry.lnl_spend_category),
                         ('Spike tape', self.tag, category('repairs')))
        # The same box: held back, with both on the page, and saving again goes through.
        data = typed(description='Mine')
        self.meanwhile(entry, description='Theirs')
        page = self.client.post(url, data)
        self.assertEqual(page.status_code, 409)
        self.assertContains(page, 'This changed while you had the page open', status_code=409)
        self.assertContains(page, 'Description is now: Theirs', status_code=409)
        entry.refresh_from_db()
        self.assertEqual(entry.description, 'Theirs')
        again = sheet(page.context['form'])
        self.assertEqual(again['description'], 'Mine')
        self.assertEqual(self.client.post(url, again).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.description, 'Mine')

    def line(self, year, name='Truss'):
        request = FundingRequest.objects.create(name='FY%s %s' % (year, name), fiscal_year=year)
        return FRLineItem.objects.create(funding_request=request, name=name, amount_awarded=500, amount_requested=500)

    def test_an_entry_charged_to_another_year_saves_untouched(self):
        txn = self.make_txn('OT-4', '-60.00')
        held = encumbrance('Tape', DAY)
        old = {'fund_source': fund('sga_fr'), 'fr_line_target': self.line(2025), 'effective_date': DAY,
               'lnl_spend_category': category('consumables'), 'description': 'Tape', 'amount': Decimal('-60')}
        entry = ParsedTransaction.objects.create(parent_transaction=txn, **old)
        ParsedTransaction.objects.create(encumbrance=held, **old)
        for page, args in (('entry-detail', entry.pk), ('txn-detail', txn.pk), ('encumbrance-edit', held.pk)):
            with self.subTest(page):
                url = reverse('finance:' + page, args=[args])
                context = self.client.get(url).context
                formset = context.get('formset') or []
                data = sheet(*([context['form']] if page != 'txn-detail' else []), *formset)
                if formset:
                    data.update({box.html_name: box.value() for box in formset.management_form})
                self.assertEqual(self.client.post(url, data).status_code, 302)

    def test_the_request_box_goes_with_the_line(self):
        """ The box that finds a line isn't saved, so it follows whichever line is in the line's box. """
        first, mine, theirs = self.line(2026, 'Truss'), self.line(2025, 'Rope'), self.line(2025, 'Lamps')
        entry = self.entry('-60.00', parent_transaction=self.make_txn('OT-5', '-60.00'))
        self.meanwhile(entry, fund_source=fund('sga_fr'), fr_line_target=first)
        url = reverse('finance:entry-detail', args=[entry.pk])
        # Theirs is kept, with its own request and year.
        data = dict(sheet(self.client.get(url).context['form']), description='Reel')
        self.meanwhile(entry, fr_line_target=theirs)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual((entry.description, entry.fr_line_target), ('Reel', theirs))
        # Both chose a line: asked about, and mine still has its request and year when it is saved again.
        self.meanwhile(entry, fr_line_target=first)
        data = dict(sheet(self.client.get(url).context['form']), allow_cross_year_fr='on',
                    fr_line_target=str(mine.pk), fr_request=str(mine.funding_request_id))
        self.meanwhile(entry, fr_line_target=theirs)
        page = self.client.post(url, data)
        self.assertEqual(page.status_code, 409)
        self.assertContains(page, '<option value="%s" selected' % mine.pk, status_code=409)
        self.assertEqual(len(page.context['changed_since']), 1)  # the line, and not the boxes that find it
        self.assertEqual(self.client.post(url, sheet(page.context['form'])).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.fr_line_target, mine)

    def test_a_split_with_an_entry_gone_since(self):
        txn = self.make_txn('OT-6', '-100.00')
        gone = self.entry('-40.00', parent_transaction=txn)
        self.entry('-60.00', parent_transaction=txn)
        url = reverse('finance:txn-detail', args=[txn.pk])
        formset = self.client.get(url).context['formset']
        data = dict(sheet(*formset), **{box.html_name: box.value() for box in formset.management_form})
        gone.delete()
        self.assertContains(self.client.post(url, data), 'An entry here was removed since you opened the page.')

    def test_amounts_of_different_entries_still_have_to_add_up(self):
        txn = self.make_txn('OT-7', '-100.00')
        rows = [self.entry(amount, parent_transaction=txn) for amount in ('-50.00', '-30.00', '-20.00')]
        url = reverse('finance:txn-detail', args=[txn.pk])
        formset = self.client.get(url).context['formset']
        box = {form.instance.pk: form.add_prefix('amount') for form in formset}
        data = dict(sheet(*formset), **{each.html_name: each.value() for each in formset.management_form})
        data.update({box[rows[1].pk]: '40', box[rows[2].pk]: '10'})
        # Theirs is kept in the first, so what was right on this page comes to more than the line now.
        self.meanwhile(rows[0], amount=Decimal('-60.00'))
        self.assertContains(self.client.post(url, data), 'The entries add up to $110.00 but the line is $100.00')
        rows[1].refresh_from_db()
        self.assertEqual(rows[1].amount, Decimal('-30.00'))

    def test_a_split(self):
        txn = self.make_txn('OT-2', '-100.00')
        # Newest first on the page.
        two, one = self.entry('-60.00', parent_transaction=txn), self.entry('-40.00', parent_transaction=txn)
        url = reverse('finance:txn-detail', args=[txn.pk])
        formset = self.client.get(url).context['formset']
        data = dict(sheet(*formset.forms), **{box.html_name: box.value() for box in formset.management_form})
        data.update({'slices-0-description': 'Mine', 'slices-1-description': 'Reel'})
        self.meanwhile(one, description='Theirs')
        self.meanwhile(two, project_tag=self.tag)
        page = self.client.post(url, data)
        self.assertContains(page, 'Changed while you had the page open. It is now: Theirs. Save again to keep yours.')
        one.refresh_from_db()
        self.assertEqual(one.description, 'Theirs')
        data.update(sheet(*page.context['formset'].forms))
        self.assertEqual(self.client.post(url, data).status_code, 302)
        for entry in (one, two):
            entry.refresh_from_db()
        self.assertEqual((one.description, two.description, two.project_tag), ('Mine', 'Reel', self.tag))

    def test_an_encumbrance(self):
        held = encumbrance('Tape order', DAY)
        line = self.entry('-60.00', encumbrance=held, status=TransactionStatus.PENDING)
        same = self.entry('-20.00', encumbrance=held, status=TransactionStatus.PENDING)
        self.meanwhile(same, description='Tape order')  # drawn blank: it is called what the encumbrance is
        url = reverse('finance:encumbrance-edit', args=[held.pk])

        def drawn(page):
            formset = page.context['formset']
            return dict(sheet(page.context['form'], *formset.forms),
                        **{box.html_name: box.value() for box in formset.management_form})
        # Nobody else changed anything: an ordinary save, and a new amount and name go through.
        data = dict(drawn(self.client.get(url)), description='Tape and rope', **{'lines-0-amount': '65.00'})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        line.refresh_from_db()
        same.refresh_from_db()
        self.assertEqual((line.amount, same.description), (Decimal('-65.00'), 'Tape and rope'))
        # Theirs is kept where this person changed nothing, and asked about where both did.
        data = dict(drawn(self.client.get(url)), **{'lines-0-amount': '80.00'})
        self.meanwhile(line, amount=Decimal('-70.00'), project_tag=self.tag)
        self.meanwhile(same, amount=Decimal('-25.00'))
        page = self.client.post(url, data)
        self.assertContains(page, 'It is now: 70.00. Save again to keep yours.')
        self.assertEqual(self.client.post(url, drawn(page)).status_code, 302)
        line.refresh_from_db()
        same.refresh_from_db()
        self.assertEqual((line.amount, line.project_tag, same.amount), (Decimal('-80.00'), self.tag, Decimal('-25.00')))
        # The encumbrance's own name too.
        data = dict(drawn(self.client.get(url)), description='Mine')
        type(held).objects.filter(pk=held.pk).update(description='Theirs')
        self.assertContains(self.client.post(url, data), 'It is now: Theirs. Save again to keep yours.')
