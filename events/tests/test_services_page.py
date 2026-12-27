"""The one page for an event's services, their extras and what the client said (``events.views.lines.services``)."""
from django.contrib.auth.models import Permission
from django.core import mail
from django.urls import reverse

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events.models import (Category, Extra, ExtraInstance, ExtraPrice, Pricelist, ServiceInstance, ServicePrice,
                           ServicePrompt)
from events.states import State

from .generators import LeadFactory, ServiceFactory, UserFactory
from .test_pricing import Priced


class ServicesPage(Priced, ViewTestCase):
    """An event with lights and a sound desk booked, and the helpers that send its services page."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'view_events', 'view_hidden_event', 'edit_event_text', 'adjust_event_charges')))
        self.mirror = Extra.objects.create(name='Mirror ball', cost=25, desc='', category=self.lighting, checkbox=True)
        ExtraPrice.objects.create(pricelist=self.list, extra=self.mirror, cost=25)
        self.rigging = Category.objects.create(name='Rigging')
        self.truss = Extra.objects.create(name='Truss', cost=40, desc='', category=self.rigging)
        ExtraPrice.objects.create(pricelist=self.list, extra=self.truss, cost=40)
        self.url = reverse('events:services', args=[self.event.pk])
        self.lines = {line.service_id: line for line in self.event.serviceinstance_set.all()}

    def data(self, **changes):
        """What the page sends as it opens, with ``changes``."""
        sent = {'extra_%d' % self.hazer.pk: 2}
        for category in Category.objects.all():
            sent.update({'new_%d-TOTAL_FORMS' % category.pk: 0, 'new_%d-INITIAL_FORMS' % category.pk: 0})
        for line in self.event.serviceinstance_set.all():
            sent['line_%d_service' % line.pk] = line.service_id
            sent['line_%d_detail' % line.pk] = line.detail
            sent['line_%d_order' % line.pk] = line.order
        sent.update(changes)
        return sent

    @staticmethod
    def adding(category, service, detail=''):
        """What the page sends when one service is added under ``category``."""
        prefix = 'new_%d' % category.pk
        return {prefix + '-TOTAL_FORMS': 1, prefix + '-0-service': service.pk, prefix + '-0-detail': detail}

    @staticmethod
    def grouped(parts):
        return [(part['category'], [row['line'].service for row in part['lines']],
                 [extra['extra'] for extra in part['extras']]) for part in parts]


class ServicesPageTests(ServicesPage):
    def test_every_category_shows_with_its_services_and_extras(self):
        page = self.client.get(self.url)
        parts = page.context['form'].parts()
        self.assertEqual(self.grouped(parts), [(self.lighting, [self.lights], [self.hazer, self.mirror]),
                                               (self.rigging, [], [self.truss]), (self.sound, [self.desk], [])])
        self.assertEqual([part['booked_extras'] for part in parts], [1, 0, 0])
        # Rigging has extras but no service on the price list, so nothing to add there
        self.assertEqual([part['new'] is not None for part in parts], [True, False, True])
        self.assertContains(page, 'Add a lighting service')
        self.assertContains(page, '$10.00')

    def test_with_only_the_text_the_page_has_what_is_booked(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='adjust_event_charges'))
        page = self.client.get(self.url)
        self.assertEqual([part['category'] for part in page.context['parts']], [self.lighting, self.sound])
        self.assertNotContains(page, self.hazer.name)
        self.assertContains(page, '>Save changes</button>')
        self.event.serviceinstance_set.all().delete()
        self.assertNotContains(self.client.get(self.url), '>Save changes</button>')

    def test_a_new_service_is_only_chosen_from_its_category(self):
        lighting = self.client.get(self.url).context['form'].parts()[0]['new']
        self.assertEqual(list(lighting.empty_form.fields['service'].queryset), [self.lights])
        answer = self.client.post(self.url, self.data(**self.adding(self.lighting, self.desk)))
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(self.event.serviceinstance_set.count(), 2)

    def test_a_service_only_changes_to_another_in_its_category(self):
        ServicePrice.objects.create(pricelist=self.list, service=ServiceFactory.create(category=self.sound), cost=80)
        offered = self.client.get(self.url).context['form'].fields['line_%d_service' % self.lines[self.lights.pk].pk]
        self.assertEqual(list(offered.queryset), [self.lights])

    def test_a_service_on_several_price_lists_can_still_be_saved(self):
        for name in ('FY24', 'FY25'):
            ServicePrice.objects.create(pricelist=Pricelist.objects.create(name=name), service=self.lights, cost=90)
        lights = self.lines[self.lights.pk]
        self.assertRedirects(self.client.post(self.url, self.data(**{'line_%d_detail' % lights.pk: 'Warm colors'})),
                             reverse('events:detail', args=[self.event.pk]) + '#services', fetch_redirect_response=False)
        lights.refresh_from_db()
        self.assertEqual(lights.detail, 'Warm colors')
        added = ServiceFactory.create(category=self.lighting)
        for pricelist in Pricelist.objects.all():
            ServicePrice.objects.create(pricelist=pricelist, service=added, cost=40)
        self.client.post(self.url, self.data(**self.adding(self.lighting, added)))
        self.assertTrue(self.event.serviceinstance_set.filter(service=added).exists())

    def test_services_keep_the_order_they_were_dragged_into(self):
        first, second = (ServiceInstance.objects.create(event=self.event, service=ServiceFactory.create(
            category=self.lighting)) for _ in range(2))
        lights = self.lines[self.lights.pk]
        self.client.post(self.url, self.data(**{'line_%d_order' % second.pk: 1, 'line_%d_order' % lights.pk: 2,
                                                'line_%d_order' % first.pk: 3}))
        lighting = self.client.get(self.url).context['form'].parts()[0]
        self.assertEqual([row['line'] for row in lighting['lines']], [second, lights, first])
        added = ServiceFactory.create(category=self.lighting)
        ServicePrice.objects.create(pricelist=self.list, service=added, cost=40)
        self.client.post(self.url, self.data(**self.adding(self.lighting, added)))
        lighting = self.client.get(self.url).context['form'].parts()[0]
        self.assertEqual(lighting['lines'][-1]['line'].service, added)

    def test_extras_are_counted_ticked_and_taken_away(self):
        self.client.post(self.url, self.data(**{'extra_%d' % self.hazer.pk: 3, 'extra_%d' % self.mirror.pk: 'on'}))
        self.assertEqual(sorted(self.event.extrainstance_set.values_list('extra__name', 'quant')),
                         [('Hazer', 3), ('Mirror ball', 1)])
        self.client.post(self.url, self.data(**{'extra_%d' % self.hazer.pk: 0}))
        self.assertEqual(list(self.event.extrainstance_set.values_list('extra__name', flat=True)), [])

    def test_a_booked_extra_keeps_its_category_when_the_service_is_removed(self):
        lights = self.lines[self.lights.pk]
        self.client.post(self.url, self.data(**{'line_%d_remove' % lights.pk: 'on'}))
        self.assertFalse(ServiceInstance.objects.filter(pk=lights.pk).exists())
        self.assertTrue(ExtraInstance.objects.filter(event=self.event, extra=self.hazer).exists())
        lighting = self.client.get(self.url).context['form'].parts()[0]
        self.assertEqual(self.grouped([lighting]), [(self.lighting, [], [self.hazer, self.mirror])])
        self.assertEqual(lighting['booked_extras'], 1)

    def test_changing_a_service_keeps_what_was_said_in_its_notes(self):
        desk = self.lines[self.desk.pk]
        mics = ServicePrompt.objects.create(service=self.desk, question='How many microphones?')
        desk.answers.create(prompt=mics, text='4')
        bigger = ServiceFactory.create(category=self.sound)
        ServicePrice.objects.create(pricelist=self.list, service=bigger, cost=80)
        ServicePrompt.objects.create(service=bigger, question='Monitors?')
        answer = self.client.post(self.url, self.data(**{'line_%d_service' % desk.pk: bigger.pk}))
        self.assertRedirects(answer, self.url)
        desk.refresh_from_db()
        self.assertEqual((desk.service, desk.detail, desk.answers.count()), (bigger, 'How many microphones? 4', 0))

    def test_an_answer_typed_as_the_service_changes_is_kept(self):
        desk = self.lines[self.desk.pk]
        mics = ServicePrompt.objects.create(service=self.desk, question='How many microphones?')
        desk.answers.create(prompt=mics, text='4')
        bigger = ServiceFactory.create(category=self.sound)
        ServicePrice.objects.create(pricelist=self.list, service=bigger, cost=80)
        self.client.post(self.url, self.data(**{
            'line_%d_service' % desk.pk: bigger.pk, 'line_%d_answer_%d' % (desk.pk, mics.pk): 'Seven'}))
        desk.refresh_from_db()
        self.assertEqual((desk.service, desk.detail), (bigger, 'How many microphones? Seven'))

    def test_a_service_booked_since_the_page_was_opened_keeps_its_notes(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='adjust_event_charges'))
        lights, desk = self.lines[self.lights.pk], self.lines[self.desk.pk]
        opened = {'line_%d_detail' % lights.pk: 'Warm colors'}  # no boxes for the desk
        mics = ServicePrompt.objects.create(service=self.desk, question='How many microphones?')
        desk.answers.create(prompt=mics, text='4')
        ServiceInstance.objects.filter(pk=desk.pk).update(detail='Quiet')
        self.assertEqual(self.client.post(self.url, opened).status_code, 302)
        for line in (lights, desk):
            line.refresh_from_db()
        self.assertEqual((lights.detail, desk.detail, desk.answers.get().text), ('Warm colors', 'Quiet', '4'))
        # A box that was sent empty is emptied
        self.client.post(self.url, {'line_%d_detail' % desk.pk: '', 'line_%d_answer_%d' % (desk.pk, mics.pk): ''})
        desk.refresh_from_db()
        self.assertEqual((desk.detail, desk.answers.count()), ('', 0))

    def test_an_extra_on_two_rows_shows_and_saves_as_one(self):
        ExtraInstance.objects.create(event=self.event, extra=self.hazer, quant=1)
        name = 'extra_%d' % self.hazer.pk
        self.assertEqual(self.client.get(self.url).context['form'][name].value(), 3)
        self.client.post(self.url, self.data(**{name: 3}))
        self.assertEqual(self.event.extrainstance_set.count(), 2)  # nothing was changed
        self.client.post(self.url, self.data(**{name: 5}))
        self.assertEqual(self.event.extrainstance_set.get().quant, 5)

    def test_a_new_service_is_added_and_its_questions_asked(self):
        projector = ServiceFactory.create(category=self.lighting)
        ServicePrice.objects.create(pricelist=self.list, service=projector, cost=40)
        ServicePrompt.objects.create(service=projector, question='Which screen?')
        answer = self.client.post(self.url, self.data(**self.adding(self.lighting, projector, 'Front of house')))
        self.assertRedirects(answer, self.url)
        self.assertTrue(self.event.serviceinstance_set.filter(service=projector, detail='Front of house').exists())
        self.assertContains(self.client.get(self.url), 'Which screen?')

    def test_saving_tells_the_vp_and_nothing_changed_tells_nobody(self):
        self.client.post(self.url, self.data())
        self.assertEqual(mail.outbox, [])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, self.data(**{'extra_%d' % self.hazer.pk: 5}))
        message, = mail.outbox
        self.assertIn('Fields changed: Services', message.body)

    def test_a_chief_who_subscribes_to_services_is_told(self):
        listening, other = UserFactory(email='listening@example.com'), UserFactory(email='other@example.com')
        for chief in (listening, other):
            LeadFactory(event=self.event, crew_chief=chief)
        UserPreferences.objects.create(user=listening, event_edited_field_subscriptions=['services'])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, self.data(**{'extra_%d' % self.hazer.pk: 5}))
        message, = mail.outbox
        self.assertIn('listening@example.com', message.bcc)
        self.assertNotIn('other@example.com', message.bcc)

    def test_someone_who_may_only_edit_the_text_answers_but_cant_change_charges(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='adjust_event_charges'))
        page = self.client.get(self.url)
        self.assertNotIn('line_%d_service' % self.lines[self.desk.pk].pk, page.context['form'].fields)
        self.assertEqual(page.context['form'].new_services, [])
        desk = self.lines[self.desk.pk]
        self.client.post(self.url, {'line_%d_detail' % desk.pk: 'Two mics', 'extra_%d' % self.hazer.pk: 9})
        desk.refresh_from_db()
        self.assertEqual(desk.detail, 'Two mics')
        self.assertEqual(self.event.extrainstance_set.get().quant, 2)

    def test_who_may_open_it(self):
        self.user.user_permissions.remove(*Permission.objects.filter(
            codename__in=('edit_event_text', 'adjust_event_charges')))
        self.assertOk(self.client.get(self.url), 403)
        self.user.user_permissions.add(Permission.objects.get(codename='adjust_event_charges'))
        self.event.state = State.CLOSED
        self.event.save()
        self.assertRedirects(self.client.get(self.url), reverse('events:detail', args=[self.event.pk]) + '#services',
                             fetch_redirect_response=False)

    def test_notes_keep_their_new_lines_and_links(self):
        desk = self.lines[self.desk.pk]
        self.assertContains(self.client.get(self.url), 'placeholder="Anything the crew should know. Paste a link')
        desk.detail = 'Two mics\nPlot: https://example.com/plot and [the rider](https://example.com/rider)'
        desk.save()
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, '<th scope="col">Notes</th>')
        self.assertContains(page, 'Two mics<br />')
        self.assertContains(page, '<a href="https://example.com/plot">https://example.com/plot</a>')
        self.assertContains(page, '<a href="https://example.com/rider">the rider</a>')

    def test_the_event_page_has_one_way_in_and_billing_has_none(self):
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, self.url, count=1)
        self.assertNotContains(page, reverse('events:extras', args=[self.event.pk]))
        self.assertNotContains(page, 'lnl-drag')  # services are put in order on the services page
        self.assertRedirects(self.client.get(reverse('events:extras', args=[self.event.pk])), self.url)

    def test_the_categories_are_listed_beside_the_page_and_a_service_is_removed_with_its_x(self):
        page = self.client.get(self.url)
        self.assertEqual([(section['key'], str(section['title'])) for section in page.context['sections']],
                         [('services-%d' % self.lighting.pk, 'Lighting'), ('services-%d' % self.rigging.pk, 'Rigging'),
                          ('services-%d' % self.sound.pk, 'Sound')])
        self.assertContains(page, '<a href="#services-%d" data-section="services-%d">Lighting</a>'
                            % (self.lighting.pk, self.lighting.pk), html=True)
        desk = self.lines[self.desk.pk]
        self.assertContains(page, 'aria-label="Remove %s">&times;</button>' % self.desk)
        self.assertContains(page, '<span class="lnl-row-flag"><input type="checkbox" name="line_%d_remove"' % desk.pk)
        self.assertNotContains(page, '>Remove</label>')
        self.assertContains(page, 'Save changes')

    def test_the_list_beside_the_page_counts_what_needs_fixing(self):
        desk = self.lines[self.desk.pk]
        page = self.client.post(self.url, self.data(**{'line_%d_service' % desk.pk: 999999}))
        self.assertEqual({str(section['title']): section['errors'] for section in page.context['sections']},
                         {'Lighting': 0, 'Rigging': 0, 'Sound': 1})


class ProjectionOnAnEventTests(ServicesPage):
    """Only films are projection's, so booking a projection service on anything else asks whether it is a film."""

    def setUp(self):
        super().setUp()
        from events.models import EventKind
        self.projection = Category.objects.create(name='Projection', is_projection=True)
        self.projector = ServiceFactory.create(category=self.projection)
        ServicePrice.objects.create(pricelist=self.list, service=self.projector, cost=50)
        self.film = EventKind.for_purpose(EventKind.Purpose.FILM)

    def said(self, event):
        answer = self.client.post(self.url, self.data(**self.adding(self.projection, self.projector)), follow=True)
        return [str(message) for message in answer.context['messages']]

    def test_an_event_that_books_projection_is_asked(self):
        said = self.said(self.event)
        self.assertTrue(any("isn't a film" in words and str(self.film) in words for words in said), said)

    def test_a_film_is_not_asked(self):
        self.event.kind = self.film
        self.event.save()
        self.assertFalse(any("isn't a film" in words for words in self.said(self.event)))

    def test_it_is_asked_once_not_on_every_save(self):
        self.said(self.event)
        answer = self.client.post(self.url, self.data(**{'extra_%d' % self.hazer.pk: 3}), follow=True)
        self.assertFalse(any("isn't a film" in str(message) for message in answer.context['messages']))
