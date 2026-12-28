"""
The two detail pages: one bank line, and one allocation slice.

The transaction page is where a purchase is carved into slices; the entry page
is where one slice gets its final shape and shows its history. Between them
they own the split formset, the audit trail, and the delete confirmation:
the parts of this app most likely to be reached only when something has already
gone slightly wrong.
"""
import datetime
import shutil
import tempfile
from decimal import Decimal
from unittest import mock

import reversion
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from reversion.models import Version

from finance.forms import EncumbranceForm
from finance.models import (Encumbrance, FundSource, ParsedTransaction, PartitionCode, ProjectTag, TransactionStatus,
                            WorkdayTransaction, reset_finance_cache)
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund, revenue_source


class TransactionDetailTests(FinanceViewTestCase):
    """ The immutable Workday record on the left, the split interface on the right. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.txn = self.make_txn(op='OT-D1', amount='-1000.00')

    def _url(self):
        return reverse('finance:txn-detail', args=[self.txn.pk])

    def _split(self, *amounts, **kwargs):
        """ Post the split formset with one row per amount. """
        data = {
            'slices-TOTAL_FORMS': str(len(amounts)),
            'slices-INITIAL_FORMS': '0',
            'slices-MIN_NUM_FORMS': '0',
            'slices-MAX_NUM_FORMS': '1000',
        }
        for index, amount in enumerate(amounts):
            data.update({
                'slices-%s-amount' % index: amount,
                'slices-%s-description' % index: 'Slice %s' % index,
                'slices-%s-fund_source' % index: str(fund('legacy').pk),
                'slices-%s-lnl_spend_category' % index: str(category('consumables').pk),
            })
        data.update(kwargs)
        return self.client.post(self._url(), data, follow=True)

    def test_it_renders_the_workday_record(self):
        response = self.client.get(self._url())
        self.assertContains(response, 'OT-D1')

    def test_the_worktags_are_shown_in_readable_form(self):
        """ The export's own columns, so a Treasurer can check our reading of them. """
        response = self.client.get(self._url())
        self.assertContains(response, 'Ledger Account')

    def test_a_balancing_split_is_saved(self):
        response = self._split('-600.00', '-400.00')
        self.assertContains(response, 'Split saved')
        self.assertEqual(self.txn.slices.count(), 2)
        self.assertEqual(self.txn.unallocated_amount, Decimal('0.00'))

    def test_a_new_split_has_two_blank_entries_and_a_saved_one_none(self):
        self.assertEqual(len(self.client.get(self._url()).context['formset'].forms), 2)
        self._split('-600.00', '-400.00')
        formset = self.client.get(self._url()).context['formset']
        # Newest first, as the entries are listed above it (ParsedTransaction.Meta.ordering).
        self.assertEqual([form.instance.pk for form in formset], list(self.txn.slices.order_by('-pk').values_list('pk', flat=True)))

    def test_an_entry_someone_else_removed_says_what_to_do(self):
        self._split('-600.00', '-400.00')
        kept, gone = self.txn.slices.order_by('pk').values_list('pk', flat=True)
        ids = {'slices-INITIAL_FORMS': '2', 'slices-0-id': kept, 'slices-1-id': gone}
        self.txn.slices.filter(pk=gone).delete()
        page = self._split('-600.00', '-400.00', **ids)
        self.assertContains(page, 'This line: Someone else removed it. Take the line out with its red ×.')
        self.assertNotContains(page, 'Select a valid choice')
        self._split('-1000.00', '-400.00', **dict(ids, **{'slices-1-DELETE': 'on'}))
        self.assertEqual([(entry.pk, entry.amount) for entry in self.txn.slices.all()], [(kept, Decimal('-1000.00'))])

    def test_a_split_that_does_not_balance_is_refused(self):
        """
        The mandate: slices sum to the bank line to the cent. This is the
        server-side half of the disabled Save button in the UI.
        """
        response = self._split('-600.00', '-300.00')
        self.assertEqual(self.txn.slices.count(), 0)
        self.assertContains(response, 'left to settle')

    def test_each_slice_inherits_the_bank_lines_date(self):
        """ Typed nowhere on the split page, so it has to come from the parent. """
        self._split('-1000.00')
        self.assertEqual(self.txn.slices.get().effective_date, self.txn.accounting_date)

    def test_each_slice_records_who_made_it(self):
        self._split('-1000.00')
        self.assertEqual(self.txn.slices.get().created_by, self.user)

    def test_a_split_is_recorded_in_the_audit_trail(self):
        from reversion.models import Version
        self._split('-600.00', '-400.00')
        entry = self.txn.slices.first()
        comment = Version.objects.get_for_object(entry)[0].revision.get_comment()
        self.assertIn('Split purchase across 2 entries', comment)

    def test_removing_a_slice_from_the_formset_deletes_it(self):
        self._split('-600.00', '-400.00')
        first, second = list(self.txn.slices.order_by('pk'))
        data = {
            'slices-TOTAL_FORMS': '2',
            'slices-INITIAL_FORMS': '2',
            'slices-MIN_NUM_FORMS': '0',
            'slices-MAX_NUM_FORMS': '1000',
            'slices-0-id': str(first.pk),
            'slices-0-amount': '-1000.00',
            'slices-0-description': 'Everything',
            'slices-0-fund_source': str(fund('legacy').pk),
            'slices-0-lnl_spend_category': str(category('consumables').pk),
            'slices-1-id': str(second.pk),
            'slices-1-amount': '-400.00',
            'slices-1-description': 'Gone',
            'slices-1-fund_source': str(fund('legacy').pk),
            'slices-1-lnl_spend_category': str(category('consumables').pk),
            'slices-1-DELETE': 'on',
        }
        self.client.post(self._url(), data, follow=True)
        self.assertEqual(self.txn.slices.count(), 1)
        self.assertEqual(self.txn.unallocated_amount, Decimal('0.00'))

    def test_a_reader_cannot_split(self):
        stranger = get_user_model().objects.create_user(
            username='onlooker2', email='onlooker2@wpi.edu', password='x')
        from django.contrib.auth.models import Permission
        stranger.user_permissions.add(Permission.objects.get(codename='view_subledger'))
        self.client.force_login(get_user_model().objects.get(pk=stranger.pk))
        self._split('-1000.00')
        self.assertEqual(self.txn.slices.count(), 0)

    def _incurred_for_an_event(self):
        from events.tests.generators import Event2019Factory
        event = Event2019Factory(event_name='Paper Lantern Festival')
        entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-1000.00'), fund_source=fund('legacy'),
            lnl_spend_category=category('event_subrental'), linked_event=event,
            audit_explanation='Hired for the festival', effective_date=self.txn.accounting_date)
        return event, entry

    def test_every_field_the_split_form_saves_is_on_the_page(self):
        """
        A model field the table leaves out is posted blank, and the formset
        saves the blank over the slice. That is how re-saving a split used to
        wipe the event an expense was incurred for, and every slice's audit
        note: the form declared both and the expense table rendered neither.
        """
        self._incurred_for_an_event()
        response = self.client.get(self._url())
        formset = response.context['formset']
        page = response.content.decode('utf-8')
        missing = []
        for form in formset:
            for name in form._meta.fields:
                # The bank line itself is the formset's own business: it comes
                # from the URL, not from anything posted.
                if name == formset.fk.name or name not in form.fields:
                    continue
                if ('name="%s"' % form.add_prefix(name)) not in page:
                    missing.append(form.add_prefix(name))
        self.assertEqual(missing, [])

    def test_an_empty_box_that_shares_a_cell_says_which_box_it_is(self):
        """Two or three boxes share a cell of a split row, so none of them shows Django's dashes when empty."""
        income = self.make_txn(op='OT-D1-IN', amount='250.00')
        for txn, said in ((self.txn, ('No line', 'No request')),
                          (income, ('No multi-bill', 'No revenue type', 'No request'))):
            form = self.client.get(reverse('finance:txn-detail', args=[txn.pk])).context['formset'].forms[0]
            for name in ('fr_line_target', 'funding_request', 'linked_multibill', 'non_event_revenue_type'):
                if name in form.fields:
                    self.assertNotIn('---------', str(form[name]), name)
            for words in said:
                self.assertIn('<option value="" selected>%s</option>' % words, form.as_p())

    def test_the_entries_table_stacks_on_a_phone(self):
        """Each cell says what it is once the table stacks (``lnl-stack-table``), with the X beside the row."""
        self._split('-1000.00')
        page = self.client.get(self._url())
        self.assertContains(page, 'lnl-stack-table lnl-stack-side-actions')
        for label in ('Amount', 'Routing', 'Project', 'Status'):
            self.assertContains(page, 'data-label="%s"' % label)

    def test_re_saving_a_split_keeps_the_event_and_the_note(self):
        """
        The saved slice posted back with every field it rendered, and only the
        description changed. The blank spare rows are left out, as the other
        split tests here do.
        """
        event, entry = self._incurred_for_an_event()
        formset = self.client.get(self._url()).context['formset']
        saved = [form for form in formset if form.instance.pk]
        data = {'slices-TOTAL_FORMS': str(len(saved)),
                'slices-INITIAL_FORMS': str(len(saved)),
                'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000'}
        for form in saved:
            for name in tuple(form._meta.fields) + ('id',):
                if name in form.fields and name != formset.fk.name:
                    value = form[name].value()
                    data[form.add_prefix(name)] = '' if value is None else value
        data['slices-0-description'] = 'Video wall'
        self.client.post(self._url(), data, follow=True)

        entry.refresh_from_db()
        self.assertEqual(entry.description, 'Video wall')
        self.assertEqual(entry.linked_event_id, event.pk)
        self.assertEqual(entry.audit_explanation, 'Hired for the festival')

    def test_amounts_can_be_typed_without_a_minus(self):
        """ As they read on the receipt; the bank line says the money went out. """
        response = self._split('600.00', '400.00')
        self.assertContains(response, 'Split saved')
        self.assertEqual(sorted(self.txn.slices.values_list('amount', flat=True)),
                         [Decimal('-600.00'), Decimal('-400.00')])

    def test_every_box_in_a_row_has_a_name(self):
        """ The column names only sit over the boxes, so each box carries its own; a refusal names the box too. """
        page = self.client.get(self._url())
        for name in ('Amount', 'Description', 'Fund source', 'Incurred for event', 'Project'):
            self.assertContains(page, 'aria-label="%s' % name)
        self.assertContains(self._split('1000.00', '0', **{'slices-0-fund_source': ''}), 'Fund source: ')

    def test_a_split_line_opens_with_its_entries_and_no_blank_rows(self):
        self.assertEqual(len(self.client.get(self._url()).context['formset']), 2)
        self._split('700.00', '200.00', '100.00')
        self.assertEqual(len(self.client.get(self._url()).context['formset']), 3)

    def test_a_new_row_can_be_removed_to_leave_it_out(self):
        """ Every row has the X and the hidden box it ticks, not only the saved ones. """
        page = self.client.get(self._url()).content.decode('utf-8')
        self.assertIn('name="slices-0-DELETE"', page)
        self.assertIn('name="slices-1-DELETE"', page)
        self.assertEqual(page.count('lnl-row-drop'), page.count('fin-split-row'))
        self.assertNotIn('data-saved', page)
        self._split('1000.00', '250.00', **{'slices-1-DELETE': 'on'})
        self.assertEqual(list(self.txn.slices.values_list('amount', flat=True)),
                         [Decimal('-1000.00')])

    def test_a_removed_new_row_is_not_checked_at_all(self):
        """ It is hidden, so an error on it could never be seen or fixed. """
        self._split('1000.00', 'rubbish', **{'slices-1-DELETE': 'on'})
        self.assertEqual(list(self.txn.slices.values_list('amount', flat=True)),
                         [Decimal('-1000.00')])

    def test_the_request_sga_took_back_is_folded_under_the_line(self):
        """ One picker for spending; the request alone is the rare clawback. """
        self.assertContains(self.client.get(self._url()), 'SGA took money back?')

    def test_an_expense_slice_can_name_its_event_in_the_split(self):
        """ One rental invoice for two shows is divided here, one slice per show. """
        from events.tests.generators import Event2019Factory
        event = Event2019Factory(event_name='Quilt Show')
        self._split('-600.00', '-400.00', **{'slices-1-linked_event': str(event.pk)})
        self.assertEqual(self.txn.slices.get(amount=Decimal('-400.00')).linked_event, event)


