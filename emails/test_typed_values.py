"""What people typed (a name, an event's name) goes into a letter as it reads, and emails go only where there is an address
and link only to a page that is there."""
import datetime
import uuid
from html import unescape

from django.test import TestCase
from django.utils import timezone
from django.utils.html import strip_tags

from data.models import ClubDetails
from emails import generators, letters
from events.models import OrganizationTransfer, ReportReminder
from events.tests.generators import Event2019Factory, EventFactory, OrgFactory, UserFactory

ODD = '**Bold** [Show](http://evil.example) __now__ www.evil.example me@evil.example # 1 {event}'


class TypedValueTests(TestCase):

    def test_the_text_part_has_a_value_exactly_as_typed(self):
        made = letters.context('Hi {first_name},\n\n**See** [us](https://x.test/).', {'first_name': ODD})
        self.assertEqual(made['letter_text'], 'Hi %s,\n\nSee us (https://x.test/).' % ODD)

    def test_no_part_of_a_value_is_a_link_or_bold(self):
        made = letters.context('Hi {first_name}, see https://x.test/ or ask@x.test', {'first_name': ODD})
        html = made['letter_html']
        self.assertEqual(html.count('<a '), 2)  # the letter's own two
        self.assertNotIn('<strong>', html)
        for words in ('[Show](http://evil.example)', 'www.evil.example', 'me@evil.example', '# 1 {event}'):
            self.assertIn(words, html)

    def test_a_value_reads_as_typed_whatever_signs_are_in_it(self):
        for value in ('~~Not~~ canceled', 'R&amp;B &lt;live&gt;', '2027. A Show', 'A Show ...', '`Code` "Night"', '| a | b |'):
            for body in ('{event}', 'You owe a report for **{event}** today.'):
                html = letters.context(body, {'event': value})['letter_html']
                self.assertEqual(unescape(strip_tags(html)).strip(), body.replace('**', '').format(event=value))
        # A name saved with a new line in it stays one name, not the start of a list or a heading
        html = letters.context('{event}', {'event': 'A Show\n1. Night\n\n# Two'})['letter_html']
        self.assertIn('>A Show 1. Night # Two</p>', html)

    def test_our_own_words_keep_their_link(self):
        made = letters.context('{meetings}', letters.welcome_values(UserFactory.create(), []))
        self.assertIn('href="https://lnl.wpi.edu/contact"', made['letter_html'])
        self.assertIn('https://lnl.wpi.edu/contact', made['letter_text'])

    def test_an_email_drawn_with_the_letter_tag_says_the_name_as_typed_too(self):
        event = Event2019Factory.create(event_name='**Example** [Show](http://evil.example)')
        email = generators.ReportReminderEmailGenerator(
            reminder=ReportReminder(event=event, crew_chief=UserFactory.create()),
            context={'about': event, 'event': event, 'report': True, 'hours': False, 'write_url': '/write/'}).email
        self.assertIn('report for **Example** [Show](http://evil.example)', email.body)
        self.assertNotIn('href="http://evil.example', email.alternatives[0][0])


class BillLinkTests(TestCase):

    def bill(self, event):
        email = generators.BillingEmailGenerator(event=event, body='Attached.', to_emails=['client@example.com']).email
        return email.body, email.alternatives[0][0]

    def test_only_an_event_with_a_workday_form_links_to_it(self):
        for part in self.bill(EventFactory.create(event_name='Old Show')):
            self.assertIn('Old Show', part)
            self.assertNotIn('enter-worktag', part)
            self.assertNotIn('Pay with Workday', part)
        event = Event2019Factory.create(event_name='New Show')
        for part in self.bill(event):
            self.assertIn('/enter-worktag/%d/?verification=%s' % (event.pk, event.workday_form_hash), part)


class CopyTests(TestCase):

    def test_the_treasurer_gets_a_copy_of_a_bill_and_its_replies_and_the_vp_a_copy_of_a_survey(self):
        event = Event2019Factory.create(event_name='Example Show')
        bill = generators.BillingEmailGenerator(event=event, to_emails=['client@example.com']).email
        self.assertEqual((bill.to, bill.bcc, bill.reply_to),
                         (['client@example.com'], [ClubDetails().treasurer_email], [ClubDetails().treasurer_email]))
        survey = generators.SurveyEmailGenerator(event=event, to_emails='client@example.com').email
        self.assertEqual((survey.to, survey.bcc), (['client@example.com'], [ClubDetails().vp_list_email]))


class CallTimeTests(TestCase):

    def test_a_message_leaves_out_this_year_only(self):
        from data.templatetags.lnldb_tags import format_range, short_day, short_when
        now = timezone.localtime().replace(month=6, day=9, hour=13, minute=0)
        later = now.replace(year=now.year + 1)
        self.assertEqual(short_when(now), now.strftime('%a, %b 9 · 1:00\u00a0PM'))
        self.assertEqual(short_day(now.date()), now.strftime('%a, %b 9'))
        self.assertIn(str(later.year), short_when(later))
        self.assertIn(str(later.year), format_range(now, later, short=True))  # one year shown means both are

    def test_the_call_time_is_written_as_the_site_writes_times(self):
        start = timezone.make_aware(datetime.datetime(2027, 4, 3, 19))
        event = Event2019Factory.create(event_name='Example Show', datetime_start=start,
                                        datetime_end=start + datetime.timedelta(hours=3))
        position = event.positions.create(person=UserFactory.create(), tier='chief',
                                          call_time=start - datetime.timedelta(hours=3))
        email = generators.CcAddEmailGenerator(position=position).email
        for part in (email.body, email.alternatives[0][0]):
            self.assertIn('Call time: Sat, Apr 3, 2027 \u00b7 4:00\u00a0PM.', part)


class HandoverTests(TestCase):

    def test_somebody_with_no_address_is_left_out(self):
        nobody, person = UserFactory.create(), UserFactory.create()
        nobody.email = ''
        for address, to in (('', []), ('board@example.com', ['board@example.com'])):
            transfer = OrganizationTransfer(org=OrgFactory.create(name='Example Board %s' % address, exec_email=address),
                                            initiator=person, old_user_in_charge=nobody, new_user_in_charge=person,
                                            uuid=uuid.uuid4())
            email = generators.generate_transfer_email(transfer)
            self.assertEqual((email.to, email.bcc), (to, [ClubDetails().webmaster_email]))
