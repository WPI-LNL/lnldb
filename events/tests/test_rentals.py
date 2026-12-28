"""Renting LNL's own gear out: a kind priced item by item, quoted and billed from the priced lines of its pull list
(``docs/plans/equipment-rentals.md``)."""
import datetime
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth.models import Permission
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from django.test import TestCase

from data.models import ClubDetails
from data.tests.util import ViewTestCase
from events import copying, documents, pricing, surveys, progress
from events.models import Event2019, EventArbitrary, EventKind, PullItem
from events.states import State
from events.views.mkedrm import _onward

from .generators import Event2019Factory, LeadFactory, mark
from .util import EventViewTestCase


class RentalTests(EventViewTestCase):
    def setUp(self):
        super().setUp()
        self.kind = EventKind.objects.get(name='Rental')
        # This year's: a day more than a year back is asked about (forms.ask_about_far_days)
        start = timezone.make_aware(datetime.datetime(timezone.localdate().year, 3, 2, 9))
        self.event = Event2019Factory.create(event_name='Formal', kind=self.kind, state=State.CONFIRMED,
                                             uses_new_discounts=True, datetime_start=start,
                                             datetime_end=start + datetime.timedelta(days=9))

    def line(self, **fields):
        return PullItem.objects.create(event=self.event, **dict({'item': 'Uplight'}, **fields))

    def test_the_seeded_rental_kind_is_priced_item_by_item(self):
        self.assertTrue(self.kind.priced_by_gear)
        self.assertFalse(EventKind.objects.get(name='Event').priced_by_gear)

    def test_weeks_and_days_come_from_the_dates_rounded_up(self):
        # Nine days: two weeks, or nine days, unless how many is typed
        self.assertEqual(self.line(quantity=4, unit_price=Decimal('10.00')).totalcost, Decimal('80.00'))
        self.assertEqual(self.line(unit_price=Decimal('5.00'), per=PullItem.DAY).totalcost, Decimal('45.00'))
        self.assertEqual(self.line(unit_price=Decimal('5.00'), periods=3).totalcost, Decimal('15.00'))
        self.assertEqual(self.line(quantity=2, unit_price=Decimal('7.50'), per=PullItem.RENTAL, periods=4).totalcost,
                         Decimal('15.00'))
        self.assertEqual(self.line(item='Cable').totalcost, 0)
        self.assertEqual(self.line(quantity=4, unit_price=Decimal('10.00')).terms, '$10.00 each a week, 2 weeks')

    def test_a_week_with_a_clock_change_in_it_is_one_week(self):
        out, back = (timezone.make_aware(datetime.datetime(2026, month, day, 17)) for month, day in ((10, 30), (11, 6)))
        Event2019.objects.filter(pk=self.event.pk).update(datetime_start=out, datetime_end=back)
        for per, count in ((PullItem.WEEK, 1), (PullItem.DAY, 7)):
            # From the database, where times are UTC
            line = PullItem.objects.get(pk=self.line(unit_price=Decimal('10.00'), per=per).pk)
            self.assertEqual(line.period_count, count)

    def test_repricing_counts_the_weeks_again(self):
        self.allow('view_events', 'edit_event_fund')
        line = self.line(unit_price=Decimal('10.00'))
        pricing.freeze(self.event)
        Event2019.objects.filter(pk=self.event.pk).update(datetime_end=self.event.datetime_start + datetime.timedelta(weeks=4))
        url = reverse('events:reprice', args=[self.event.pk])
        page = self.client.get(url)
        self.assertEqual((page.context['was'], page.context['now']), (Decimal('20.00'), Decimal('40.00')))
        self.assertContains(page, 'counted from the dates again')
        self.client.post(url, {'reason': 'Kept longer'})
        line.refresh_from_db()
        self.assertIsNone(line.periods)

    def test_a_duplicate_brings_the_gear_once(self):
        self.line(quantity=4, unit_price=Decimal('10.00'))
        for files in (False, True):
            copy = copying.copy_event(self.event, 7, copying.What(files=files), self.user)
            self.assertEqual((copy.pull_list.count(), copy.cost_total), (1, Decimal('80.00')))

    def test_gear_takes_no_discount_and_sga_funded_doesnt_pay_it(self):
        self.line(quantity=4, unit_price=Decimal('10.00'))
        self.line(item='Cable', quantity=9)
        EventArbitrary.objects.create(event=self.event, key_name='Delivery', key_value=Decimal('25.00'))
        self.assertEqual([line.item for line in self.event.gear_lines], ['Uplight'])
        self.assertEqual(self.event.gear_total, Decimal('80.00'))
        self.assertEqual(self.event.cost_total, Decimal('105.00'))
        self.event.is_sga_funded = True
        self.assertEqual(self.event.cost_total, Decimal('25.00'))

    def test_prices_on_the_pull_list_take_adjusting_charges(self):
        self.allow('view_events', 'assign_positions')
        line = self.line(quantity=2, unit_price=Decimal('10.00'))
        url = reverse('events:pull-list', args=[self.event.pk])
        page = self.client.get(url)
        self.assertTrue(page.context['formset'].forms[0].fields['unit_price'].disabled)
        data = {'pull_list-TOTAL_FORMS': 1, 'pull_list-INITIAL_FORMS': 1, 'pull_list-0-id': line.pk,
                'pull_list-0-quantity': 3, 'pull_list-0-item': 'Uplight', 'pull_list-0-unit_price': '99.00',
                'pull_list-0-per': 'day', 'pull_list-0-note': 'From the shop'}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        line.refresh_from_db()
        self.assertEqual((line.quantity, line.unit_price, line.per, line.note),
                         (2, Decimal('10.00'), PullItem.WEEK, 'From the shop'))
        # Nor can they remove it, and the row comes back as it was with the reason under it
        page = self.client.post(url, dict(data, **{'pull_list-0-DELETE': 'on'}))
        self.assertContains(page, 'only an officer, or a crew chief before the review, can remove it')
        self.assertFalse(page.context['formset'].forms[0]['DELETE'].value())
        self.assertTrue(PullItem.objects.filter(pk=line.pk).exists())
        self.allow('adjust_event_charges')
        self.assertFalse(self.client.get(url).context['formset'].forms[0].fields['unit_price'].disabled)
        self.client.post(url, data)
        line.refresh_from_db()
        self.assertEqual((line.quantity, line.unit_price, line.per), (3, Decimal('99.00'), PullItem.DAY))
        self.client.post(url, dict(data, **{'pull_list-0-DELETE': 'on'}))
        self.assertFalse(PullItem.objects.filter(pk=line.pk).exists())

    def test_a_line_with_no_price_is_anybody_on_the_crews(self):
        self.allow('view_events', 'assign_positions')
        line = self.line(quantity=2)
        url = reverse('events:pull-list', args=[self.event.pk])
        data = {'pull_list-TOTAL_FORMS': 1, 'pull_list-INITIAL_FORMS': 1, 'pull_list-0-id': line.pk,
                'pull_list-0-quantity': 3, 'pull_list-0-item': 'Uplight'}
        self.client.post(url, data)
        line.refresh_from_db()
        self.assertEqual((line.quantity, line.unit_price), (3, None))
        self.client.post(url, dict(data, **{'pull_list-0-DELETE': 'on'}))
        self.assertFalse(PullItem.objects.filter(pk=line.pk).exists())

    def test_the_dates_are_the_price_once_it_is_confirmed(self):
        """ The client can move a rental they have only asked for. After that it takes changing charges. """
        Event2019.objects.filter(pk=self.event.pk).update(contact=self.user)
        url = reverse('events:edit', args=[self.event.pk])
        data = {'event_name': 'Formal', 'location': self.event.location_id, 'reference_code': '',
                'datetime_start_0': '%d-03-02' % timezone.localdate().year, 'datetime_start_1': '09:00',
                'datetime_end_0': '%d-03-03' % timezone.localdate().year, 'datetime_end_1': '09:00'}

        def moved():
            self.assertEqual(self.client.post(url, data).status_code, 302)
            end = Event2019.objects.get(pk=self.event.pk).datetime_end
            Event2019.objects.filter(pk=self.event.pk).update(datetime_end=self.event.datetime_end)
            return end != self.event.datetime_end

        self.assertFalse(moved())
        self.assertContains(self.client.get(url), 'Ask LNL to change this.')
        Event2019.objects.filter(pk=self.event.pk).update(state=State.REQUESTED)
        self.assertTrue(moved())
        Event2019.objects.filter(pk=self.event.pk).update(state=State.REVIEWED)
        self.assertFalse(moved())
        LeadFactory.create(event=self.event, crew_chief=self.user)
        Event2019.objects.filter(pk=self.event.pk).update(state=State.CONFIRMED)
        self.assertFalse(moved())  # nor its crew chief: the dates are the price, which officers set

    def test_only_a_priced_kind_has_prices_on_its_pull_list(self):
        self.allow('view_events', 'adjust_event_charges')
        other = Event2019Factory.create(event_name='Concert', state=State.CONFIRMED)
        self.assertNotIn('unit_price', self.client.get(reverse('events:pull-list', args=[other.pk]))
                         .context['formset'].forms[0].fields)

    def test_the_event_page_has_gear_instead_of_services(self):
        self.allow('view_events', 'adjust_event_charges')
        self.line(quantity=4, unit_price=Decimal('10.00'))
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Gear rented out')
        self.assertContains(page, '$10.00 each a week, 2 weeks')
        self.assertNotContains(page, 'href="#services"')
        self.assertRedirects(self.client.get(reverse('events:services', args=[self.event.pk])),
                             reverse('events:pull-list', args=[self.event.pk]), fetch_redirect_response=False)

    def test_what_gear_costs_is_for_billing_and_whoever_keeps_the_pull_list(self):
        self.line(quantity=4, unit_price=Decimal('12.25'))
        url = reverse('events:detail', args=[self.event.pk])
        self.allow('view_events')
        page = self.client.get(url)
        self.assertContains(page, 'Uplight')  # the pull list itself is every member's
        self.assertNotContains(page, '12.25')
        self.assertNotContains(page, 'Gear total')
        for codename in ('view_event_billing', 'adjust_event_charges'):
            self.user.user_permissions.set(Permission.objects.filter(codename__in=['view_events', codename]))
            self.assertContains(self.client.get(url), '$12.25 each a week, 2 weeks')

    def told(self, page, data):
        """Whether the Treasurer was on each message that posting to one of the event's pages sent."""
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(reverse(page, args=[self.event.pk]), data).status_code, 302)
        return [(message.subject, ClubDetails().treasurer_email in message.bcc) for message in mail.outbox]

    def test_the_treasurer_hears_of_gear_copied_onto_a_reviewed_rental(self):
        self.allow('view_events', 'adjust_event_charges')
        source = Event2019Factory.create(event_name='Formal before', kind=self.kind)
        PullItem.objects.create(event=source, item='Speaker', unit_price=Decimal('10.00'))
        self.assertEqual(self.told('events:pull-list-copy', {'source': source.pk}), [('Event charges changed', False)])
        mark(self.event, approved=True, reviewed=True)
        self.event.save()
        self.assertEqual(self.told('events:pull-list-copy', {'source': source.pk}), [('Reviewed event edited', True)])
        self.assertEqual(self.event.pull_list.count(), 2)

    def test_the_treasurer_hears_of_a_reviewed_event_priced_again(self):
        self.allow('view_events', 'edit_event_fund')
        self.line(unit_price=Decimal('10.00'))
        pricing.freeze(self.event)
        self.assertEqual(self.told('events:reprice', {'reason': 'Kept longer'}), [('Event charges changed', False)])
        pricing.freeze(self.event)
        mark(self.event, approved=True, reviewed=True)
        self.event.save()
        self.assertEqual(self.told('events:reprice', {'reason': 'Kept longer'}), [('Reviewed event edited', True)])
        self.assertIn('Kept longer', mail.outbox[0].body)  # why, as typed on the form

    def test_a_rental_has_no_crew_reports_resources_or_survey_tabs(self):
        self.allow('view_events', 'adjust_event_charges', 'view_event_reports', 'view_posteventsurveyresults')
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        for tab in ('crew', 'reports', 'files', 'survey'):
            self.assertNotContains(page, 'href="#%s"' % tab)
            self.assertNotContains(page, 'id="%s"' % tab)
        # The pull list is on the Gear tab instead, once, and changing it comes back there
        self.assertContains(page, 'Pull list', count=1)
        self.assertRedirects(self.client.post(reverse('events:pull-list-add', args=[self.event.pk]),
                                              {'pull-quantity': 1, 'pull-item': 'Mixer'}),
                             reverse('events:detail', args=[self.event.pk]) + '#gear', fetch_redirect_response=False)
        concert = Event2019Factory.create(event_name='Concert', state=State.CONFIRMED)
        self.assertContains(self.client.get(reverse('events:detail', args=[concert.pk])), 'href="#crew"')

    def test_no_survey_goes_to_a_renter(self):
        ended = timezone.now() - datetime.timedelta(days=1)
        Event2019.objects.filter(pk=self.event.pk).update(
            state=State.HAPPENED, send_survey=True, datetime_start=ended - datetime.timedelta(days=7),
            datetime_end=ended, contact=self.user)
        self.assertNotIn(self.event, surveys.due())
        EventKind.objects.filter(pk=self.kind.pk).update(priced_by_gear=False)
        self.assertIn(self.event, surveys.due())

    def test_the_kinds_terms_are_on_its_quotes_and_bills(self):
        from pdfs.views import _event_html
        self.assertIn('responsible for all equipment', self.kind.quote_terms)
        self.assertIn('responsible for all equipment', _event_html(self.event))
        concert = Event2019Factory.create(event_name='Concert')
        self.assertNotIn('responsible for all equipment', _event_html(concert))

    def test_the_box_and_terms_are_in_the_admin(self):
        self.user.is_superuser = True
        self.user.save()
        page = self.client.get(reverse('admin:events_eventkind_change', args=[self.kind.pk]))
        self.assertContains(page, 'Rents out LNL&#x27;s gear')
        self.assertContains(page, 'Terms on quotes and bills')

    def test_a_new_rental_goes_on_to_its_gear(self):
        self.allow('adjust_event_charges')
        request = SimpleNamespace(user=self.user)
        self.assertEqual(_onward(request, self.event, True), reverse('events:pull-list', args=[self.event.pk]))
        other = Event2019Factory.create(event_name='Concert')
        self.assertEqual(_onward(request, other, True), reverse('events:services', args=[other.pk]))

    def test_copying_keeps_prices_only_on_a_priced_kind(self):
        self.line(quantity=4, unit_price=Decimal('10.00'), periods=3)
        again = Event2019Factory.create(event_name='Formal again', kind=self.kind)
        concert = Event2019Factory.create(event_name='Concert')
        copying.copy_pull_list(self.event, again)
        copying.copy_pull_list(self.event, concert)
        self.assertEqual([(line.unit_price, line.periods) for line in again.pull_list.all()], [(Decimal('10.00'), None)])
        self.assertEqual([line.unit_price for line in concert.pull_list.all()], [None])

    def test_copying_brings_no_prices_from_someone_who_may_not_set_them(self):
        self.line(quantity=4, unit_price=Decimal('10.00'))
        again = Event2019Factory.create(event_name='Formal again', kind=self.kind)
        copying.copy_pull_list(self.event, again, may_price=False)
        self.assertEqual([(line.quantity, line.unit_price) for line in again.pull_list.all()], [(4, None)])

    def test_only_whoever_sets_prices_copies_them(self):
        self.allow('view_events')
        LeadFactory.create(event=self.event, crew_chief=self.user)
        theirs = Event2019Factory.create(kind=self.kind)
        LeadFactory.create(event=theirs, crew_chief=self.user)
        PullItem.objects.create(event=theirs, item='Uplight', unit_price=Decimal('10.00'))
        for price in (None, Decimal('10.00')):
            self.told('events:pull-list-copy', {'source': theirs.pk})
            self.assertEqual(self.event.pull_list.latest('pk').unit_price, price)
            self.allow('adjust_event_charges')  # an officer

    def test_freezing_fixes_how_many_weeks(self):
        line = self.line(quantity=4, unit_price=Decimal('10.00'))
        whole = self.line(unit_price=Decimal('10.00'), per=PullItem.RENTAL)
        pricing.freeze(self.event)
        line.refresh_from_db()
        whole.refresh_from_db()
        self.assertEqual((line.periods, whole.periods), (2, None))

    def test_the_quote_has_a_gear_section(self):
        self.line(quantity=4, unit_price=Decimal('10.00'))
        sections = documents.snapshot(self.event)[0]['sections']
        self.assertEqual([(section['title'], section['covered']) for section in sections], [('Gear', False)])
        self.event.is_sga_funded = True
        self.assertTrue(documents.snapshot(self.event)[0]['sections'][0]['covered'])
        self.assertEqual(sections[0]['rows'][0]['unit'], '20.00')
        self.assertEqual(sections[0]['rows'][0]['total'], '80.00')


