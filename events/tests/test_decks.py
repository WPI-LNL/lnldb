"""The GBM slide decks (docs/plans/gbm-slides.md): making a deck, its order, what each slide reads from the
event, the overrides, who sees it, and the event's picture."""
import datetime
import io
import zipfile

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from PIL import Image, ImageDraw

from accounts.models import User
from data.tests.util import ViewTestCase
from events import calls, decks, slides
from events.copying import copy_picture
from events.models import (CallChoice, CrewCall, DeckSlide, Event2019, EventGroup, EventOccurrence, Position,
                           SlideDeck)
from events.states import State
from meetings.models import Meeting, MeetingType

from .generators import CategoryFactory, crew_row, Event2019Factory, ServiceFactory, ServiceInstanceFactory

DAY = datetime.timedelta(days=1)
GIF = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00'
       b'\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')


def person(first, last):
    return User.objects.create(username='%s.%s' % (first, last), first_name=first, last_name=last)


class DeckCase(ViewTestCase):
    """Someone who makes decks and calls, two departments and an empty deck."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('make_slide_decks', 'make_crew_calls', 'view_events',
                                                                         'view_hidden_event')))
        self.sound = CategoryFactory.create(name='Sound', order=1)
        self.lights = CategoryFactory.create(name='Lighting', order=2)
        self.deck = SlideDeck.objects.create(title='GBM Jan 28', made_by=self.user)

    def show(self, name, days=10, services=(), **values):
        start = timezone.now() + days * DAY
        event = Event2019Factory.create(**dict(dict(
            event_name=name, state=State.CONFIRMED, datetime_start=start, datetime_end=start + DAY / 8,
            visibility='members'), **values))
        for category in services:
            ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=category,
                                                                                     longname='%s rig' % category))
        return event


class DeckTests(DeckCase):
    def test_a_new_deck_is_titled_for_the_next_gbm(self):
        general = MeetingType.objects.get_or_create(name='General')[0]
        MeetingType.objects.filter(pk=general.pk).update(name='General Body', is_gbm=True)  # found by the box, not the name
        Meeting.objects.create(meeting_type=general, datetime=timezone.now() - 3 * DAY)
        Meeting.objects.create(meeting_type=general, datetime=timezone.make_aware(datetime.datetime(2099, 1, 28, 17)))
        self.assertEqual(decks.next_gbm_title(), 'GBM Jan 28')
        response = self.client.post(reverse('events:deck-new'), {'title': 'GBM Jan 28'})
        made = SlideDeck.objects.exclude(pk=self.deck.pk).get(title='GBM Jan 28')
        self.assertRedirects(response, reverse('events:deck-add', args=[made.pk]))

    def test_renaming_a_deck_starts_from_its_title(self):
        self.assertContains(self.client.get(reverse('events:deck-edit', args=[self.deck.pk])), 'value="GBM Jan 28"')

    def test_slides_go_in_by_date_and_move(self):
        later, sooner, middle = self.show('Later', days=20), self.show('Sooner', days=10), self.show('Middle', days=15)
        decks.add(self.deck, event=later)
        decks.add(self.deck, event=sooner)
        self.client.post(reverse('events:deck-add', args=[self.deck.pk]), {'events': [middle.pk, sooner.pk]})
        self.assertEqual([str(slide) for slide in self.deck.slides.all()], ['Sooner', 'Middle', 'Later'])
        self.client.post(reverse('events:deck-slide-move', args=[self.deck.slides.get(event=later).pk, 'up']))
        self.assertEqual([str(slide) for slide in self.deck.slides.all()], ['Sooner', 'Later', 'Middle'])

    def test_a_slide_reads_the_chiefs_and_the_pitch_of_a_published_card(self):
        event = self.show('Concert', services=[self.sound, self.lights])
        crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], person=person('Sam', 'Tran'))
        draft = calls.start(self.user, CrewCall(title='Draft'))
        CallChoice.objects.filter(option=calls.add(draft, event=event), department=self.lights).update(pitch='Draft')
        shown = decks.slide(decks.add(self.deck, event=event))
        self.assertEqual([(each['label'], each['chief'], each['pitch']) for each in shown['departments']],
                         [('Sound', 'Sam Tran', ''), ('Lighting', None, '')])
        self.assertTrue(shown['wanted'])
        calls.move(draft, CrewCall.PUBLISHED)
        shown = decks.slide(self.deck.slides.get())
        self.assertEqual(shown['departments'][1]['pitch'], 'Draft')
        self.assertEqual(shown['departments'][0]['services'], ['Sound rig'])

    def test_a_split_department_gives_each_role_a_line_under_one_heading(self):
        event = self.show('Concert', services=[self.sound])
        crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], roles=['FOH'], person=person('Sam', 'Tran'))
        crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], roles=['Monitors'])
        shown = decks.slide(decks.add(self.deck, event=event))
        self.assertEqual([(str(each['department']), each['chief'], each['role'], each['services'])
                          for each in shown['departments']],
                         [('Sound', 'Sam Tran', 'FOH', ['Sound rig']), ('Sound', None, 'Monitors', [])])
        slides.draw(shown)

    def test_overrides_win_until_cleared(self):
        event = self.show('Concert', services=[self.sound, self.lights])
        slide = decks.add(self.deck, event=event)
        response = self.client.post(reverse('events:deck-slide', args=[slide.pk]), {
            'line': 'Load-in at 4 PM', 'title': 'The concert', 'when': 'All week',
            'chief_%d' % self.sound.pk: 'Sam and Alex', 'hidden_departments': [self.lights.pk], 'hide_services': 'on'})
        self.assertRedirects(response, self.deck.get_absolute_url() + '#slide-%d' % slide.pk)
        shown = decks.slide(DeckSlide.objects.get(pk=slide.pk))
        self.assertEqual((shown['title'], shown['when'], shown['line']), ('The concert', 'All week', 'Load-in at 4 PM'))
        self.assertEqual([(each['label'], each['chief'], each['services']) for each in shown['departments']],
                         [('Sound', 'Sam and Alex', [])])

    def test_parts_are_listed_only_when_ticked_and_only_those_on_the_calendar(self):
        event = self.show('Concert')
        EventOccurrence.objects.create(event=event, name='Rehearsal', start=event.datetime_start - DAY,
                                       end=event.datetime_start - DAY / 2)
        EventOccurrence.objects.create(event=event, name='Load-in', start=event.datetime_start - DAY,
                                       end=event.datetime_start - DAY / 2, display_on_cal=False)
        slide = decks.add(self.deck, event=event)
        self.assertEqual(decks.slide(slide)['parts'], [])
        slide.list_parts = True
        self.assertEqual(len(decks.slide(slide)['parts']), 1)
        self.assertTrue(decks.slide(slide)['parts'][0].startswith('Rehearsal · '))

    def test_members_see_a_shared_deck_without_hidden_events(self):
        shown_slide = decks.add(self.deck, event=self.show('Concert', services=[self.sound]))
        hidden = decks.add(self.deck, event=self.show('Hidden', visibility='officers', visibility_by_hand=True))
        self.assertEqual(len(zipfile.ZipFile(io.BytesIO(self.client.get(
            reverse('events:deck-zip', args=[self.deck.pk])).content)).namelist()), 1)
        self.user.user_permissions.remove(*Permission.objects.filter(codename__in=('make_slide_decks',
                                                                                  'make_crew_calls')))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        page = reverse('events:deck', args=[self.deck.pk])
        self.assertOk(self.client.get(page), 404)
        self.assertNotContains(self.client.get(reverse('events:decks')), 'GBM Jan 28')
        SlideDeck.objects.filter(pk=self.deck.pk).update(shared=True)
        self.assertNotContains(self.client.get(page), 'Hidden')
        response = self.client.get(reverse('events:deck-slide-image', args=[shown_slide.pk]))
        self.assertEqual(Image.open(io.BytesIO(response.content)).size, (1920, 1080))
        self.assertOk(self.client.get(reverse('events:deck-slide-image', args=[hidden.pk])), 404)
        self.assertOk(self.client.get(reverse('events:deck-zip', args=[self.deck.pk])), 403)

    def test_a_deactivated_chief_leaves_the_slide_wanting_one(self):
        event = self.show('Concert', services=[self.sound])
        sam = person('Sam', 'Tran')
        crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], person=sam)
        slide = decks.add(self.deck, event=event)
        self.assertEqual(decks.slide(slide)['departments'][0]['chief'], 'Sam Tran')
        User.objects.filter(pk=sam.pk).update(is_active=False)
        self.assertTrue(decks.slide(DeckSlide.objects.get(pk=slide.pk))['wanted'])

    def test_a_long_word_is_cut_to_fit(self):
        draw, font = ImageDraw.Draw(Image.new('RGB', (10, 10))), slides._font(30)
        lines = slides._wrap(draw, 'See %s now' % ('x' * 200), font, 400)
        self.assertEqual(''.join(lines).replace(' ', ''), 'See%snow' % ('x' * 200))
        self.assertLessEqual(max(draw.textlength(line, font=font) for line in lines), 400)

    def test_a_groups_slide_has_only_the_events_members_can_see(self):
        group = EventGroup.objects.create(name='Fest')
        self.show('First day', group=group, services=[self.sound])
        second = self.show('Second day', days=11, group=group, services=[self.lights], visibility='officers')
        slide = decks.add(self.deck, group=group)
        slide.list_parts = True
        slide.save()

        def said():
            shown = decks.slide(DeckSlide.objects.get(pk=slide.pk))
            return [part.split(' · ')[0] for part in shown['parts']], [str(each['department']) for each in shown['departments']]
        self.assertEqual(said(), (['First day'], ['Sound']))
        self.assertContains(self.client.get(self.deck.get_absolute_url()), escape(calls.PART_HIDDEN % 1))
        image = reverse('events:deck-slide-image', args=[slide.pk])
        before = self.client.get(image)['ETag']
        Event2019.objects.filter(pk=second.pk).update(visibility='members')
        self.assertEqual(said(), (['First day', 'Second day'], ['Sound', 'Lighting']))
        self.assertNotEqual(self.client.get(image)['ETag'], before)

    def test_a_deck_asks_no_more_for_more_slides(self):
        def add(number):
            for _ in range(number):
                event = self.show('Concert', services=[self.sound])
                crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], person=self.user)
                group = EventGroup.objects.create(name='Fest')
                self.show('Fest night', group=group, services=[self.lights])
                for slide in (decks.add(self.deck, event=event), decks.add(self.deck, group=group)):
                    slide.list_parts = True
                    slide.save()
        self.assertQueriesHold(self.deck.get_absolute_url(), add)
        self.assertQueriesHold(reverse('events:decks'), lambda number: [
            SlideDeck.objects.create(title='GBM', made_by=self.user) for _ in range(number)])

    def test_a_slide_is_sent_again_only_when_it_says_something_new_and_to_who_may_see_it(self):
        event = self.show('Concert')
        page = reverse('events:deck-slide-image', args=[decks.add(self.deck, event=event).pk])
        first = self.client.get(page)
        kept = {'if-none-match': first['ETag']}
        self.assertOk(self.client.get(page, headers=kept), 304)
        event.event_name = 'Gala'
        event.save()
        again = self.client.get(page, headers=kept)
        self.assertOk(again)
        self.assertNotEqual(again.content, first.content)
        self.user.user_permissions.remove(Permission.objects.get(codename='make_slide_decks'))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertOk(self.client.get(page, headers={'if-none-match': again['ETag']}), 404)

    def test_an_uploaded_picture_is_kept_small(self):
        event = self.show('Concert')
        page, big = reverse('events:picture-edit', args=[event.pk]), io.BytesIO()
        Image.new('RGB', (3000, 1500), 'teal').save(big, 'BMP')
        self.assertContains(self.client.post(page, {'picture': SimpleUploadedFile('stage.bmp', big.getvalue())}),
                            'Use a JPEG, PNG, WebP or GIF picture.')
        big = io.BytesIO()
        Image.new('RGB', (3000, 1500), 'teal').save(big, 'JPEG')
        self.client.post(page, {'picture': SimpleUploadedFile('stage.jpg', big.getvalue())})
        event.refresh_from_db()
        with event.picture.open('rb') as kept:
            self.assertEqual((Image.open(kept).format, Image.open(kept).size), ('WEBP', (1600, 800)))

    def test_what_exec_is_warned_of(self):
        group = EventGroup.objects.create(name='Fest')
        night = self.show('Fest night', group=group)
        decks.add(self.deck, group=group)
        decks.add(self.deck, event=night)
        called_off = decks.add(self.deck, event=self.show('Gala', state=State.CANCELLED))
        page = self.client.get(self.deck.get_absolute_url())
        self.assertContains(page, 'Its group has a slide too.')
        self.assertContains(page, 'One of its events has a slide of its own too.')
        self.assertTrue(decks.slide(called_off)['off'])
        Event2019.objects.filter(pk=called_off.event_id).delete()
        self.assertContains(self.client.get(self.deck.get_absolute_url()), 'Its event was deleted.')

    def test_a_full_slide_is_drawn_smaller_until_it_fits(self):
        shown = {'title': 'Concert', 'when': 'Fri', 'where': 'Hall', 'confirmed': True, 'off': False, 'wanted': True,
                 'line': '', 'parts': [], 'picture': None,
                 'departments': [{'label': 'Sound %d' % number, 'chief': None, 'pitch': 'A pitch that runs on. ' * 6,
                                  'services': ['Big speakers']} for number in range(7)]}
        self.assertTrue(slides._layout(shown, None, 1)[1])
        self.assertFalse(slides._layout(shown, None, slides.SCALES[-1])[1])
        self.assertEqual(Image.open(io.BytesIO(slides.draw(shown))).size, (1920, 1080))

    def test_the_slides_font_has_accents_and_dashes(self):
        font = slides._font(40)
        missing = bytes(font.getmask('\u4e2d'))  # the box it draws for a letter it doesn't have
        for letter in 'éüñøß’“–—•×½€£':
            self.assertNotEqual(bytes(font.getmask(letter)), missing, ascii(letter))

    def test_a_service_under_its_heading_leaves_off_the_department(self):
        self.assertEqual(slides._under('Lighting Level 2', 'Lighting'), 'Level 2')
        self.assertEqual(slides._under('Followspot', 'Lighting'), 'Followspot')
        self.assertEqual(slides._under('Lighting', 'Lighting'), 'Lighting')

    def test_a_chief_is_named_in_full_never_by_nickname(self):
        event = self.show('Concert', services=[self.sound])
        chief = person('Samuel', 'Ng')
        chief.nickname = 'Noodle'
        chief.save()
        crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], person=chief)
        self.assertEqual(decks.slide(decks.add(self.deck, event=event))['departments'][0]['chief'], 'Samuel Ng')

    def test_making_slides_from_a_call(self):
        call = calls.start(self.user, CrewCall(title='C term'))
        calls.add(call, event=self.show('Concert', services=[self.sound]))
        response = self.client.post(reverse('events:call-make-slides', args=[call.pk]))
        made = SlideDeck.objects.exclude(pk=self.deck.pk).get()
        self.assertRedirects(response, made.get_absolute_url())
        self.assertEqual([str(slide) for slide in made.slides.all()], ['Concert'])

    def test_the_picture_is_the_events_and_duplicate_copies_it(self):
        event = self.show('Concert')
        response = self.client.post(reverse('events:picture-edit', args=[event.pk]),
                                    {'picture': SimpleUploadedFile('stage.gif', GIF, 'image/gif')})
        self.assertRedirects(response, event.get_absolute_url(), fetch_redirect_response=False)
        event.refresh_from_db()
        self.assertOk(self.client.get(event.picture.url), binary=True)
        copy = self.show('Concert again')
        copy_picture(event, copy)
        self.assertTrue(copy.picture)
        self.assertNotEqual(copy.picture.name, event.picture.name)
        self.assertEqual(decks.slide(decks.add(self.deck, event=copy))['picture'], copy.picture)


class KeepingItRightTests(DeckCase):
    """What changed since the download, overrides hiding a change, and slides that don't fit."""

    def download(self, changed=False):
        response = self.client.get(reverse('events:deck-zip', args=[self.deck.pk]) + ('?changed=1' if changed else ''))
        return zipfile.ZipFile(io.BytesIO(response.content)).namelist()

    def test_slides_changed_or_new_since_the_download_are_tagged_and_downloaded_alone(self):
        concert = self.show('Concert', days=10, services=[self.sound])
        decks.add(self.deck, event=concert)
        decks.add(self.deck, event=self.show('Gala', days=12))
        # One left off for members keeps its number on the page, so the files skip it
        decks.add(self.deck, event=self.show('Hidden', days=9, visibility='officers'))
        page = self.deck.get_absolute_url()
        self.assertNotContains(self.client.get(page), 'since the download')
        self.assertEqual([name[:3] for name in self.download()], ['02-', '03-'])
        self.assertNotContains(self.client.get(page), 'since the download')
        Event2019.objects.filter(pk=concert.pk).update(datetime_start=concert.datetime_start + DAY / 24)
        crew_row(event=concert, tier=Position.CHIEF, departments=[self.sound], person=person('Sam', 'Tran'))
        decks.add(self.deck, event=self.show('Late show', days=20))
        response = self.client.get(page)
        self.assertContains(response, 'Changed since the download')
        self.assertContains(response, 'New since the download')
        self.assertContains(response, 'Download changed slides only (2)')
        names = self.download(changed=True)
        self.assertEqual([name[:3] for name in names], ['02-', '04-'])  # their places in the deck
        self.assertNotContains(self.client.get(page), 'since the download')

    def test_an_override_hiding_a_change_is_tagged_until_checked(self):
        concert = self.show('Concert', services=[self.sound])
        slide = decks.add(self.deck, event=concert)
        self.client.post(reverse('events:deck-slide', args=[slide.pk]),
                         {'when': 'Friday night', 'chief_%d' % self.sound.pk: 'Sam and Alex'})
        page = self.deck.get_absolute_url()
        self.assertNotContains(self.client.get(page), 'hides a change')
        Event2019.objects.filter(pk=concert.pk).update(datetime_start=concert.datetime_start + DAY)
        crew_row(event=concert, tier=Position.CHIEF, departments=[self.sound], person=person('Ana', 'Cruz'))
        response = self.client.get(page)
        self.assertContains(response, 'Your when hides a change')
        self.assertContains(response, 'Your Sound chief line hides a change: it now says &quot;Sound: Ana Cruz&quot;.')
        self.client.post(reverse('events:deck-slide-checked', args=[slide.pk]))
        self.assertNotContains(self.client.get(page), 'hides a change')
        slide.refresh_from_db()
        self.assertEqual(slide.when, 'Friday night')  # kept, as asked

    def test_a_slide_that_doesnt_fit_even_smaller_is_tagged(self):
        shown = {'title': 'Concert', 'when': 'Fri', 'where': 'Hall', 'confirmed': True, 'off': False, 'wanted': True,
                 'line': '', 'parts': [], 'picture': None,
                 'departments': [{'label': 'Sound %d' % number, 'chief': None, 'pitch': 'A pitch that runs on. ' * 6,
                                  'services': ['Big speakers']} for number in range(7)]}
        self.assertTrue(slides.fits(shown))
        shown['departments'] = [dict(line, label='%s %d' % (line['label'], number))
                                for number in range(3) for line in shown['departments']]
        self.assertFalse(slides.fits(shown))