class SplitLeavesTheQueueTests(FinanceViewTestCase):
    """
    A split saved on this page, then the line in the queue.

    One Workday line of $6,600.72, two thirds from a funding request and the
    rest from Legacy. The amounts are picked for their cents: in floating point
    -4400.40 + -2200.32 is -6600.719999999999, and SQLite keeps money as
    floating point, so a balance checked in SQL saw a cent's fraction left over
    that nothing on the page could show.
    """
    _url = TransactionDetailTests._url
    _split = TransactionDetailTests._split

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.txn = self.make_txn(op='OT-D95', amount='-6600.72')

    def _queue(self):
        return self.client.get(reverse('finance:queue'), {'fy': 'all'})

    def _in_queue(self):
        return WorkdayTransaction.objects.unreconciled().filter(pk=self.txn.pk).exists()

    def test_saving_a_balanced_split_takes_the_line_out_of_the_queue(self):
        """ The split cannot be saved unless it balances, so there is nothing left to settle. """
        self._split('-4400.40', '-2200.32')
        self.assertEqual(set(self.txn.slices.values_list('status', flat=True)),
                         {TransactionStatus.SETTLED})
        self.assertFalse(self._in_queue())
        self.assertTrue(WorkdayTransaction.objects.reconciled().filter(pk=self.txn.pk).exists())
        self.assertNotContains(self._queue(), 'OT-D95')

    def test_the_settle_is_in_each_entrys_history(self):
        """ Settled as it is saved, and the history says so, under the split's comment. """
        self._split('-4400.40', '-2200.32')
        for entry in self.txn.slices.all():
            version, = Version.objects.get_for_object(entry)
            self.assertEqual(version.field_dict['status'], TransactionStatus.SETTLED)
            self.assertEqual(version.revision.get_comment(), 'Split purchase across 2 entries')
            self.assertEqual(version.revision.user, self.user)

    def test_a_split_saved_without_the_settle_permission_waits_in_the_queue(self):
        from django.contrib.auth.models import Permission
        self.user.user_permissions.remove(Permission.objects.get(codename='settle_subledger'))
        self.client.force_login(get_user_model().objects.get(pk=self.user.pk))
        self._split('-4400.40', '-2200.32')
        self.assertEqual(set(self.txn.slices.values_list('status', flat=True)),
                         {TransactionStatus.PENDING})
        self.assertTrue(self._in_queue())
        # Waiting for a settle, not for more filing: no "Settle $0.00".
        queue = self._queue()
        self.assertContains(queue, 'OT-D95')
        self.assertContains(queue, 'Ready to settle')
        self.assertNotContains(queue, 'Settle $0.00')
        # Nothing is left to charge, so the row offers its page and no boxes, tick or encumbrance to match.
        self.assertContains(queue, 'Review &amp; settle')
        for gone in ('name="txn%s-fund_source"' % self.txn.pk, 'class="fin-queue-check" value="%s"' % self.txn.pk,
                     reverse('finance:match-encumbrance', args=[self.txn.pk])):
            self.assertNotContains(queue, gone)
        row, = [row for row in queue.context['rows'] if row['txn'] == self.txn]
        self.assertTrue(row['ready'])

    def test_marking_it_settled_takes_the_line_out_of_the_queue(self):
        """ Slices left Pending, by whoever could not settle, settled from the page later. """
        for amount in ('-4400.40', '-2200.32'):
            ParsedTransaction.objects.create(
                parent_transaction=self.txn, amount=Decimal(amount), fund_source=fund('legacy'),
                lnl_spend_category=category('consumables'), effective_date=self.txn.accounting_date)
        self.assertTrue(self._in_queue())
        self.client.post(reverse('finance:settle', args=[self.txn.pk]), follow=True)
        self.assertFalse(self._in_queue())

    def test_the_queue_will_not_file_a_balanced_line_a_second_time(self):
        """ With nothing left to file, the queue used to file the whole line again. """
        self._split('-4400.40', '-2200.32')
        response = self.client.post(reverse('finance:reconcile', args=[self.txn.pk]), {
            'txn%s-fund_source' % self.txn.pk: fund('legacy').pk,
            'txn%s-lnl_spend_category' % self.txn.pk: category('consumables').pk,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 409)
        self.assertIn('nothing left', response.json()['message'])
        self.assertEqual(self.txn.slices.count(), 2)
        self.assertEqual(self.txn.unallocated_amount, Decimal('0.00'))

    def test_a_settled_split_can_be_split_again(self):
        """ Settling is not a lock: the Treasurer can still move money between the slices. """
        self._split('-4400.40', '-2200.32')
        first, second = list(self.txn.slices.order_by('pk'))
        data = {
            'slices-TOTAL_FORMS': '2', 'slices-INITIAL_FORMS': '2',
            'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000',
        }
        for index, (entry, amount) in enumerate(((first, '-4000.00'), (second, '-2600.72'))):
            data.update({
                'slices-%s-id' % index: str(entry.pk),
                'slices-%s-amount' % index: amount,
                'slices-%s-description' % index: entry.description,
                'slices-%s-fund_source' % index: str(entry.fund_source_id),
                'slices-%s-lnl_spend_category' % index: str(entry.lnl_spend_category_id),
            })
        response = self.client.post(self._url(), data, follow=True)
        self.assertContains(response, 'Split saved')
        self.assertEqual(sorted(self.txn.slices.values_list('amount', flat=True)),
                         [Decimal('-4000.00'), Decimal('-2600.72')])
        self.assertFalse(self._in_queue())

    def _resplit(self, rows):
        """ The settled split posted back as ``[(entry or None, amount, description)]``. """
        data = {
            'slices-TOTAL_FORMS': str(len(rows)),
            'slices-INITIAL_FORMS': str(len([row for row in rows if row[0] is not None])),
            'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000',
        }
        for index, (entry, amount, description) in enumerate(rows):
            data.update({
                'slices-%s-amount' % index: amount,
                'slices-%s-description' % index: description,
                'slices-%s-fund_source' % index: str(fund('legacy').pk),
                'slices-%s-lnl_spend_category' % index: str(category('consumables').pk),
            })
            if entry is not None:
                data['slices-%s-id' % index] = str(entry.pk)
        return self.client.post(self._url(), data, follow=True)

    def test_changing_a_settled_split_does_not_unsettle_it_without_the_settle_permission(self):
        """
        Saving the split reopened every row it changed, so someone who can't
        settle could unsettle a line by changing a description, which Undo,
        Remove and the bulk bar all refuse them.
        """
        self._split('-4400.40', '-2200.32')
        first, second = list(self.txn.slices.order_by('pk'))
        self.revoke('settle_subledger')
        response = self._resplit([(first, '4000.00', 'Lamps'), (second, '2600.72', second.description)])
        self.assertContains(response, 'stays settled')
        self.assertEqual(sorted(self.txn.slices.values_list('amount', flat=True)),
                         [Decimal('-4000.00'), Decimal('-2600.72')])
        self.assertEqual(set(self.txn.slices.values_list('status', flat=True)),
                         {TransactionStatus.SETTLED})
        self.assertFalse(self._in_queue())

    def test_a_row_added_without_the_settle_permission_waits_to_be_settled(self):
        """ Only what was settled stays settled; the new row is for someone who can settle. """
        self._split('-4400.40', '-2200.32')
        first, second = list(self.txn.slices.order_by('pk'))
        self.revoke('settle_subledger')
        response = self._resplit([(first, '4400.40', first.description), (second, '2000.00', 'Cable'),
                                  (None, '200.32', 'Tape')])
        self.assertContains(response, 'Settled entries stay settled')
        statuses = dict(self.txn.slices.values_list('description', 'status'))
        self.assertEqual(statuses['Cable'], TransactionStatus.SETTLED)
        self.assertEqual(statuses['Tape'], TransactionStatus.PENDING)
        self.assertTrue(self._in_queue())


class EntryDetailTests(FinanceViewTestCase):
    """ One slice, its form, and its history. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'view_subledger_receipts')
        self.txn = self.make_txn(op='OT-D2', amount='-120.00')
        self.entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-120.00'),
            effective_date=self.txn.accounting_date, description='Gaff tape',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

    def _url(self):
        return reverse('finance:entry-detail', args=[self.entry.pk])

    def _post(self, **overrides):
        data = {
            'amount': '-120.00',
            'effective_date': '2025-09-15',
            'description': 'Gaff tape',
            'fund_source': str(fund('legacy').pk),
            'lnl_spend_category': str(category('consumables').pk),
        }
        data.update(overrides)
        return self.client.post(self._url(), data, follow=True)

    def test_it_renders(self):
        self.assertContains(self.client.get(self._url()), 'Gaff tape')

    def test_names_typed_in_the_admin_are_shown_in_the_help_as_typed(self):
        FundSource.objects.filter(slug='legacy').update(name='Legacy <i>& gifts</i>')
        PartitionCode.objects.filter(code='226-AG').update(code='226-<u>AG')
        reset_finance_cache()
        self.addCleanup(reset_finance_cache)
        gift = ParsedTransaction.objects.create(
            parent_transaction=self.make_txn(op='OT-D3', amount='50.00', org='226-<u>AG'), amount=Decimal('50.00'),
            description='Gift', fund_source=fund('legacy'), non_event_revenue_type=revenue_source('donations'))
        page = self.client.get(reverse('finance:entry-detail', args=[gift.pk]))
        self.assertContains(page, 'For anything else, pick Legacy &lt;i&gt;&amp; gifts&lt;/i&gt;.')
        self.assertContains(page, "226-&lt;u&gt;AG is Event Production's account. Tick this if the money is for Projection.")
        self.assertNotContains(page, '226-<u>AG')

    def test_an_edit_is_saved(self):
        self._post(description='Spike tape')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.description, 'Spike tape')

    def test_an_invalid_edit_is_refused_and_redisplayed(self):
        response = self._post(fund_source='')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.fund_source, fund('legacy'))
        self.assertContains(response, 'required')

    def test_an_edit_is_recorded_in_the_audit_trail(self):
        self._post(description='Spike tape')
        response = self.client.get(self._url())
        trail = response.context['audit_trail']
        self.assertTrue(trail)
        self.assertIn("Edited on the entry's page", trail[0]['comment'])

    def test_the_trail_names_what_changed(self):
        """
        Reversion stores a whole snapshot per revision, so the trail is built
        by diffing consecutive versions; otherwise every entry would read
        "everything changed".
        """
        self._post(description='Spike tape')
        self._post(description='Spike tape', lnl_spend_category=str(category('repairs').pk))
        trail = self.client.get(self._url()).context['audit_trail']
        changed = [c['field'] for c in trail[0]['changes']]
        self.assertIn('Lnl Spend Category', changed)
        self.assertNotIn('Description', changed)
        self.assertEqual([(c['old'], c['new']) for c in trail[0]['changes'] if c['field'] == 'Lnl Spend Category'],
                         [(category('consumables').name, category('repairs').name)])

    def test_the_trail_says_when_what_it_names_was_deleted(self):
        tag = ProjectTag.objects.create(name='Old rig')
        self._post(project_tag=str(tag.pk))
        self._post()
        pk = tag.pk
        tag.delete()
        trail = self.client.get(self._url()).context['audit_trail']
        self.assertIn('deleted (#%s)' % pk, [c['old'] for c in trail[0]['changes']])

    def test_an_amount_that_is_not_a_number_is_refused(self):
        for typed in ('nan', 'sNaN'):
            self.assertContains(self._post(amount=typed), 'Enter a number.')

    def test_an_encumbrance_takes_its_amount_without_a_sign(self):
        entry = ParsedTransaction.objects.create(
            encumbrance=encumbrance('Tape order', datetime.date(2025, 9, 1)), amount=Decimal('-60.00'),
            effective_date=datetime.date(2025, 9, 1), description='Tape order', fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))
        self.client.post(reverse('finance:entry-detail', args=[entry.pk]), {
            'amount': '45.00', 'amount_seen': '-60.00', 'effective_date': '2025-09-01', 'description': 'Tape order',
            'fund_source': fund('legacy').pk, 'lnl_spend_category': category('consumables').pk})
        entry.refresh_from_db()
        self.assertEqual((entry.amount, entry.lnl_spend_category), (Decimal('-45.00'), category('consumables')))

    def test_the_first_revision_is_marked_as_the_creation(self):
        self._post(description='Spike tape')
        trail = self.client.get(self._url()).context['audit_trail']
        self.assertTrue(trail[-1]['is_creation'])

    def test_an_unreadable_revision_degrades_rather_than_500s(self):
        """
        Reversion serializes against the schema of the day, so a field that
        later changed shape leaves older snapshots undeserializable. Those are
        history and cannot be re-recorded, so the page says "saved this entry"
        instead of falling over.
        """
        import reversion
        from reversion.models import Version
        with reversion.create_revision():
            reversion.set_user(self.user)
            reversion.set_comment('Legacy shape')
            self.entry.save()
        version = Version.objects.get_for_object(self.entry)[0]
        version.serialized_data = '[{"model": "finance.parsedtransaction", "fields": {'
        version.save()

        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any(item['unreadable'] for item in response.context['audit_trail']))

    def test_a_receipt_is_asked_for_and_reported_as_missing_when_there_is_none(self):
        """ Optional, but a line without one is a line to chase. """
        self.assertContains(self.client.get(self._url()), 'Strongly encouraged, but you can save without one.')
        self.assertNotContains(self.client.get(self._url()), 'No receipt yet')
        self.revoke('edit_subledger')
        self.assertContains(self.client.get(self._url()), 'No receipt yet.')

    def test_the_boxes_have_the_words_the_other_pages_use(self):
        form = self.client.get(self._url()).context['form']
        self.assertEqual({name: form[name].label for name in ('effective_date', 'project_tag', 'audit_explanation')},
                         {'effective_date': 'Date', 'project_tag': 'Project', 'audit_explanation': 'Note'})

    def test_what_money_in_is_not_for_is_folded_away(self):
        """ Once an entry says what it is for, the other answers are under one line, which opens if one is filled in. """
        gift = ParsedTransaction.objects.create(
            parent_transaction=self.make_txn(op='OT-D4', amount='50.00'), amount=Decimal('50.00'), description='Gift',
            fund_source=fund('legacy'), non_event_revenue_type=revenue_source('donations'))
        url = reverse('finance:entry-detail', args=[gift.pk])
        page = self.client.get(url).content.decode()
        before, fold = page.split('<details class="lnl-fold mb-3">')
        fold = fold.split('</details>')[0]
        self.assertIn("really for an event, a multi-bill or a refund", fold)
        self.assertIn('name="non_event_revenue_type"', before)
        for name in ('linked_event', 'linked_multibill', 'refund_of'):
            self.assertIn('name="%s"' % name, fold)
        self.assertNotIn('Positive = money in', page)  # the Workday line decides the sign

        both = self.client.post(url, {'amount': '50', 'effective_date': '2025-09-15', 'description': 'Gift',
                                      'fund_source': fund('legacy').pk, 'linked_event': '999999',
                                      'non_event_revenue_type': revenue_source('donations').pk})
        self.assertContains(both, '<details class="lnl-fold mb-3" open>')

        ParsedTransaction.objects.filter(pk=gift.pk).update(non_event_revenue_type=None)
        self.assertNotContains(self.client.get(url), 'lnl-fold')
        self.assertNotContains(self.client.get(self._url()), 'lnl-fold')

    def test_an_entry_saves_without_paperwork(self):
        response = self._post(description='Spike tape')
        self.assertEqual(response.status_code, 200)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.audit_explanation, '')

    def test_a_reader_cannot_edit(self):
        from django.contrib.auth.models import Permission
        stranger = get_user_model().objects.create_user(
            username='onlooker3', email='onlooker3@wpi.edu', password='x')
        stranger.user_permissions.add(Permission.objects.get(codename='view_subledger'))
        self.client.force_login(get_user_model().objects.get(pk=stranger.pk))
        self._post(description='Vandalized')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.description, 'Gaff tape')


class EntryDeleteTests(FinanceViewTestCase):
    """ Removing one slice. The bank line it belonged to is never touched. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger')
        self.txn = self.make_txn(op='OT-D3', amount='-120.00')
        self.entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-120.00'),
            effective_date=self.txn.accounting_date, description='Gaff tape',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

    def _url(self):
        return reverse('finance:entry-delete', args=[self.entry.pk])

    def test_a_get_only_asks(self):
        """ A destructive action never happens on a link being followed. """
        response = self.client.get(self._url())
        self.assertContains(response, 'Remove this entry?')
        self.assertTrue(ParsedTransaction.objects.filter(pk=self.entry.pk).exists())
        # The way back says where it goes.
        self.assertContains(response, '&larr; Workday line')

    def test_a_post_removes_the_slice(self):
        self.client.post(self._url(), follow=True)
        self.assertFalse(ParsedTransaction.objects.filter(pk=self.entry.pk).exists())

    def test_the_bank_line_survives_and_returns_to_the_queue(self):
        self.client.post(self._url(), follow=True)
        self.txn.refresh_from_db()
        self.assertEqual(self.txn.net_amount, Decimal('-120.00'))
        self.assertEqual(self.txn.unallocated_amount, Decimal('-120.00'))
        self.assertIn(self.txn, WorkdayTransaction.objects.unreconciled())

    def test_it_lands_back_on_the_bank_line(self):
        response = self.client.post(self._url(), follow=True)
        self.assertEqual(response.redirect_chain[-1][0],
                         reverse('finance:txn-detail', args=[self.txn.pk]))

    def test_removing_an_encumbrance_lands_on_the_ledger(self):
        """ There is no bank line to go back to, so the ledger is the fallback. """
        encumbrance = ParsedTransaction.objects.create(
            amount=Decimal('-400.00'), effective_date=datetime.date(2025, 9, 15),
            description='Deposit on a console', fund_source=fund('legacy'),
            lnl_spend_category=category('equipment_noncapital'))
        response = self.client.post(
            reverse('finance:entry-delete', args=[encumbrance.pk]), follow=True)
        self.assertEqual(response.redirect_chain[-1][0], reverse('finance:ledger'))

    def test_the_history_of_a_removed_slice_survives_it(self):
        """
        The deletion leaves no *new* version: django-reversion drops any
        version whose row no longer exists, since a version is a snapshot of
        something that is there. What must survive is everything recorded
        before it, or removing an allocation would erase the account of it
        ever having been filed.
        """
        import reversion
        from reversion.models import Version

        with reversion.create_revision():
            reversion.set_user(self.user)
            reversion.set_comment('Reconciled from the ingestion queue')
            self.entry.save()
        pk = self.entry.pk

        self.client.post(self._url(), follow=True)

        self.assertFalse(ParsedTransaction.objects.filter(pk=pk).exists())
        surviving = Version.objects.get_for_object_reference(ParsedTransaction, pk)
        self.assertTrue(surviving, "the entry's history went with it")
        self.assertIn('Reconciled from the ingestion queue',
                      surviving[0].revision.get_comment())


class RemovingGuardTests(FinanceViewTestCase):
    """
    What can't be removed, and how the page says so.

    A purchase with a refund against it is held in place by the database, which
    raised a server error from both the entry page and the split's X.
    A settled entry needs the settle permission to remove, as Undo does.
    """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.txn = self.make_txn(op='OT-RG1', amount='-100.00')
        self.purchase = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-100.00'),
            effective_date=self.txn.accounting_date, description='Gaff tape',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            status=TransactionStatus.SETTLED)

    def _refund(self):
        credit = self.make_txn(op='OT-RG2', amount='40.00')
        return ParsedTransaction.objects.create(
            parent_transaction=credit, amount=Decimal('40.00'),
            effective_date=credit.accounting_date, description='Gaff tape returned',
            refund_of=self.purchase, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), status=TransactionStatus.SETTLED)

    def _delete(self):
        return self.client.post(reverse('finance:entry-delete', args=[self.purchase.pk]), follow=True)

    def _split(self, txn, entry, **row):
        """ ``txn``'s split posted back with its one entry, as the page renders it. """
        data = {
            'slices-TOTAL_FORMS': '1', 'slices-INITIAL_FORMS': '1',
            'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000',
            'slices-0-id': str(entry.pk),
            'slices-0-amount': str(abs(entry.amount)),
            'slices-0-description': entry.description,
            'slices-0-fund_source': str(entry.fund_source_id),
        }
        data.update({'slices-0-%s' % name: value for name, value in row.items()})
        return self.client.post(reverse('finance:txn-detail', args=[txn.pk]), data, follow=True)

    def test_a_purchase_with_a_refund_is_not_removed_and_the_page_says_why(self):
        self._refund()
        page = self.client.get(reverse('finance:entry-delete', args=[self.purchase.pk]))
        self.assertContains(page, 'Remove the refund first')
        self.assertNotContains(page, 'Remove entry</button>')
        response = self._delete()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Remove the refund first')
        self.assertTrue(ParsedTransaction.objects.filter(pk=self.purchase.pk).exists())

    def test_a_settled_entry_needs_the_settle_permission_to_remove(self):
        self.revoke('settle_subledger')
        self.assertContains(self._delete(), "don&#x27;t have permission to unsettle it")
        self.assertTrue(ParsedTransaction.objects.filter(pk=self.purchase.pk).exists())

    def test_a_pending_entry_can_be_removed_without_it(self):
        self.revoke('settle_subledger')
        ParsedTransaction.objects.filter(pk=self.purchase.pk).update(status=TransactionStatus.PENDING)
        self._delete()
        self.assertFalse(ParsedTransaction.objects.filter(pk=self.purchase.pk).exists())

    def test_the_split_will_not_delete_a_purchase_with_a_refund(self):
        self._refund()
        response = self._split(self.txn, self.purchase, DELETE='on',
                               lnl_spend_category=str(category('consumables').pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Remove the refund first')
        self.assertTrue(ParsedTransaction.objects.filter(pk=self.purchase.pk).exists())

    def test_the_split_will_not_delete_a_settled_entry_without_the_settle_permission(self):
        self.revoke('settle_subledger')
        response = self._split(self.txn, self.purchase, DELETE='on',
                               lnl_spend_category=str(category('consumables').pk))
        self.assertContains(response, "don&#x27;t have permission to unsettle it")
        self.assertTrue(ParsedTransaction.objects.filter(pk=self.purchase.pk).exists())

    def test_a_refund_saved_again_on_the_split_keeps_its_purchases_routing(self):
        """
        The credit line's split shows the money-coming-in columns, which have
        no spend category or FR line. A refund is an expense, so they were
        posted blank and wiped.
        """
        refund = self._refund()
        self._split(refund.parent_transaction, refund, description='Gaff tape back')
        refund.refresh_from_db()
        self.assertEqual(refund.description, 'Gaff tape back')
        self.assertEqual(refund.lnl_spend_category, category('consumables'))
        self.assertEqual(refund.refund_of, self.purchase)


class RefundRoutingTests(FinanceViewTestCase):
    """
    A refund is charged where its purchase is, always.

    The queue copied the purchase's routing onto a refund when it was filed,
    but nothing kept the two together afterwards: the ledger's bulk bar or the
    refund's own page could move it to another fund, crediting money back to a
    fund that never spent it, and changing the purchase left the refund behind.
    """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.txn = self.make_txn(op='OT-RR1', amount='-100.00')
        self.purchase = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-100.00'),
            effective_date=self.txn.accounting_date, description='Gaff tape',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            status=TransactionStatus.SETTLED)
        credit = self.make_txn(op='OT-RR2', amount='40.00')
        self.refund = ParsedTransaction.objects.create(
            parent_transaction=credit, amount=Decimal('40.00'),
            effective_date=credit.accounting_date, description='Gaff tape returned',
            refund_of=self.purchase, status=TransactionStatus.SETTLED)

    def _bulk(self, action, value, *entries):
        return self.client.post(reverse('finance:bulk-action'), {
            'action': action, action: str(value),
            'selected': ','.join(str(entry.pk) for entry in entries)}, follow=True)

    def test_a_refund_saved_with_no_routing_takes_its_purchases(self):
        self.refund.refresh_from_db()
        self.assertEqual((self.refund.fund_source, self.refund.lnl_spend_category),
                         (fund('legacy'), category('consumables')))

    def test_a_refund_cannot_be_moved_off_its_purchase(self):
        self.refund.fund_source = fund('sga_mandatory')
        self.refund.save()
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.fund_source, fund('legacy'))

    def test_changing_the_purchase_moves_its_refunds(self):
        self.purchase.fund_source = fund('sga_mandatory')
        self.purchase.lnl_spend_category = category('repairs')
        self.purchase.save()
        self.refund.refresh_from_db()
        self.assertEqual((self.refund.fund_source, self.refund.lnl_spend_category),
                         (fund('sga_mandatory'), category('repairs')))

    def test_the_bulk_bar_skips_a_refund_and_says_why(self):
        response = self._bulk('fund_source', fund('sga_mandatory').pk, self.refund)
        self.assertContains(response, '1 refund was skipped')
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.fund_source, fund('legacy'))

    def test_a_refund_ticked_with_its_purchase_moves_with_it(self):
        response = self._bulk('fund_source', fund('sga_mandatory').pk, self.purchase, self.refund)
        self.assertNotContains(response, 'skipped')
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.fund_source, fund('sga_mandatory'))

    def test_the_bulk_bar_skips_a_refund_for_a_spend_category_too(self):
        self._bulk('lnl_spend_category', category('repairs').pk, self.refund)
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.lnl_spend_category, category('consumables'))

    def test_the_refunds_page_shows_where_it_is_charged_instead_of_asking(self):
        page = self.client.get(reverse('finance:entry-detail', args=[self.refund.pk]))
        self.assertContains(page, 'so it is charged where the purchase is')
        self.assertNotContains(page, 'name="fund_source"')
        self.assertNotContains(page, 'name="lnl_spend_category"')

    def test_saving_the_refunds_page_keeps_its_purchases_routing(self):
        self.client.post(reverse('finance:entry-detail', args=[self.refund.pk]), {
            'amount': '40.00', 'effective_date': self.refund.effective_date.isoformat(),
            'description': 'Tape back', 'refund_of': str(self.purchase.pk),
            'fund_source': str(fund('sga_mandatory').pk)})
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.description, 'Tape back')
        self.assertEqual(self.refund.fund_source, fund('legacy'))

    def _resplit_purchase(self, purchase_amount, other_amount):
        """ The purchase's line split again: the purchase at one amount, a new entry at the other. """
        data = {'slices-TOTAL_FORMS': '2', 'slices-INITIAL_FORMS': '1',
                'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000',
                'slices-0-id': str(self.purchase.pk)}
        for index, (amount, description) in enumerate(((purchase_amount, 'Gaff tape'),
                                                       (other_amount, 'Spike tape'))):
            data.update({'slices-%s-amount' % index: amount,
                         'slices-%s-description' % index: description,
                         'slices-%s-fund_source' % index: str(fund('legacy').pk),
                         'slices-%s-lnl_spend_category' % index: str(category('consumables').pk)})
        return self.client.post(reverse('finance:txn-detail', args=[self.txn.pk]), data, follow=True)

    def test_a_purchase_cannot_be_split_smaller_than_its_refunds(self):
        """ $40 came back against it, so $10 of it would give the fund back $30 never spent. """
        response = self._resplit_purchase('10.00', '90.00')
        self.assertContains(response, '$40.00 has been credited back against this purchase, so it '
                                      'can&#x27;t come to less than that')
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.amount, Decimal('-100.00'))
        self.assertEqual(self.txn.slices.count(), 1)

    def test_a_purchase_can_be_split_down_to_its_refunds(self):
        self._resplit_purchase('40.00', '60.00')
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.amount, Decimal('-40.00'))
        self.assertEqual(self.txn.slices.count(), 2)