class OutAndBackTests(ViewTestCase):
    """A rental's pull list is ticked Out as the gear goes and Back as it returns (phase 2)."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'adjust_event_charges')))
        start = timezone.now() - datetime.timedelta(days=10)
        self.event = Event2019Factory.create(event_name='Formal', kind=EventKind.objects.get(name='Rental'),
                                             state=State.CONFIRMED, uses_new_discounts=True, datetime_start=start,
                                             datetime_end=start + datetime.timedelta(days=7))
        self.page = reverse('events:detail', args=[self.event.pk])

    def tick(self, row, **box):
        return self.client.post(reverse('events:pull-list-pulled', args=[row.event_id, row.pk]), box,
                                HTTP_ACCEPT='application/json')

    def test_out_then_back_keeps_what_went_out(self):
        row = PullItem.objects.create(event=self.event, quantity=4, item='Uplight')
        self.assertEqual(self.tick(row, pulled='1').json(), {'pulled': True})
        self.assertEqual(self.tick(row, returned='1').json(), {'returned': True})
        row.refresh_from_db()
        self.assertEqual((row.pulled, row.returned), (True, True))
        page = self.client.get(self.page)
        self.assertContains(page, '1 of 1 out, 1 back')
        self.assertNotContains(page, 'not back')

    def test_a_rental_past_its_return_says_what_isnt_back(self):
        PullItem.objects.create(event=self.event, quantity=4, item='Uplight', pulled=True)
        PullItem.objects.create(event=self.event, quantity=2, item='Speaker', pulled=True, returned=True)
        PullItem.objects.create(event=self.event, quantity=9, item='Cable')  # never went out
        page = self.client.get(self.page)
        self.assertEqual(page.context['tab_flags'], {'gear': '4 not back'})
        self.assertContains(page, 'Past its return and not back:')
        listed = self.client.get(reverse('events:list'), {'status': 'gear-out'})
        self.assertContains(listed, 'Formal')
        PullItem.objects.filter(item='Uplight').update(returned=True)
        self.assertEqual(self.client.get(self.page).context['tab_flags'], {})
        self.assertNotContains(self.client.get(reverse('events:list'), {'status': 'gear-out'}), 'Formal')

    def test_only_a_rental_has_a_back_box(self):
        concert = Event2019Factory.create(event_name='Concert', state=State.CONFIRMED)
        row = PullItem.objects.create(event=concert, item='Lift', pulled=True)
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        self.assertEqual(self.tick(row, returned='1').status_code, 403)
        self.assertNotIn('returned', self.client.get(reverse('events:pull-list', args=[concert.pk]))
                         .context['formset'].forms[0].fields)
        page = self.client.get(reverse('events:detail', args=[concert.pk]))
        self.assertContains(page, '1 of 1 pulled')
        self.assertNotContains(page, 'lnl-pull-back')

    def test_a_copy_starts_neither_out_nor_back(self):
        PullItem.objects.create(event=self.event, item='Uplight', pulled=True, returned=True)
        again = Event2019Factory.create(event_name='Formal again', kind=self.event.kind)
        copying.copy_pull_list(self.event, again)
        self.assertEqual([(row.pulled, row.returned) for row in again.pull_list.all()], [(False, False)])


class GearNotBackTests(TestCase):
    def test_gear_not_back_is_flagged_until_the_rental_is_closed_or_called_off(self):
        start = timezone.now() - datetime.timedelta(days=10)
        for state, flagged in ((State.CONFIRMED, True), (State.HAPPENED, True), (State.REVIEWED, True),
                               (State.CLOSED, False), (State.CANCELLED, False), (State.DECLINED, False)):
            rental = Event2019Factory.create(kind=EventKind.objects.get(name='Rental'), state=state,
                                             datetime_start=start, datetime_end=start + datetime.timedelta(days=7))
            PullItem.objects.create(event=rental, quantity=4, item='Uplight', pulled=True)
            self.assertEqual(progress.tab_flags(rental).get('gear'), '4 not back' if flagged else None, state)
