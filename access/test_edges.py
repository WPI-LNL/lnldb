"""Card access at its edges: a class year no date can hold, a temp ID step pressed twice at once, one pressed after
someone else's answer, positions nobody holds, a card given back, temp IDs ended early, and a renewal dropped before it
is sent. Every name here is invented."""
import datetime
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from accounts.models import Officer
from data.tests.util import ViewTestCase
from events.models import Position
from events.tests.generators import Event2019Factory, UserFactory

from . import reminders, tempids
from .forms import TempIDForm
from .models import Access, AccessLevel, AccessReason, TempCard, TempIDRequest, TempIDSettings


class SuggestedEndTests(ViewTestCase):
    def test_a_class_year_no_date_can_hold_suggests_nothing(self):
        reason = AccessReason.objects.create(name='Member', ends=AccessReason.GRADUATION, month=5, day=31)
        today = datetime.date(2030, 4, 1)
        suggested = [reason.suggest_end(SimpleNamespace(class_year=year), today) for year in (None, 2031, 9999, 20310)]
        self.assertEqual(suggested, [None, datetime.date(2031, 5, 31), datetime.date(9999, 5, 31), None])


class TempIDStepOnceTests(ViewTestCase):
    """Two presses of one button each read the request before either saved it. The step is taken once and people are
    told once; a different answer that got there first refuses the later one."""

    def setUp(self):
        super().setUp()
        self.member = UserFactory.create(is_superuser=False, email='member@example.com')
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.member)
        settings = TempIDSettings.load()
        settings.level = AccessLevel.objects.create(name='Student Org - Example - Loaner', short_name='Event Card')
        settings.save()
        self.made = TempIDRequest.objects.create(person=self.member, asked_by=self.member,
                                                 starts=datetime.date(2030, 4, 1), ends=datetime.date(2030, 4, 8))

    def twice(self, step, *args):
        """Take ``step`` from two copies of the request read before either was saved. The subjects of what was sent."""
        first, second = (TempIDRequest.objects.get(pk=self.made.pk) for _ in range(2))
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            step(first, *args)
            step(second, *args)
        return [message.subject for message in mail.outbox]

    def test_each_step_pressed_twice_tells_people_once(self):
        self.assertEqual(self.twice(tempids.approve, self.user), ['Your temp ID was approved'])
        self.assertEqual(self.twice(tempids.put_in, self.user), ['Your temp ID is in'])
        access = Access.objects.get()
        self.assertEqual((access.ends, TempIDRequest.objects.get().access), (datetime.date(2030, 4, 8), access))
        # The second press is answered with the access the first one made, as the page that follows says it
        self.assertEqual(tempids.put_in(TempIDRequest.objects.get(), self.user), access)

    def test_declining_twice_tells_the_person_once(self):
        self.assertEqual(self.twice(tempids.decline, self.user, 'Too long'), ['Your temp ID was declined'])
        self.assertEqual(TempIDRequest.objects.get().declined_because, 'Too long')

    def test_an_answer_that_came_first_refuses_the_other(self):
        stale = TempIDRequest.objects.get(pk=self.made.pk)
        tempids.withdraw(TempIDRequest.objects.get(pk=self.made.pk))
        tempids.withdraw(TempIDRequest.objects.get(pk=self.made.pk))  # twice is once
        for step, args in ((tempids.approve, (self.user,)), (tempids.decline, (self.user, 'No')),
                           (tempids.put_in, (self.user,))):
            with self.subTest(step=step.__name__), \
                    self.assertRaisesMessage(ValueError, 'This request now says: Withdrawn.'):
                step(stale, *args)
        self.assertEqual(TempIDRequest.objects.get().status, TempIDRequest.WITHDRAWN)
        self.assertFalse(Access.objects.exists())

    def test_one_request_is_handed_one_card(self):
        TempIDRequest.objects.filter(pk=self.made.pk).update(physical=True, status=TempIDRequest.APPROVED)
        one, two = (TempCard.objects.create(label=label) for label in ('Card 1', 'Card 2'))
        first, second = (TempIDRequest.objects.get(pk=self.made.pk) for _ in range(2))
        tempids.hand_over(first, one, self.user)
        with self.assertRaisesMessage(ValueError, 'already has a card for this request'):
            tempids.hand_over(second, two, self.user)
        self.assertEqual([TempCard.objects.get(pk=card.pk).state for card in (one, two)],
                         [TempCard.OUT, TempCard.STORED])

    def cover_of_a_coming_event(self, physical=False):
        """The request put in, or its card handed over, for an event its person is crew chief of. Whether they are
        covered for the event now, as a function to ask again."""
        TempIDRequest.objects.filter(pk=self.made.pk).update(physical=physical, status=TempIDRequest.APPROVED)
        request = TempIDRequest.objects.get(pk=self.made.pk)
        if physical:
            tempids.hand_over(request, TempCard.objects.create(label='Card 1'), self.user)
        else:
            tempids.put_in(request, self.user)
        days = datetime.date(2030, 4, 5), datetime.date(2030, 4, 6)
        return lambda: reminders.covered(self.member, days, TempIDSettings.load())

    def test_a_temp_id_ended_early_stops_covering(self):
        covered = self.cover_of_a_coming_event()
        self.assertTrue(covered())
        access = Access.objects.get()
        for ends, still in ((datetime.date(2030, 4, 6), True), (datetime.date(2030, 4, 5), False)):
            access.ends = ends
            access.save()
            with self.subTest(ends=ends):
                self.assertEqual(covered(), still)

    def test_a_card_given_back_lost_or_lent_again_says_so_on_its_request(self):
        self.cover_of_a_coming_event(physical=True)
        card, lent = TempCard.objects.get(), TempIDRequest.objects.get(pk=self.made.pk)
        self.assertEqual(lent.stage, 'Card handed over')
        for change, says in (('lost', 'Card lost'), ('found', 'Card returned')):
            tempids.change_card(card, change, self.user)
            self.assertEqual(TempIDRequest.objects.get(pk=lent.pk).stage, says)
        again = TempIDRequest.objects.create(person=self.member, asked_by=self.member, starts=lent.starts, ends=lent.ends,
                                             physical=True, status=TempIDRequest.APPROVED)
        tempids.hand_over(again, card, self.user)
        self.assertEqual([TempIDRequest.objects.get(pk=pk).stage for pk in (lent.pk, again.pk)],
                         ['Card returned', 'Card handed over'])
        self.client.force_login(self.member)
        self.assertContains(self.client.get(lent.get_absolute_url()), 'Card returned')
        TempIDRequest.objects.filter(pk=lent.pk).update(put_in_on=None)  # as a row made in the admin can be
        self.assertContains(self.client.get(lent.get_absolute_url()), 'Card handed over')

    def test_more_cards_borrowed_ask_the_database_no_more(self):
        self.client.force_login(self.member)

        def add(n):
            for _ in range(n):
                request = TempIDRequest.objects.create(
                    person=self.member, asked_by=self.member, starts=self.made.starts, ends=self.made.ends,
                    physical=True, status=TempIDRequest.APPROVED)
                card = TempCard.objects.create(label='Card %d' % request.pk)
                tempids.hand_over(request, card, self.user)
                tempids.change_card(card, 'returned', self.user)
        self.assertQueriesHold(reverse('access:temp-ids'), add)

    def test_a_temp_id_that_starts_after_the_event_does_covers_none_of_it(self):
        settings, day_before = TempIDSettings.load(), self.made.starts - datetime.timedelta(days=1)
        for first, covered in ((self.made.starts, True), (day_before, False)):
            self.assertIs(reminders.covered(self.member, (first, self.made.ends), settings), covered)

    def test_a_chief_whose_strike_is_still_to_come_can_ask_and_is_listed(self):
        """An event ends with its last part, here a strike the day after tomorrow."""
        now, day = timezone.now(), datetime.timedelta(days=1)
        event = Event2019Factory(datetime_start=now - 2 * day, datetime_end=now - day)
        position = Position.objects.create(event=event, person=self.member, tier=Position.CHIEF)

        def coming():
            return (event.pk in TempIDForm(person=self.member).fields['events'].queryset.values_list('pk', flat=True),
                    [row for row, _ in reminders.uncovered()] == [position])
        self.assertEqual(coming(), (False, False))
        strike = event.occurrences.create(name='Strike', start=now + 2 * day, end=now + 2 * day)
        event.occurrences.create(name='Rehearsal', start=now - 2 * day, end=now - 2 * day)
        self.assertEqual(coming(), (True, True))
        event.occurrences.filter(pk=strike.pk).update(end=now - day)
        self.assertEqual(coming(), (False, False))

    def test_a_card_given_back_stops_covering(self):
        covered = self.cover_of_a_coming_event(physical=True)
        self.assertTrue(covered())
        self.assertTrue(tempids.change_card(TempCard.objects.get(), 'returned', self.user))
        self.assertFalse(covered())


