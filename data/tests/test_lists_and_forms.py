"""
Phase 2 of the UI overhaul's second part (``docs/plans/ui-overhaul-2.md``): every long list pages the same way, every
form has a way out, the event lists sort by a column, and the bugs fixed with them (#329, #582, #724, #1033).
"""
import datetime

from django.contrib.auth.models import Permission
from django.core.paginator import Paginator
from django.template import Context, Template
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from data.templatetags.lnldb_tags import pager_context
from events.tests.generators import LeadFactory, Event2019Factory, UserFactory
from meetings.models import Meeting, MeetingType

from .util import ViewTestCase


def perms(user, *codenames):
    for codename in codenames:
        user.user_permissions.add(Permission.objects.get(codename=codename))


class SharedPagerTests(ViewTestCase):
    def render(self, page, query=''):
        request = RequestFactory().get('/' + query)
        return Template('{% load lnldb_tags %}{% pager page %}').render(Context({'request': request, 'page': page}))

    def test_go_to_page_and_the_ends(self):
        html = self.render(Paginator(range(100), 1).get_page(50), '?status=all&page=50')
        self.assertIn('Go to page', html)
        self.assertIn('max="100"', html)
        self.assertIn('href="?page=100&amp;status=all"', html)        # the last page, filters kept
        self.assertIn('href="?page=1&amp;status=all"', html)
        self.assertIn('name="status" value="all"', html)              # the box carries the filters

    def test_a_list_of_its_own_on_a_page_with_several(self):
        request = RequestFactory().get('/?page=2&hours=3')
        page = Paginator(range(5), 1).get_page(3)
        html = Template("{% load lnldb_tags %}{% pager page param='hours' at='worked' %}").render(
            Context({'request': request, 'page': page}))
        self.assertIn('href="?hours=4&amp;page=2#worked"', html)      # the other list stays on its page
        self.assertIn('action="#worked"', html)
        self.assertIn('name="hours"', html)

    def test_a_gap_of_one_page_is_that_page(self):
        def shown(number):
            page = Paginator(range(10), 1).get_page(number)
            return [link['number'] for link in pager_context(RequestFactory().get('/'), page)['links']]
        self.assertEqual(shown(5), [1, 2, 3, 4, 5, 6, 7, None, 10])
        self.assertEqual(shown(1), [1, 2, 3, None, 10])

    def test_one_page_draws_nothing(self):
        self.assertNotIn('lnl-pager', self.render(Paginator(range(3), 10).get_page(1)))

    def test_meeting_list_pages_by_query(self):
        perms(self.user, 'list_mtgs')
        kind = MeetingType.objects.create(name='GBM')
        for n in range(25):
            Meeting.objects.create(meeting_type=kind, datetime=timezone.now() - datetime.timedelta(days=n + 1))
        response = self.client.get(reverse('meetings:list'))
        self.assertContains(response, 'Go to page')
        self.assertEqual(self.client.get(reverse('meetings:list'), {'page': 3}).context['past'].number, 3)
        # The old /page/N/ address still works.
        self.assertEqual(self.client.get(reverse('meetings:list_bypage', args=[2])).context['past'].number, 2)


class EventListTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        perms(self.user, 'view_events')

    def test_all_goes_back_to_the_first_event(self):
        """ #1033: no dates chosen meant the last ten years only. """
        old = Event2019Factory.create(event_name='Ancient Gala', approved=True,
                                      datetime_start=timezone.now() - datetime.timedelta(days=365 * 20),
                                      datetime_end=timezone.now() - datetime.timedelta(days=365 * 20 - 1))
        response = self.client.get(reverse('events:list'), {'status': 'all'})
        self.assertIn(old, list(response.context['events']))
        perms(self.user, 'close_event')
        response = self.client.get(reverse('events:list'), {'status': 'closed', 'from': '2000-01-01'})
        self.assertOk(response)

    def test_column_headers_sort_and_say_which_way(self):
        Event2019Factory.create(event_name='Gala', approved=True)
        response = self.client.get(reverse('events:list'), {'status': 'upcoming', 'sort': 'datetime_start'})
        self.assertContains(response, 'aria-sort="ascending"')
        self.assertContains(response, 'sort=-datetime_start')         # clicking again reverses it
        self.assertContains(response, 'data-label="Location"')         # labels for the phone layout

    def test_needs_a_chief_starts_with_804s_columns(self):
        response = self.client.get(reverse('events:list'), {'status': 'needs-chief'})
        self.assertContains(response, 'data-lnl-columns-hidden="state,num_ccs"')


class FormCancelTests(ViewTestCase):
    def test_editing_an_event_can_be_left(self):
        """ #329: a way back to the event without saving. """
        event = Event2019Factory.create(event_name='Gala')
        perms(self.user, 'view_events', 'edit_event_text', 'edit_event_times', 'edit_event_text')
        perms(self.user, *[p.codename for p in Permission.objects.filter(content_type__app_label='events',
                                                                          codename__startswith='edit_event')])
        response = self.client.get(reverse('events:edit', args=[event.pk]))
        self.assertContains(response, 'class="btn btn-outline-secondary lnl-form-cancel" href="%s"'
                            % reverse('events:detail', args=[event.pk]))

    def test_form_back_prefers_what_the_view_says(self):
        from data.templatetags.lnldb_tags import form_back
        event = Event2019Factory.create(event_name='Gala')
        self.assertEqual(form_back({'back_url': '/x/', 'event': event}), '/x/')
        self.assertEqual(form_back({'event': event}), reverse('events:detail', args=[event.pk]))
        self.assertEqual(form_back({'event': 'Just a name'}), '')


class CrewHoursTests(ViewTestCase):
    def test_one_person_only_where_that_form_works(self):
        """ #582: for 2019-style events the one-person form sent you to the bulk page. """
        new = Event2019Factory.create(event_name='New Gala')
        LeadFactory.create(event=new, crew_chief=self.user)
        response = self.client.get(reverse('my:hours-list', args=[new.pk]))
        self.assertNotContains(response, reverse('my:hours-new', args=[new.pk]))
        self.assertContains(response, 'Add hours')


class ProjectionistOnProfileTests(ViewTestCase):
    def test_level_shows_with_permission(self):
        """ #724 """
        from projection.models import PitInstance, PITLevel, Projectionist
        member = UserFactory.create(password='x', first_name='Pat')
        pro = Projectionist.objects.create(user=member)
        level = PITLevel.objects.create(name_short='P3', name_long='PIT3', ordering=3)
        PitInstance.objects.create(projectionist=pro, pit_level=level, valid=True, created_on=timezone.localdate())
        perms(self.user, 'view_user')
        url = reverse('accounts:detail', args=[member.pk])
        self.assertNotContains(self.client.get(url), 'Projectionist</th>')
        perms(self.user, 'view_pits')
        self.assertContains(self.client.get(url), 'PIT3')
