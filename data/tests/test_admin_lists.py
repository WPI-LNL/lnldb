"""The admin's lists, a price list's page and a superuser's page load what their rows are named after with the rows, not
one row at a time."""
import datetime
from itertools import count

from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils import timezone

from access.models import BoxEvent, KeyRing, TempCard
from accounts.models import Radio, RadioChange, RadioMove
from data.tests.util import ViewTestCase
from events.models import (CCReport, ClientCategory, Extra, ExtraInstance, ExtraPrice, Hours, OfficeHour, Pricelist, Quote,
                           ServicePrice, SurveyResponse, Term)
from events.tests.generators import (CategoryFactory, CCReportFactory, Event2019Factory, LocationFactory, OrgFactory,
                                     ServiceFactory, UserFactory)
from finance.models import RuleOverride
from projection.models import FilmShowing


class AdminListTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.number = count(1)

    def holds(self, model, make):
        """ The model's list asks the database no more as it grows. ``make(n)`` makes its n-th row. """
        with self.subTest(model=model.__name__):
            self.assertQueriesHold(
                reverse('admin:%s_%s_changelist' % (model._meta.app_label, model._meta.model_name)),
                lambda rows: [make(next(self.number)) for _ in range(rows)])

    def test_events_lists_ask_no_more_as_they_grow(self):
        noon, one = datetime.time(12), datetime.time(13)
        lighting = CategoryFactory.create(name='Lighting')
        self.holds(Hours, lambda n: Hours.objects.create(event=Event2019Factory.create(), user=UserFactory.create(), hours=1))
        self.holds(CCReport, lambda n: CCReportFactory.create(event=Event2019Factory.create(), crew_chief=UserFactory.create()))
        self.holds(Quote, lambda n: Quote.objects.create(event=Event2019Factory.create(), html='Quote'))
        self.holds(SurveyResponse, lambda n: SurveyResponse.objects.create(
            event=Event2019Factory.create(), person=UserFactory.create()))
        self.holds(ExtraInstance, lambda n: ExtraInstance.objects.create(
            event=Event2019Factory.create(), quant=1, frozen_unit_price=5,
            extra=Extra.objects.create(name='Extra %d' % n, cost=5, category=lighting)))
        self.holds(OfficeHour, lambda n: OfficeHour.objects.create(
            officer=UserFactory.create(), day=1, hour_start=noon, hour_end=one, location=LocationFactory.create(),
            term=Term.objects.create(term='A', year=2100 + n, classes_start=datetime.date(2100 + n, 8, 25),
                                     classes_end=datetime.date(2100 + n, 10, 14))))

    def test_clients_read_their_categories_once(self):
        self.holds(OrgFactory._meta.model, lambda n: OrgFactory.create(
            name='Client %d' % n, user_in_charge=UserFactory.create(),
            category=ClientCategory.objects.create(name='Category %d' % n)))

    def test_an_extras_price_is_still_its_price_lists(self):
        prices = Pricelist.objects.create(name='FY27')
        extra = Extra.objects.create(name='Mirror ball', cost=5, category=CategoryFactory.create(name='Lighting'))
        ExtraPrice.objects.create(pricelist=prices, extra=extra, cost=8)
        ExtraInstance.objects.create(event=Event2019Factory.create(pricelist=prices), extra=extra, quant=1)
        self.assertContains(self.client.get(reverse('admin:events_extrainstance_changelist')), 'Mirror ball ($8.00)')

    def test_a_price_list_reads_what_it_prices_once(self):
        prices = Pricelist.objects.create(name='FY27')
        self.assertQueriesHold(reverse('admin:events_pricelist_change', args=[prices.pk]), lambda rows: [
            ServicePrice.objects.create(pricelist=prices, service=ServiceFactory.create(), cost=100) for _ in range(rows)])

    def test_a_superusers_permissions_come_with_their_models(self):
        kinds = iter(ContentType.objects.all())
        self.assertQueriesHold(
            reverse('admin:accounts_superuser_change', args=[UserFactory.create().pk]),
            lambda rows: [Permission.objects.create(name='Extra', codename='extra_%d' % n, content_type=next(kinds))
                          for n in range(rows)])

    def test_radio_lists_ask_no_more_as_they_grow(self):
        def radio(n):
            return Radio.objects.create(name='Radio %d' % n, owner=UserFactory.create(), holder=UserFactory.create())
        self.holds(Radio, radio)
        for log in (RadioChange, RadioMove):
            self.holds(log, lambda n: log.objects.create(
                kind=log.KINDS[0][0], radio=radio(n), by=UserFactory.create(), to=UserFactory.create()))

    def test_card_and_key_lists_ask_no_more_as_they_grow(self):
        def ring(n):
            return KeyRing.objects.create(label='Ring %d' % n, owner=UserFactory.create(), holder=UserFactory.create())
        self.holds(TempCard, lambda n: TempCard.objects.create(label='Card %d' % n, holder=UserFactory.create()))
        self.holds(KeyRing, ring)
        self.holds(BoxEvent, lambda n: BoxEvent.objects.create(
            kind=BoxEvent.OUT, ring=ring(n), by=UserFactory.create(), to=UserFactory.create()))

    def test_overrides_and_film_showings_ask_no_more_as_they_grow(self):
        event = ContentType.objects.get(app_label='events', model='baseevent')
        self.holds(RuleOverride, lambda n: RuleOverride.objects.create(
            content_type=event, object_id=n, rule='a-rule', message='Said', reason='Because',
            created_by=UserFactory.create(), created_on=timezone.now()))
        self.holds(FilmShowing, lambda n: FilmShowing.objects.create(title='Film %d' % n, format=ServiceFactory.create()))
