"""The public API: what each endpoint answers and leaves out, with no login."""
from unittest import mock

from data.tests.util import ViewTestCase
from django.db import connection
from django.test.client import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls.base import reverse
from django.contrib.auth.models import Group
from django.contrib.sites.shortcuts import get_current_site
from django.utils import timezone
import datetime
import os
import re

from accounts.models import Officer
from events.tests.generators import UserFactory, Event2019Factory, term_around
from events.models import OfficeHour, Building, Location, Term
from data.models import Notification, ResizedRedirect
import zoneinfo
import logging


logging.disable(logging.WARNING)


class APIViewTest(ViewTestCase):

    def test_officer_endpoint(self):
        # Test that we get 404 when there are no officers
        self.assertOk(self.client.get("/api/v1/officers"), 404)

        # Test that we see all officers and not normal user (will require user to have title)
        Officer.objects.create(user=self.user, title="President")
        self.user.first_name = "Test"
        self.user.last_name = "User"
        self.user.save()

        officer = Group.objects.create(name="Officer")
        officer.user_set.add(self.user)

        user2 = UserFactory.create(password="123", first_name="Other", last_name="Officer")
        UserFactory.create(password="456")
        officer.user_set.add(user2)

        self.assertEqual(self.client.get("/api/v1/officers").content.decode('utf-8'),
                         '[{"title":"President","name":"Test User"}]')

        Officer.objects.create(user=user2, title="Vice President")

        self.assertEqual(self.client.get("/api/v1/officers").content.decode('utf-8'),
                         '[{"title":"President","name":"Test User"},{"title":"Vice President","name":"Other Officer"}]')

        # A deactivated account is still in its group, and isn't on the website
        user2.is_active = False
        user2.save()
        self.assertNotContains(self.client.get("/api/v1/officers"), 'Vice President')
        user2.is_active = True
        user2.save()

        # Test that we can get a specific officer's info (based on title)
        self.assertEqual(self.client.get("/api/v1/officers?title=president").content.decode('utf-8'),
                         '[{"title":"President","name":"Test User"}]')

        # Test that we can get a specific officer's info (based on name) - If both parameters, results must match both
        self.assertEqual(self.client.get("/api/v1/officers?first_name=test&last_name=user").content.decode('utf-8'),
                         '[{"title":"President","name":"Test User"}]')

        # Test additional custom options
        self.user.class_year = 2020
        self.user.save()

        self.assertEqual(self.client.get("/api/v1/officers?title=president&options=class_year").content.decode('utf-8'),
                         '[{"title":"President","name":"Test User","class_year":2020}]')

    def test_hour_viewset(self):
        user2 = UserFactory.create(password="123")
        Officer.objects.create(user=self.user, title="President")
        Officer.objects.create(user=user2, title="Vice President")
        term = term_around(timezone.localdate(), test=self)

        # Test that no content returns a 204
        self.assertOk(self.client.get("/api/v1/office-hours"), 204)

        # Test that we can get all office hours
        start_time = timezone.now()
        end_time = timezone.now() + timezone.timedelta(hours=1)
        building = Building.objects.create(name="Campus Center", shortname="CC")
        location = Location.objects.create(name="CC Office", building=building)
        location2 = Location.objects.create(name="Mail Room", building=building)
        hour1 = OfficeHour.objects.create(term=term, officer=self.user, day=1, location=location,
                                          hour_start=start_time.time(), hour_end=end_time.time())
        hour2 = OfficeHour.objects.create(term=term, officer=user2, day=3, location=location2,
                                          hour_start=start_time.time(), hour_end=end_time.time())

        self.assertEqual(self.client.get("/api/v1/office-hours").content.decode('utf-8'),
                         '[{"officer":"President","day":1,"location":"CC Office","hour_start":"' +
                         str(start_time.time()) + '","hour_end":"' + str(end_time.time()) +
                         '"},{"officer":"Vice President","day":3,"location":"Mail Room","hour_start":"' +
                         str(start_time.time()) + '","hour_end":"' + str(end_time.time()) + '"}]')

        # Test that we can get office hours for a specific officer
        self.assertEqual(self.client.get("/api/v1/office-hours?officer=president").content.decode('utf-8'),
                         '[{"officer":"President","day":1,"location":"CC Office","hour_start":"' +
                         str(start_time.time()) + '","hour_end":"' + str(end_time.time()) + '"}]')

        # Test that we can filter office hours by the day
        self.assertEqual(self.client.get("/api/v1/office-hours?day=3").content.decode('utf-8'),
                         '[{"officer":"Vice President","day":3,"location":"Mail Room","hour_start":"' +
                         str(start_time.time()) + '","hour_end":"' + str(end_time.time()) + '"}]')

        # Test that we can filter office hours by location
        self.assertEqual(self.client.get("/api/v1/office-hours?location=office").content.decode('utf-8'),
                         '[{"officer":"President","day":1,"location":"CC Office","hour_start":"' +
                         str(start_time.time()) + '","hour_end":"' + str(end_time.time()) + '"}]')

        # Test that we can get office hours that start at a certain time (exact match)
        start_time = timezone.datetime.strptime('13:30', '%H:%M').replace(tzinfo=zoneinfo.ZoneInfo('US/Eastern'))
        end_time = timezone.datetime.strptime('15:30', '%H:%M').replace(tzinfo=zoneinfo.ZoneInfo('US/Eastern'))

        # Ensure that only 1 result will appear in the tests below
        hour1.hour_start = start_time + timezone.timedelta(hours=3)
        hour1.hour_end = end_time + timezone.timedelta(hours=2)
        hour2.hour_start = start_time + timezone.timedelta(hours=3)
        hour2.hour_end = end_time + timezone.timedelta(hours=2)
        hour1.save()
        hour2.save()

        OfficeHour.objects.create(term=term, officer=self.user, day=4, location=location,
                                  hour_start=start_time.time(), hour_end=end_time.time())

        self.assertEqual(self.client.get("/api/v1/office-hours?start=13:30:00").content.decode('utf-8'),
                         '[{"officer":"President","day":4,"location":"CC Office","hour_start":"13:30:00",'
                         '"hour_end":"15:30:00"}]')

        # Test that we can get office hours that end at a certain time (exact match)
        self.assertEqual(self.client.get("/api/v1/office-hours?end=15:30:00").content.decode('utf-8'),
                         '[{"officer":"President","day":4,"location":"CC Office","hour_start":"13:30:00",'
                         '"hour_end":"15:30:00"}]')

        # Test that if both start and end times are provided the result contains entries that overlap with those times
        self.assertEqual(self.client.get("/api/v1/office-hours?start=13:00:00&end=14:00:00").content.decode('utf-8'),
                         '[{"officer":"President","day":4,"location":"CC Office","hour_start":"13:30:00",'
                         '"hour_end":"15:30:00"}]')

    def test_office_hours_are_only_this_terms_and_only_exec(self):
        term = term_around(timezone.localdate(), test=self)
        before = term.classes_start - datetime.timedelta(days=200)
        last = Term.objects.create(term='D', year=before.year, classes_start=before,
                                   classes_end=before + datetime.timedelta(days=50))
        former = UserFactory.create(password="123")
        Officer.objects.create(user=self.user, title="President")
        location = Location.objects.create(name="CC Office", building=Building.objects.create(name="Campus Center"))
        for officer, when in ((self.user, term), (self.user, last), (former, term), (self.user, None)):
            OfficeHour.objects.create(term=when, officer=officer, day=2, location=location, hour_start=datetime.time(10),
                                      hour_end=datetime.time(11))
        found = self.client.get("/api/v1/office-hours").json()
        self.assertEqual([(hour['officer'], hour['day']) for hour in found], [("President", 2)])

    def test_notification_viewset(self):
        # Test that we get 204 response when no notifications exist
        self.assertOk(self.client.get("/api/v1/notifications?project_id=LNL&page_id=/"), 204)

        expired = timezone.datetime.strptime("2020-01-01T00:00:00Z", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        not_expired = timezone.now() + timezone.timedelta(days=15)
        not_expired = timezone.datetime.strptime(not_expired.strftime("%Y-%m-%dT%H:%M:%SZ"), "%Y-%m-%dT%H:%M:%SZ")\
            .replace(tzinfo=datetime.timezone.utc)

        # Class I notification (see docs)
        Notification.objects.create(title="Test Notification", message="Some test text", format="notification",
                                    type="advisory", dismissible=False, target="All", expires=expired)
        # Class II notification (see docs)
        Notification.objects.create(title="Another Test Notification", message="Some test text", format="alert",
                                    type="info", dismissible=True, target="All", expires=not_expired)
        # Class III notification (see docs)
        Notification.objects.create(title="Third Notification", message="Some test text", format="notification",
                                    type="warning", dismissible=True, target="events", expires=not_expired)

        # Test that failing to include Project ID results in an error
        self.assertOk(self.client.get("/api/v1/notifications"), 404)

        # Test that failing to include Page ID results in an error
        self.assertOk(self.client.get("/api/v1/notifications?project_id=LNL"), 400)

        # Test that default configuration returns notifications with a target of "all" (and leaves out expired ones)
        default_response = [{"id": "LNLWN-2", "class": 2, "format": "alert", "type": "info", "expires": not_expired,
                             "title": "Another Test Notification", "message": "Some test text"}]
        self.assertEqual(self.client.get("/api/v1/notifications?project_id=LNL&page_id=/").data, default_response)

        # Test directory matching
        dir_response = [{"id": "LNLWN-2", "class": 2, "format": "alert", "type": "info", "expires": not_expired,
                         "title": "Another Test Notification", "message": "Some test text"},
                        {"id": "LNLWN-3", "class": 3, "format": "notification", "type": "warning",
                         "expires": not_expired, "title": "Third Notification", "message": "Some test text"}]
        self.assertEqual(self.client.get("/api/v1/notifications", {"project_id": "LNL", "page_id": "/events/index.html",
                                                                   "directory": "/events"}).data, dir_response)

        self.assertEqual(self.client.get("/api/v1/notifications",
                                         {"project_id": "LNL", "page_id": "/meetings/index.html",
                                          "directory": "/meetings"}).data, default_response)

    def test_events_endpoint(self):
        # Test that we get 204 response if no events can be found matching query
        self.assertOk(self.client.get("/api/v1/events"), 204)

        building = Building.objects.create(name="Campus Center", shortname="CC")
        location1 = Location.objects.create(name="CC Office", building=building)
        location2 = Location.objects.create(name="Dunkin Donuts", building=building)
        now = timezone.now().replace(microsecond=0)
        time_past = timezone.now() + timezone.timedelta(hours=-1)
        time_past = time_past.replace(microsecond=0)
        time_future = timezone.now() + timezone.timedelta(hours=1)
        time_future = time_future.replace(microsecond=0)

        Event2019Factory.create(event_name="Test Event", location=location1, datetime_start=now,
                                datetime_end=time_future, description="An event", approved=True)
        Event2019Factory.create(event_name="Another Event", location=location2, datetime_start=time_past,
                                datetime_end=time_future, approved=True)
        Event2019Factory.create(event_name="Past Event", location=location1, datetime_start=time_past,
                                datetime_end=time_past, approved=True)

        now_str = timezone.localtime(now).strftime("%Y-%m-%dT%H:%M:%S%z")
        time_past_str = timezone.localtime(time_past).strftime("%Y-%m-%dT%H:%M:%S%z")
        time_future_str = timezone.localtime(time_future).strftime("%Y-%m-%dT%H:%M:%S%z")

        # Default response should be just the events that are not over yet (the factory makes them Public)
        default_response = '[{"id":1,"event_name":"Test Event","description":"An event","location":"CC Office",' \
                           '"datetime_start":"' + now_str + '","datetime_end":"' + time_future_str + '","time_unknown":false},' \
                           '{"id":2,"event_name":"Another Event","description":null,"location":"Dunkin Donuts",' \
                           '"datetime_start":"' + time_past_str + '","datetime_end":"' + time_future_str + '","time_unknown":false}]'

        self.assertEqual(self.client.get("/api/v1/events").content.decode('utf-8'), default_response)

        # Test filter by name
        name_response = '[{"id":1,"event_name":"Test Event","description":"An event","location":"CC Office",' \
                        '"datetime_start":"' + now_str + '","datetime_end":"' + time_future_str + '","time_unknown":false}]'

        self.assertEqual(self.client.get("/api/v1/events", {"name": "test"}).content.decode('utf-8'), name_response)

        # Test filter by location
        location_response = '[{"id":2,"event_name":"Another Event","description":null,"location":"Dunkin Donuts",' \
                            '"datetime_start":"' + time_past_str + '","datetime_end":"' + time_future_str + '","time_unknown":false}]'

        self.assertEqual(self.client.get("/api/v1/events", {"location": "dunkin"}).content.decode('utf-8'),
                         location_response)
        # A word in the building's name finds every place in it, past events too, in one query however many places
        with CaptureQueriesContext(connection) as queries:
            found = self.client.get("/api/v1/events", {"location": "campus"}).json()
        self.assertEqual(([event['id'] for event in found], len(queries)), ([1, 2, 3], 1))
        self.assertOk(self.client.get("/api/v1/events", {"location": "nowhere"}), 204)

        # Test filter by start or end time (match)
        start = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        end = time_future.strftime("%Y-%m-%dT%H:%M:%SZ")

        self.assertEqual(self.client.get("/api/v1/events", {"start": start}).content.decode('utf-8'), name_response)
        self.assertEqual(self.client.get("/api/v1/events", {"end": end}).content.decode('utf-8'), default_response)

        # Test both start and end time
        time_response = '[{"id":2,"event_name":"Another Event","description":null,"location":"Dunkin Donuts",' \
                        '"datetime_start":"' + time_past_str + '","datetime_end":"' + time_future_str + '","time_unknown":false},' \
                        '{"id":3,"event_name":"Past Event","description":null,"location":"CC Office",' \
                        '"datetime_start":"' + time_past_str + '","datetime_end":"' + time_past_str + '","time_unknown":false}]'

        self.assertEqual(self.client.get("/api/v1/events", {"start": str(time_past + timezone.timedelta(hours=-1)),
                                                            "end": str(now + timezone.timedelta(minutes=-1))}
                                         ).content.decode('utf-8'), time_response)
        self.assertEqual(self.client.get("/api/v1/events",
                                         {"start": str(now), "end": str(time_future + timezone.timedelta(hours=1))}
                                         ).content.decode('utf-8'), default_response)

        # Test getting an event by its ID
        self.assertEqual(self.client.get("/api/v1/events", {"id": "1"}).content.decode('utf-8'), name_response)

    def test_sitemap_endpoint(self):
        # Check that we get 204 if there are no redirects to return
        self.assertOk(self.client.get('/api/v1/sitemap'), 204)

        request = RequestFactory()
        main_site = get_current_site(request)
        ResizedRedirect.objects.create(site=main_site, old_path='/test/', new_path=reverse('home'))
        ResizedRedirect.objects.create(name='Welcome Page', site=main_site, old_path='/test2/',
                                       new_path=reverse('home'), sitemap=True)

        # Only the redirects marked for the sitemap; the static website reads these for its "Redirects" links
        redirects_only = '[{"title":"Welcome Page","path":"test2/","category":"Redirects"}]'
        self.assertEqual(self.client.get('/api/v1/sitemap').content.decode('utf-8'), redirects_only)
        self.assertEqual(self.client.get('/api/v1/sitemap', {'type': 'redirect'}).content.decode('utf-8'),
                         redirects_only)

        # Custom pages moved to the static website: asking for pages, or for a category, finds nothing
        self.assertOk(self.client.get('/api/v1/sitemap', {'type': 'page'}), 204)
        self.assertOk(self.client.get('/api/v1/sitemap', {'category': 'Events'}), 204)


class ShapeTests(ViewTestCase):
    """What the website reads, pinned before the serializers and the events filter were rewritten: none of it may change."""

    def test_a_notice_has_one_of_three_classes(self):
        from api.serializers import NotificationSerializer
        later = timezone.now() + timezone.timedelta(days=1)
        for target, dismissible, kind, expected in (
                ('All', True, 'alert', 2), ('all', True, 'alert', 2), ('ALL', True, 'alert', 2), ('All', False, 'alert', 1),
                ('All', True, 'notification', 1), ('all', False, 'notification', 1),
                ('events', True, 'notification', 3), ('events', True, 'alert', 3), ('events', False, 'alert', 2)):
            notice = Notification(pk=7, title='T', message='M', format=kind, type='info', dismissible=dismissible,
                                  target=target, expires=later)
            self.assertEqual(NotificationSerializer().to_representation(notice), {
                'id': 'LNLWN-7', 'class': expected, 'format': kind, 'type': 'info', 'expires': later, 'title': 'T',
                'message': 'M'}, (target, dismissible, kind))

    def test_an_officer_has_a_title_and_a_name_and_only_the_options_asked_for(self):
        Group.objects.create(name='Officer').user_set.add(self.user)
        Officer.objects.create(user=self.user, title='President')
        for options, keys in ((None, ['title', 'name']), ('', ['title', 'name']), ('img', ['title', 'name', 'img']),
                              ('class_year', ['title', 'name', 'class_year']),
                              ('class_year,img', ['title', 'name', 'img', 'class_year']),
                              ('nonsense', ['title', 'name']), ('title', ['title', 'name'])):
            found = self.client.get('/api/v1/officers', {} if options is None else {'options': options}).json()
            self.assertEqual([list(row) for row in found], [keys], options)

    def test_an_id_wins_over_every_other_filter_and_any_filter_brings_back_past_events(self):
        now = timezone.now().replace(microsecond=0)
        place = Location.objects.create(name='Example Room', building=Building.objects.create(name='Example Hall',
                                                                                             shortname='EH'))
        past = Event2019Factory.create(event_name='Past Show', location=place, approved=True,
                                       datetime_start=now - timezone.timedelta(days=3),
                                       datetime_end=now - timezone.timedelta(days=2))
        coming = Event2019Factory.create(event_name='Coming Show', location=place, approved=True,
                                         datetime_start=now + timezone.timedelta(days=2),
                                         datetime_end=now + timezone.timedelta(days=3))

        def ids(**asked):
            response = self.client.get('/api/v1/events', asked)
            return [row['id'] for row in response.json()] if response.status_code == 200 else response.status_code
        self.assertEqual(ids(), [coming.pk])
        self.assertEqual(ids(name='show'), [past.pk, coming.pk])
        self.assertEqual(ids(location='example'), [past.pk, coming.pk])
        self.assertEqual(ids(id=past.pk, name='coming', location='nowhere', start='nonsense'), [past.pk])
        self.assertEqual(ids(name='show', start=str(past.datetime_start)), [past.pk])
        self.assertEqual(ids(name='show', end=str(coming.datetime_end)), [coming.pk])
        self.assertEqual(ids(start=str(now), end=str(now + timezone.timedelta(days=5))), [coming.pk])
        self.assertEqual(ids(name='', location='', start='', end=''), [coming.pk])
        self.assertEqual(ids(name='nothing like it'), 204)
        # An end time alone is a filter too: the event that ended then, past or not
        self.assertEqual(ids(end=str(past.datetime_end)), [past.pk])
        self.assertEqual(ids(end=str(coming.datetime_end)), [coming.pk])

    def test_an_officer_read_without_a_request_has_every_field(self):
        from api.serializers import OfficerSerializer
        self.user.class_year = 2027
        self.user.save()
        officer = Officer.objects.create(user=self.user, title='President')
        self.assertEqual(dict(OfficerSerializer(officer).data),
                         {'title': 'President', 'name': self.user.name, 'img': None, 'class_year': 2027})


class AskingWronglyTests(ViewTestCase):
    def test_a_value_that_makes_no_sense_is_a_bad_request(self):
        for address in ('/api/v1/events?id=abc', '/api/v1/events?id=' + '9' * 23, '/api/v1/events?start=abc', '/api/v1/events?start=abc&end=2027-01-01',
                        '/api/v1/office-hours?day=x', '/api/v1/office-hours?start=x'):
            self.assertEqual(self.client.get(address, follow=True).status_code, 400, address)

    def test_more_officers_and_hours_take_no_more_queries(self):
        exec_group, term = Group.objects.create(name='Officer'), term_around(timezone.localdate(), test=self)
        office = Location.objects.create(name="Office", building=Building.objects.create(name="Example Hall"))

        def officers(n):
            for person in UserFactory.create_batch(n):
                exec_group.user_set.add(person)
                Officer.objects.create(user=person, title='Officer %d' % person.pk)
                OfficeHour.objects.create(term=term, officer=person, day=2, location=office,
                                          hour_start=datetime.time(10), hour_end=datetime.time(11))
        for address in ('/api/v1/officers', '/api/v1/office-hours'):
            with self.subTest(address=address):
                self.assertQueriesHold(address, officers)

    def test_more_events_take_no_more_queries(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get('/api/v1/events', {'name': 'Show'}, follow=True))
            return len(queries)
        Event2019Factory.create(event_name='Show', state='confirmed')
        one = count()
        Event2019Factory.create_batch(3, event_name='Show', state='confirmed')
        self.assertEqual(count(), one)

    def test_one_answer_holds_at_most_the_first_events(self):
        from api import views
        Event2019Factory.create_batch(3, event_name='Show', state='confirmed')
        with mock.patch.object(views, 'MOST_EVENTS', 2):
            answer = self.client.get('/api/v1/events', {'name': 'Show'}, follow=True)
        self.assertEqual(len(answer.json()), 2)


class UnchangedAnswerTests(ViewTestCase):
    """An answer the caller already has is not sent again. The caller still asks every time, so nothing it shows is old."""

    def officer(self, title):
        person = UserFactory.create(first_name='Sam', last_name=title)
        Group.objects.get_or_create(name='Officer')[0].user_set.add(person)
        return Officer.objects.create(user=person, title=title)

    def test_the_same_answer_comes_back_as_not_modified_and_a_changed_one_whole(self):
        self.officer('President')
        first = self.client.get('/api/v1/officers')
        self.assertOk(first)
        again = self.client.get('/api/v1/officers', HTTP_IF_NONE_MATCH=first['ETag'])
        self.assertEqual((again.status_code, again.content, again['ETag']), (304, b'', first['ETag']))
        self.officer('Treasurer')
        changed = self.client.get('/api/v1/officers', HTTP_IF_NONE_MATCH=first['ETag'])
        self.assertOk(changed)
        self.assertIn(b'Treasurer', changed.content)
        self.assertNotEqual(changed['ETag'], first['ETag'])

    def test_a_browser_that_takes_compressed_answers_gets_the_same(self):
        """The middleware that compresses marks the tag as weak, which is what a browser then sends back."""
        for number in range(12):
            self.officer('Officer %d' % number)
        first = self.client.get('/api/v1/officers', HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(first['Content-Encoding'], 'gzip')
        self.assertTrue(first['ETag'].startswith('W/"'), first['ETag'])
        again = self.client.get('/api/v1/officers', HTTP_ACCEPT_ENCODING='gzip', HTTP_IF_NONE_MATCH=first['ETag'])
        self.assertEqual((again.status_code, again.content), (304, b''))

    def test_every_endpoint_is_asked_each_time_and_says_when_nothing_changed(self):
        term_around(timezone.localdate(), test=self)
        self.officer('President')
        for address in ('/api/v1/officers', '/api/v1/office-hours', '/api/v1/meetings', '/api/v1/events',
                        '/api/v1/notifications?project_id=LNL&page_id=home', '/api/v1/sitemap'):
            with self.subTest(address=address):
                first = self.client.get(address)
                self.assertIn(first.status_code, (200, 204))
                # Never kept without asking: a change to office hours shows on the website at once.
                self.assertEqual(first['Cache-Control'], 'no-cache')
                self.assertEqual(self.client.get(address, HTTP_IF_NONE_MATCH=first['ETag']).status_code, 304)

    def test_an_error_is_never_not_modified(self):
        missing = self.client.get('/api/v1/officers')
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.get('/api/v1/officers', HTTP_IF_NONE_MATCH=missing.get('ETag', '"x"')).status_code, 404)

    def test_the_check_in_the_deploy_page_asks_with_a_get(self):
        """ Only an answer to a GET carries a tag, so a check made with ``curl -I`` (a HEAD) would never see one. """
        self.officer('President')
        self.assertNotIn('ETag', self.client.head('/api/v1/officers'))
        deploy = os.path.join(os.path.dirname(__file__), '..', 'docs', 'develop', 'deploy.rst')
        with open(deploy, encoding='utf-8') as page:
            asked = re.findall(r'curl (\S+(?: \S+)*?) https://lnl\.wpi\.edu/api/', page.read())
        self.assertTrue(asked)
        self.assertEqual([flags for flags in asked if 'I' in flags.split()[0]], [])

    def test_the_officers_are_read_once(self):
        self.officer('President')
        self.client.get('/api/v1/officers')
        with self.assertNumQueries(1):
            self.assertOk(self.client.get('/api/v1/officers'))


class ReferencePageTests(ViewTestCase):
    def test_it_loads_nothing_from_another_site(self):
        page = self.client.get('/api/schema/swagger/').content.decode()
        self.assertIn('swagger-ui-bundle.js', page)
        self.assertEqual([address for address in re.findall(r'(?:src|href)="([^"]+)"', page) if '//' in address], [])

    def test_signed_out_it_leads_to_the_sign_in_page(self):
        self.client.logout()
        self.assertRedirects(self.client.get('/api/schema/swagger/'), '/login/?next=/api/schema/swagger/',
                             fetch_redirect_response=False)

    def test_it_shows_each_answer_as_the_endpoint_gives_it(self):
        """An example is a list of rows, never a list in a list, and has the fields the reference lists, which for the
        sitemap are the three it answers with."""
        schema = self.client.get('/api/schema/', {'format': 'json'}).json()
        examples = 0
        for address, methods in schema['paths'].items():
            answer = methods['get']['responses']['200']['content']['application/json']
            fields = schema['components']['schemas'][answer['schema']['items']['$ref'].split('/')[-1]]['properties']
            for example in answer.get('examples', {}).values():
                examples += 1
                self.assertEqual([sorted(row) for row in example['value']], [sorted(fields)], address)
        self.assertEqual(examples, 5)
        ResizedRedirect.objects.create(name='Welcome Page', site=get_current_site(RequestFactory()), old_path='/test/',
                                       new_path=reverse('home'), sitemap=True)
        link = schema['paths']['/api/v1/sitemap']['get']['responses']['200']['content']['application/json']['schema']
        self.assertEqual(sorted(schema['components']['schemas'][link['items']['$ref'].split('/')[-1]]['properties']),
                         sorted(self.client.get('/api/v1/sitemap').json()[0]))

    def test_the_notices_answers_to_a_request_it_cannot_take_are_listed(self):
        answers = self.client.get('/api/schema/', {'format': 'json'}).json()['paths']['/api/v1/notifications']['get']
        for asked, status in (('', 404), ('?project_id=other&page_id=home', 404), ('?project_id=LNL', 400)):
            self.assertOk(self.client.get('/api/v1/notifications' + asked), status)
            self.assertIn(str(status), answers['responses'])


class MeetingsAPITests(ViewTestCase):
    """``/api/v1/meetings``: the term's public weekly meetings, for the club's website."""

    def setUp(self):
        super().setUp()
        from meetings.models import MeetingType, TermMeeting
        self.term = term_around(timezone.localdate(), letter='B', test=self)
        self.gbm = MeetingType.objects.create(name='Weekly', public_name='General Body Meetings (GBMs)', public_order=1)
        self.exec = MeetingType.objects.create(name='Board', public_name='Open Executive Board Meetings', public_order=2)
        hidden = MeetingType.objects.create(name='Committee')
        building = Building.objects.create(name='Example Hall', shortname='EH')
        room = Location.objects.create(name='Room 219', building=building, available_for_meetings=True)
        TermMeeting.objects.create(term=self.term, meeting_type=self.exec, day=1, start=datetime.time(17, 30),
                                   end=datetime.time(18, 30))
        TermMeeting.objects.create(term=self.term, meeting_type=self.gbm, day=3, start=datetime.time(17),
                                   end=datetime.time(18), location=room)
        TermMeeting.objects.create(term=self.term, meeting_type=hidden, day=4, start=datetime.time(19),
                                   end=datetime.time(20), location=room)

    def test_the_terms_public_meetings_in_their_order(self):
        response = self.client.get('/api/v1/meetings')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual([row['name'] for row in data], ['General Body Meetings (GBMs)', 'Open Executive Board Meetings'])
        self.assertEqual(data[0], {
            'name': 'General Body Meetings (GBMs)', 'day': 3, 'day_name': 'Wednesday', 'start': '17:00:00',
            'end': '18:00:00', 'when': 'Wednesdays, 5 to 6 PM', 'location': 'Room 219', 'building': 'Example Hall',
            'term': self.term.code, 'term_classes_start': self.term.classes_start.isoformat(),
            'term_classes_end': self.term.classes_end.isoformat()})
        # A room not booked yet has no location.
        self.assertIsNone(data[1]['location'])

    def test_more_meetings_take_no_more_queries(self):
        from meetings.models import MeetingType, TermMeeting

        def meetings(n):
            for number in range(n):
                kind = MeetingType.objects.create(name='Open %d' % MeetingType.objects.count(),
                                                  public_name='Open meeting %d' % MeetingType.objects.count(),
                                                  public_order=5)
                room = Location.objects.create(name='Room %d' % kind.pk, available_for_meetings=True,
                                               building=Building.objects.create(name='Hall %d' % kind.pk))
                TermMeeting.objects.create(term=self.term, meeting_type=kind, day=2, start=datetime.time(12),
                                           end=datetime.time(13), location=room)
        self.assertQueriesHold('/api/v1/meetings', meetings)

    def test_another_term_by_its_code(self):
        self.assertEqual(self.client.get('/api/v1/meetings', {'term': self.term.code}).status_code, 200)
        self.assertEqual(self.client.get('/api/v1/meetings', {'term': 'A99'}).status_code, 204)
        self.assertEqual(self.client.get('/api/v1/meetings', {'term': 'nonsense'}).status_code, 400)

    def test_nothing_set_is_no_content(self):
        from meetings.models import TermMeeting
        TermMeeting.objects.all().delete()
        self.assertEqual(self.client.get('/api/v1/meetings').status_code, 204)

    def test_no_login_needed(self):
        self.client.logout()
        self.assertEqual(self.client.get('/api/v1/meetings').status_code, 200)
