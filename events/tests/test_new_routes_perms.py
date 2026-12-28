"""Who may open and do what on the pages added since the last review of every route: Crew wanted posting, a group's
tabs, files, pull list and survey, Add to my calendar, crew chief calls and GBM slide decks, and group reports."""
import datetime

from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from data.tests.util import ViewTestCase
from events import calls, decks, reports
from events.models import (CalendarFollow, CallOption, CCReport, CrewCall, DeckSlide, EventAttachment, EventGroup,
                           Position, PullItem, SlideDeck)
from events.states import State

from .generators import CategoryFactory, crew_row, Event2019Factory

DAY = datetime.timedelta(days=1)


def give(user, *codenames):
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label='events', codename__in=codenames))


class RouteCase(ViewTestCase):
    """A members' event, an officers-only one, and ``self.user`` holding only what each test gives."""

    def setUp(self):
        super().setUp()
        self.sound = CategoryFactory.create(name='Sound', order=1)
        self.seen = self.show('Spring Concert', visibility='members')
        self.hidden = self.show('Quiet Gala', visibility='officers')

    def show(self, name, days=10, **values):
        start = timezone.now() + days * DAY
        return Event2019Factory.create(**dict(dict(
            event_name=name, state=State.CONFIRMED, datetime_start=start, datetime_end=start + DAY / 8,
            visibility_by_hand=True), **values))

    def person(self, first, last):
        return User.objects.create(username='%s.%s' % (first, last), first_name=first, last_name=last)


class SlideDeckRoutes(RouteCase):
    """Someone who makes decks but can't see every event."""

    def setUp(self):
        super().setUp()
        give(self.user, 'view_events', 'make_slide_decks')
        self.deck = SlideDeck.objects.create(title='GBM Feb 4', made_by=self.person('Dana', 'Reyes'))
        self.hidden_slide = DeckSlide.objects.create(deck=self.deck, event=self.hidden, order=10)

    def test_adding_takes_only_events_they_can_see(self):
        self.client.post(reverse('events:deck-add', args=[self.deck.pk]), {'events': [self.hidden.pk, self.seen.pk]})
        self.assertEqual(set(self.deck.slides.values_list('event', flat=True)), {self.hidden.pk, self.seen.pk})
        self.assertEqual(self.deck.slides.filter(event=self.hidden).count(), 1)  # only the one made in setUp

    def test_the_deck_page_leaves_off_what_they_cant_see(self):
        self.assertNotContains(self.client.get(reverse('events:deck', args=[self.deck.pk])), 'Quiet Gala')

    def test_slide_picture_follows_the_deck_page(self):
        self.assertEqual(self.client.get(reverse('events:deck-slide-image', args=[self.hidden_slide.pk])).status_code,
                         404)

    def test_slide_page_follows_the_deck_page(self):
        self.assertNotEqual(self.client.get(reverse('events:deck-slide', args=[self.hidden_slide.pk])).status_code, 200)

    def test_a_slide_they_cant_see_isnt_changed(self):
        for url in (reverse('events:deck-slide-move', args=[self.hidden_slide.pk, 'up']),
                    reverse('events:deck-slide-remove', args=[self.hidden_slide.pk])):
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertTrue(DeckSlide.objects.filter(pk=self.hidden_slide.pk).exists())

    def test_group_picture_page_takes_seeing_every_event(self):
        group = EventGroup.objects.create(name='Fall Week')
        self.hidden.group = group
        self.hidden.save()
        self.assertEqual(self.client.get(reverse('events:group-picture-edit', args=[group.pk])).status_code, 403)

    def test_event_picture_page_follows_seeing_the_event(self):
        self.assertNotEqual(self.client.get(reverse('events:picture-edit', args=[self.hidden.pk])).status_code, 200)


class CallRoutes(RouteCase):
    """Someone who makes calls but can't see every event."""

    def setUp(self):
        super().setUp()
        give(self.user, 'view_events', 'make_crew_calls')
        self.call = calls.start(self.person('Dana', 'Reyes'), CrewCall(title='Spring chiefs'))
        self.hidden_card = calls.add(self.call, event=self.hidden)

    def test_adding_takes_only_events_they_can_see(self):
        self.client.post(reverse('events:call-add', args=[self.call.pk]), {'events': [self.seen.pk]})
        self.client.post(reverse('events:call-add', args=[self.call.pk]), {'events': [self.hidden.pk]})
        self.assertEqual(CallOption.objects.filter(call=self.call).count(), 2)

    def test_the_call_page_leaves_off_what_they_cant_see(self):
        self.assertNotContains(self.client.get(reverse('events:call', args=[self.call.pk])), 'Quiet Gala')

    def test_a_card_they_cant_see_isnt_removed(self):
        self.assertEqual(self.client.post(reverse('events:call-option-remove', args=[self.hidden_card.pk])).status_code, 404)
        self.assertTrue(CallOption.objects.filter(pk=self.hidden_card.pk).exists())

    def test_card_page_follows_the_call_page(self):
        self.assertNotEqual(self.client.get(reverse('events:call-option', args=[self.hidden_card.pk])).status_code, 200)