class TempIDPagesTests(ViewTestCase):
    """What the pages say when a press comes late, or when nobody is told."""

    def setUp(self):
        super().setUp()
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=['approve_tempidrequest', 'put_in_tempidrequest']))
        settings = TempIDSettings.load()
        settings.level = AccessLevel.objects.create(name='Student Org - Example - Loaner', short_name='Event Card')
        settings.save()
        self.member = UserFactory.create(is_superuser=False, email='member@example.com')

    def ask_for(self, status):
        return TempIDRequest.objects.create(person=self.member, asked_by=self.member, status=status,
                                            starts=datetime.date(2030, 4, 1), ends=datetime.date(2030, 4, 8))

    def press(self, made, step):
        return self.client.post(reverse('access:temp-id-step', args=[made.pk, step]), follow=True)

    def test_a_press_after_someone_elses_answer_says_where_it_stands(self):
        for step, status, says in (('approve', TempIDRequest.APPROVED, 'Approved, to put in'),
                                   ('approve', TempIDRequest.DECLINED, 'Declined'),
                                   ('put-in', TempIDRequest.DONE, 'Put in'),
                                   ('put-in', TempIDRequest.WITHDRAWN, 'Withdrawn')):
            made = self.ask_for(status)
            with self.subTest(step=step, status=status):
                page = self.press(made, step)
                self.assertRedirects(page, made.get_absolute_url())
                self.assertContains(page, 'Nothing changed. This request now says: %s.' % says)
                made.refresh_from_db()
                self.assertEqual(made.status, status)
        self.assertFalse(Access.objects.exists())

    def test_a_step_that_is_not_theirs_is_still_refused(self):
        made = self.ask_for(TempIDRequest.ASKED)
        self.assertOk(self.press(made, 'withdraw'), 403)  # only the person and the asker
        self.user.user_permissions.remove(Permission.objects.get(codename='approve_tempidrequest'))
        for status in (TempIDRequest.ASKED, TempIDRequest.APPROVED):
            TempIDRequest.objects.update(status=status)
            self.assertOk(self.press(made, 'approve'), 403)

    def test_an_answer_that_comes_first_by_a_moment_is_said_too(self):
        """Someone else's answer lands after the page has read the request."""
        made = self.ask_for(TempIDRequest.ASKED)
        real = tempids.may

        def may(user, request, step):
            allowed = real(user, request, step)
            TempIDRequest.objects.filter(pk=made.pk).update(status=TempIDRequest.WITHDRAWN)
            return allowed
        for press in (lambda: self.press(made, 'approve'),
                      lambda: self.client.post(reverse('access:temp-id-decline', args=[made.pk]), {'because': 'No'},
                                               follow=True)):
            TempIDRequest.objects.update(status=TempIDRequest.ASKED)
            with mock.patch.object(tempids, 'may', may):
                self.assertContains(press(), 'Nothing changed. This request now says: Withdrawn.')
        self.assertEqual(TempIDRequest.objects.get().status, TempIDRequest.WITHDRAWN)

    def test_nobody_is_said_to_be_told_when_nobody_holds_the_position(self):
        settings = TempIDSettings.load()
        position = Officer.objects.create(title='Example Officer')
        settings.told_of_requests.add(position)
        settings.told_to_put_in.add(position)
        asked = {'person': self.user.pk, 'starts': '2030-04-01', 'ends': '2030-04-08', 'why': ''}
        page = self.client.post(reverse('access:temp-id-new'), asked, follow=True)
        self.assertNotContains(page, 'Exec are told')
        self.assertContains(page, 'nobody holds the positions that are told')
        page = self.press(TempIDRequest.objects.get(), 'approve')
        self.assertNotContains(page, 'is told')
        self.assertContains(page, 'nobody holds the positions that are told to put it in')
        position.user = self.member
        position.save()
        page = self.client.post(reverse('access:temp-id-new'), asked, follow=True)
        self.assertContains(page, 'Exec are told')
        self.assertContains(self.press(TempIDRequest.objects.first(), 'approve'), 'Whoever puts temp IDs in is told')


class DroppedRenewalTests(ViewTestCase):
    """Access that ended, given a new date that hasn't been sent, then removed: it is ended again, as WPI has it."""

    def test_only_the_new_date_is_dropped(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=['change_access', 'view_access']))
        today = timezone.localdate()
        ended, later = today - datetime.timedelta(days=1), today + datetime.timedelta(days=200)
        access = Access.objects.create(person=self.user, ends=ended, status=Access.ACTIVE,
                                       level=AccessLevel.objects.create(name='Student Org - Example', short_name='Office'))
        access.ends, access.status = later, Access.TO_REQUEST
        access.save()
        address = reverse('access:remove', args=[access.pk])
        self.assertContains(self.client.get(address), 'only its new date is dropped')
        self.assertContains(self.client.post(address, {'why': 'By mistake'}, follow=True), 'has ended again')
        access.refresh_from_db()
        self.assertEqual((access.status, access.ends, access.wpi_ends, access.ended), (Access.ACTIVE, ended, ended, True))