class ReceiptPageTests(FinanceViewTestCase):
    """
    The receipt page sends a receipt only to those allowed to view receipts, and
    every link to a receipt points at it, never at the file in the media folder.
    """

    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        storage = override_settings(MEDIA_ROOT=media)
        storage.enable()
        self.addCleanup(storage.disable)
        txn = self.make_txn(op='OT-RC1', amount='-120.00')
        self.entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('-120.00'), effective_date=txn.accounting_date,
            description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.entry.receipt_file.save('gaff.pdf', ContentFile(b'%PDF-1.4 receipt'), save=True)
        self.url = reverse('finance:receipt', args=['entry', self.entry.pk])

    def test_every_link_is_the_receipt_page(self):
        self.assertEqual(self.entry.receipt_file.url, self.url)
        self.assertNotIn('/media/', self.entry.receipt_file.url)

    def test_signed_out_is_sent_to_log_in(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response['Location'])

    def test_the_ledger_permission_is_not_enough(self):
        self.grant('view_subledger', 'edit_subledger')
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_nor_is_the_receipt_permission(self):
        self.grant('view_subledger_receipts')
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_both_open_it_in_the_browser(self):
        self.grant('view_subledger', 'view_subledger_receipts')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response['Content-Disposition'].startswith('inline'))
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.4 receipt')

    def test_a_file_that_is_not_a_document_or_picture_is_downloaded(self):
        self.grant('view_subledger', 'view_subledger_receipts')
        self.entry.receipt_file.save('receipt.html', ContentFile(b'<script>alert(1)</script>'), save=True)
        response = self.client.get(self.url)
        self.assertTrue(response['Content-Disposition'].startswith('attachment'))

    def test_an_encumbrance_quote(self):
        self.grant('view_subledger', 'view_subledger_receipts')
        encumbrance = Encumbrance.objects.create(description='Truss order')
        encumbrance.receipt_file.save('quote.pdf', ContentFile(b'%PDF-1.4 quote'), save=True)
        url = reverse('finance:receipt', args=['encumbrance', encumbrance.pk])
        self.assertEqual(encumbrance.receipt_file.url, url)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_nothing_attached_or_the_file_gone(self):
        self.grant('view_subledger', 'view_subledger_receipts')
        bare = ParsedTransaction.objects.create(
            parent_transaction=self.entry.parent_transaction, amount=Decimal('-1.00'),
            effective_date=self.entry.effective_date, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))
        self.assertEqual(self.client.get(reverse('finance:receipt', args=['entry', bare.pk])).status_code, 404)
        ParsedTransaction.objects.filter(pk=bare.pk).update(receipt_file='finance/receipts/gone.pdf')
        self.assertEqual(self.client.get(reverse('finance:receipt', args=['entry', bare.pk])).status_code, 404)

    def test_the_entry_page_links_to_it(self):
        self.grant('view_subledger', 'view_subledger_receipts')
        response = self.client.get(reverse('finance:entry-detail', args=[self.entry.pk]))
        self.assertContains(response, 'href="%s"' % self.url)

    def test_no_browser_keeps_a_copy(self):
        self.grant('view_subledger', 'view_subledger_receipts')
        self.assertIn('no-store', self.client.get(self.url)['Cache-Control'])

    def test_a_report_sent_as_a_file_is_not_kept_either(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:ledger'), {'format': 'csv'})
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('no-store', response['Cache-Control'])


class ReceiptUploadTests(FinanceViewTestCase):
    """ What the upload box takes, and what it says about the file kept to someone who may not view receipts. """

    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        storage = override_settings(MEDIA_ROOT=media)
        storage.enable()
        self.addCleanup(storage.disable)
        self.grant('view_subledger', 'edit_subledger')
        txn = self.make_txn(op='OT-RU1', amount='-120.00')
        with reversion.create_revision():
            self.entry = ParsedTransaction.objects.create(
                parent_transaction=txn, amount=Decimal('-120.00'), effective_date=txn.accounting_date,
                description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.url = reverse('finance:entry-detail', args=[self.entry.pk])

    def _attach(self, name, content=b'%PDF-1.4 receipt'):
        response = self.client.post(self.url, {
            'amount': '-120.00', 'effective_date': '2025-09-15', 'description': 'Gaff tape',
            'fund_source': str(fund('legacy').pk), 'lnl_spend_category': str(category('consumables').pk),
            'receipt_file': SimpleUploadedFile(name, content)})
        self.entry.refresh_from_db()
        return response

    def test_a_scan_is_kept(self):
        self.assertEqual(self._attach('tape.pdf').status_code, 302)
        self.assertTrue(self.entry.receipt_file.name.endswith('tape.pdf'))
        self.assertEqual(self._attach('quote.docx', b'a quote').status_code, 302)
        self.assertTrue(self.entry.receipt_file.name.endswith('quote.docx'))

    def test_a_web_page_is_not(self):
        for name in ('order.html', 'ORDER.HTM', 'logo.svg', 'page.js'):
            self.assertContains(self._attach(name, b'<p>order</p>'), 'Save it as a PDF')
            self.assertFalse(self.entry.receipt_file)

    def test_nor_is_a_file_over_the_size(self):
        with mock.patch('finance.models.ledger.RECEIPT_MAX_BYTES', 8 * 1024 * 1024):
            self.assertContains(self._attach('scan.pdf', b'x' * (8 * 1024 * 1024 + 1)), 'larger than 8 MB')
            self.assertFalse(self.entry.receipt_file)
            self.assertEqual(self._attach('scan.pdf', b'x' * 1024).status_code, 302)
        self.assertTrue(self.entry.receipt_file)

    def test_an_entry_keeping_an_older_file_still_saves(self):
        self.entry.receipt_file.save('order.html', ContentFile(b'<p>order</p>'), save=True)
        response = self.client.post(self.url, {
            'amount': '-120.00', 'effective_date': '2025-09-15', 'description': 'Gaff tape, two rolls',
            'fund_source': str(fund('legacy').pk), 'lnl_spend_category': str(category('consumables').pk)})
        self.assertEqual(response.status_code, 302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.description, 'Gaff tape, two rolls')
        self.assertTrue(self.entry.receipt_file.name.endswith('order.html'))

    def test_a_quote_on_an_encumbrance_follows_the_same_rule(self):
        refused = EncumbranceForm({'description': 'Truss order'},
                                  {'receipt_file': SimpleUploadedFile('quote.html', b'<p>quote</p>')})
        self.assertIn('receipt_file', refused.errors)
        taken = EncumbranceForm({'description': 'Truss order'},
                                {'receipt_file': SimpleUploadedFile('quote.pdf', b'%PDF-1.4 quote')})
        self.assertTrue(taken.is_valid(), taken.errors)

    def test_the_file_is_named_only_to_someone_who_may_view_receipts(self):
        self._attach('tape-invoice.pdf')
        page = self.client.get(self.url)
        self.assertContains(page, "There is a receipt, but you can't open it.")
        self.assertContains(page, 'a file')
        self.assertContains(page, 'name="receipt_file"')
        self.assertNotContains(page, 'tape-invoice')
        self.assertNotContains(page, 'finance/receipts')
        self.revoke('edit_subledger')
        page = self.client.get(self.url)
        self.assertContains(page, 'a file')
        self.assertNotContains(page, 'tape-invoice')
        self.assertNotContains(page, 'finance/receipts')
        self.grant('edit_subledger', 'view_subledger_receipts')
        page = self.client.get(self.url)
        self.assertContains(page, '<span class="fin-audit-new">tape-invoice.pdf</span>', html=True)
        self.assertContains(page, 'name="receipt_file-clear"')
        # The box names it as it was uploaded and links to the receipt page, never to where it is stored.
        self.assertContains(page, '<a href="%s">tape-invoice.pdf</a>' % reverse('finance:receipt', args=['entry', self.entry.pk]),
                            html=True)
        self.assertNotContains(page, 'finance/receipts/20')  # the folder it is stored in, by year and month
        self.assertNotContains(page, 'View receipt')  # the box has the link, so there is no second panel
        self.assertNotContains(page, 'Currently')

    def test_an_encumbrance_page_names_its_quote_the_same_way(self):
        held = Encumbrance.objects.create(description='Truss order')
        held.receipt_file.save('truss-quote.pdf', ContentFile(b'%PDF-1.4 quote'), save=True)
        url = reverse('finance:encumbrance-edit', args=[held.pk])
        page = self.client.get(url)
        self.assertContains(page, 'name="receipt_file"')
        self.assertNotContains(page, 'truss-quote')
        self.grant('view_subledger_receipts')
        page = self.client.get(url)
        self.assertContains(page, '<a href="%s">truss-quote.pdf</a>' % reverse('finance:receipt', args=['encumbrance', held.pk]),
                            html=True)
        self.assertNotContains(page, 'finance/receipts/20')


class ChangingTakesReadingTests(FinanceViewTestCase):
    """ Every page that changes the books asks for the permission to read them as well. """

    def setUp(self):
        super().setUp()
        self.txn = self.make_txn(op='OT-CR1', amount='-120.00')
        self.entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-120.00'), effective_date=self.txn.accounting_date,
            description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.held = Encumbrance.objects.create(description='Truss order')
        self.pages = [reverse('finance:' + name, args=args) for name, args in (
            ('entry-delete', [self.entry.pk]), ('encumbrance-new', []), ('encumbrance-edit', [self.held.pk]),
            ('encumbrance-delete', [self.held.pk]), ('checkpoint-new', []), ('transfer-new', []),
            ('opening-balances', []), ('po-review', []))]
        self.actions = [reverse('finance:' + name, args=args) for name, args in (
            ('entry-delete', [self.entry.pk]), ('reconcile', [self.txn.pk]), ('unreconcile', [self.txn.pk]),
            ('settle', [self.txn.pk]), ('match-encumbrance', [self.txn.pk]), ('bulk-reconcile', []),
            ('bulk-match-encumbrance', []), ('bulk-match-purchase-orders', []), ('bulk-action', []),
            ('encumbrance-delete', [self.held.pk]))]

    def test_without_it_nothing_opens_and_nothing_changes(self):
        self.grant('edit_subledger', 'settle_subledger', 'import_workdaytransaction')
        for url in self.pages:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        for url in self.actions:
            self.assertEqual(self.client.post(url).status_code, 403, url)
        self.assertTrue(ParsedTransaction.objects.filter(pk=self.entry.pk).exists())
        self.assertTrue(Encumbrance.objects.filter(pk=self.held.pk).exists())

    def test_with_it_they_work_as_before(self):
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'import_workdaytransaction')
        for url in self.pages:
            self.assertNotEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(self.actions[0]).status_code, 302)
        self.assertFalse(ParsedTransaction.objects.filter(pk=self.entry.pk).exists())
        for url in self.actions[1:]:
            self.assertNotEqual(self.client.post(url).status_code, 403, url)