class GroupRoutes(RouteCase):
    """A group with one public event and one members' event."""

    def setUp(self):
        super().setUp()
        self.group = EventGroup.objects.create(name='Orientation Week')
        self.public = self.show('Welcome Fair', visibility='public', group=self.group)
        self.seen.group = self.group
        self.seen.save()
        self.file = EventAttachment.objects.create(group=self.group, link='https://example.com/plot')

    def test_signed_out_goes_to_sign_in(self):
        self.client.logout()
        for name in ('events:group', 'events:group-files', 'events:group-pull-list'):
            self.assertEqual(self.client.get(reverse(name, args=[self.group.pk])).status_code, 302)

    def test_group_page_and_file_take_seeing_events(self):
        # Someone signed in with no events permission, as an event's own page needs
        self.assertEqual(self.client.get(reverse('events:group', args=[self.group.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('events:group-attachment', args=[self.group.pk, self.file.pk]))
                         .status_code, 403)
        self.assertEqual(self.client.get(reverse('events:group-pull-list-now', args=[self.group.pk])).status_code, 403)

    def test_the_requester_of_one_event_opens_the_group_and_its_file(self):
        self.public.contact = self.user
        self.public.save()
        self.assertEqual(self.client.get(reverse('events:group', args=[self.group.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('events:group-attachment', args=[self.group.pk, self.file.pk]))
                         .status_code, 302)
        self.assertEqual(self.client.get(reverse('events:group-files', args=[self.group.pk])).status_code, 403)

    def test_a_member_off_the_crew_changes_neither_files_nor_pull_list(self):
        give(self.user, 'view_events')
        self.assertEqual(self.client.get(reverse('events:group-files', args=[self.group.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('events:group-pull-list', args=[self.group.pk])).status_code, 403)
        self.client.post(reverse('events:group-pull-list-add', args=[self.group.pk]),
                         {'pull-item': 'Cable', 'pull-quantity': 2})
        self.assertFalse(PullItem.objects.filter(group=self.group).exists())

    def test_a_member_on_the_group_crew_keeps_its_pull_list(self):
        give(self.user, 'view_events')
        crew_row(group=self.group, person=self.user, departments=[self.sound])
        self.assertEqual(self.client.get(reverse('events:group-pull-list', args=[self.group.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('events:group-files', args=[self.group.pk])).status_code, 403)

    def test_deleting_takes_seeing_every_event(self):
        give(self.user, 'view_events', 'edit_event_groups')
        self.hidden.group = self.group
        self.hidden.save()
        self.client.post(reverse('events:group-delete', args=[self.group.pk]))
        self.assertTrue(EventGroup.objects.filter(pk=self.group.pk).exists())

    def test_group_survey_is_for_its_requesters(self):
        give(self.user, 'view_events')
        self.assertEqual(self.client.get(reverse('my:group-survey', args=[self.group.pk])).status_code, 403)

    def test_group_report_is_read_by_its_author_and_who_sees_every_event(self):
        self.hidden.group = self.group
        self.hidden.save()
        author = self.person('Riley', 'Moss')
        report = CCReport.objects.create(group=self.group, crew_chief=author, report='All went fine', draft=False)
        give(self.user, 'view_events', 'view_event_reports')
        self.assertEqual(reports.readable(self.user, [report]), [])
        self.assertEqual(reports.readable(author, [report]), [report])


class PostingAndFollowRoutes(RouteCase):

    def test_a_member_posts_nothing(self):
        give(self.user, 'view_events')
        self.assertEqual(self.client.post(reverse('events:post-chief', args=[self.seen.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('events:post-position', args=[self.seen.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('events:post-stagehands', args=[self.seen.pk])).status_code, 403)
        self.assertFalse(Position.objects.filter(event=self.seen).exists())

    def test_posting_a_chief_is_a_post(self):
        give(self.user, 'view_events', 'assign_positions')
        self.assertEqual(self.client.get(reverse('events:post-chief', args=[self.seen.pk])).status_code, 405)

    def test_a_chief_of_one_event_posts_only_there(self):
        give(self.user, 'view_events')
        crew_row(event=self.seen, tier=Position.CHIEF, person=self.user, departments=[self.sound])
        other = self.show('Open Mic', visibility='members')
        self.assertEqual(self.client.get(reverse('events:post-position', args=[self.seen.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('events:post-position', args=[other.pk])).status_code, 403)

    def test_following_is_a_post_of_an_event_they_can_see(self):
        give(self.user, 'view_events')
        self.assertEqual(self.client.get(reverse('events:follow', args=[self.seen.pk])).status_code, 405)
        self.assertEqual(self.client.post(reverse('events:follow', args=[self.hidden.pk])).status_code, 403)
        self.client.post(reverse('events:follow', args=[self.seen.pk]))
        self.assertTrue(CalendarFollow.objects.filter(event=self.seen, person=self.user).exists())
        self.assertFalse(CalendarFollow.objects.filter(event=self.hidden).exists())

    def test_following_takes_signing_in(self):
        self.client.logout()
        self.client.post(reverse('events:follow', args=[self.seen.pk]))
        self.assertFalse(CalendarFollow.objects.exists())
