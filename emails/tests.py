"""The emails (docs/reference/emails.rst): every template renders and keeps the layout rules, the letters officers
edit, and the preview page."""
from importlib import import_module

from data.tests.util import ViewTestCase
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.db import connection
from django.template.loader import render_to_string
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse
from . import generators
from .models import Letter
from accounts.models import MembershipSettings, User
from events.models import Category
from events.tests.generators import Event2019Factory
from finance.models import Billing
import logging
import pathlib
import re
from types import SimpleNamespace
from unittest import mock

from . import letters, previews


logging.disable(logging.WARNING)


class BodyTests(ViewTestCase):
    def test_what_people_typed_is_text_and_not_html(self):
        event = Event2019Factory.create(event_name='Show')
        body = 'They said: <b>yes</b> & more\nhttps://example.test/'
        for email in (generators.DefaultLNLEmailGenerator(body=body), generators.EventEmailGenerator(event=event, body=body),
                      generators.BillingEmailGenerator(event=event, body=body)):
            html = email.email.alternatives[0][0]
            self.assertIn('They said: &lt;b&gt;yes&lt;/b&gt; &amp; more<br>', html)
            self.assertIn('<a href="https://example.test/"', html)

    def test_every_pay_link_in_a_bill_email_carries_its_key(self):
        event = Event2019Factory.create(event_name='Show')
        link = '%s?verification=%s' % (reverse('events:worktag-form', args=[event.pk]), event.workday_form_hash)
        self.user.user_permissions.add(Permission.objects.get(codename='bill_event'))
        billing = Billing.objects.create(event=event, date_billed=timezone.now().date(), amount=10)
        response = self.client.get(reverse('finance:bill-email', args=[event.pk, billing.pk]))
        self.assertIn(link, response.context['form'].initial['message'])
        self.assertEqual(response.context['form'].initial['subject'], 'Invoice for LNL Services for Show')
        email = generators.BillingEmailGenerator(event=event, body='Thanks').email
        self.assertIn(link, email.body)
        self.assertIn(link, email.alternatives[0][0])

    def test_a_training_request_is_kept_when_the_mail_server_is_down(self):
        from projection.models import PITLevel, PitRequest
        for codename in ('view_pits', 'edit_pits'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        level = PITLevel.objects.create(name_short='P1', name_long='PIT1', ordering=1)
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')), \
                self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(reverse('projection:pit-request'), {'level': level.pk}), reverse('projection:pit-request'))
            asked = PitRequest.objects.get()
            self.client.post(reverse('projection:manage-request', args=[asked.pk]), {
                'main-level': level.pk, 'main-scheduled_for_0': '2030-01-05', 'main-scheduled_for_1': '20:00',
                'main-scheduled_for': '2030-01-05 20:00', 'main-approved': 'on'})
        asked.refresh_from_db()
        self.assertTrue(asked.approved)

    def test_a_training_request_keeps_its_links(self):
        from events.models import get_host
        from projection.models import PITLevel
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        self.user.first_name = '<i>Pat</i>'
        self.user.save()
        level = PITLevel.objects.create(name_short='P1', name_long='PIT1', ordering=1)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('projection:pit-request'), {'level': level.pk})
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('Projectionist: &lt;i&gt;Pat&lt;/i&gt;', html)
        self.assertIn('<a href="%s"' % (get_host() + reverse('projection:pit-schedule')), html)


class NoticePageTests(ViewTestCase):
    def test_an_address_with_no_notice_is_not_found(self):
        for page in ('announce', 'announcecc'):
            for slug in ('abc', '-', '00000000-0000-0000-0000-000000000000'):
                self.assertEqual(self.client.get('/email/%s/%s/' % (page, slug)).status_code, 404, (page, slug))


class SubjectTests(TestCase):
    def test_a_subject_is_always_one_line(self):
        message = generators.DefaultLNLEmailGenerator(subject='Canceled: Client\r\nshow', body='Hi')
        message.send()
        self.assertEqual(mail.outbox[0].subject, 'Canceled: Client show')


class EmailLookTests(TestCase):
    """Every email renders on the shared base, its text part is real text, and nothing is loaded from elsewhere."""

    def test_every_email_template_has_a_sample(self):
        root = pathlib.Path(__file__).resolve().parents[1] / 'site_tmpl'
        found = {p.relative_to(root).with_suffix('').as_posix() for p in root.glob('emails/email_*.html')}
        found |= {'finance/emails/billing_digest'}
        found -= {'emails/email_base'}
        self.assertEqual(found - {sample.template for sample in previews.SAMPLES.values()}, set())

    def test_every_email_renders(self):
        for key in previews.SAMPLES:
            with self.subTest(key):
                subject, html, text = previews.build(key)
                self.assertIn('WPI Lens and Lights', html)
                self.assertIn('mailto:lnl@wpi.edu', html)
                self.assertTrue(text.strip())

    def test_the_text_part_is_text(self):
        for key in previews.SAMPLES:
            with self.subTest(key):
                _, _, text = previews.build(key)
                self.assertNotRegex(text, r'&(amp|#\d+|#x[0-9a-f]+|quot|lt|gt);')
                self.assertNotRegex(text, r'</?[a-z][^>]*>')
                self.assertNotIn('\n\n\n', text)
        self.assertIn('Spring Fling & Battle of the Bands', previews.build('crew')[2])

    def test_nothing_is_loaded_from_elsewhere(self):
        for key in previews.SAMPLES:
            with self.subTest(key):
                _, html, _ = previews.build(key)
                self.assertNotIn('<img', html)
                self.assertNotIn('<link', html)
                self.assertNotIn('url(', html)
                self.assertNotRegex(html, r'src="https?:')

    def test_nothing_is_wider_than_a_phone(self):
        """#605: only Outlook's own table, inside its conditional comment, has a fixed width."""
        for key in previews.SAMPLES:
            with self.subTest(key):
                _, html, _ = previews.build(key)
                html = re.sub(r'<!--\[if mso\]>.*?<!\[endif\]-->', '', html, flags=re.S)
                widths = [int(w) for w in re.findall(r'width="(\d+)"', html)]
                widths += [int(w) for w in re.findall(r'(?<![-\w])width:\s*(\d+)px', html)]
                self.assertEqual([w for w in widths if w > 320], [])

    def test_a_notices_message_is_drawn_as_a_letter_is(self):
        """What the Secretary types keeps the emails' rules: styles on each tag, a bare link is a link, nothing links
        into the site (an address without its host is broken in a mail client), and the text part has no stars."""
        typed = ("Hi all,\nBring a friend.\n\nSign up at https://lnl.example.com/join or write lnl-s@example.com. "
                 "Ask @jlee. **Vote** on [the truck](https://example.com/truck).")
        notice = previews._notice()
        notice.message = notice.addtl_message = typed
        for template in ('emails/email_notice', 'emails/email_notice_cc'):
            with self.subTest(template):
                html = render_to_string(template + '.html', {'object': notice})
                text = generators.render_text(template + '.txt', {'object': notice})
                self.assertIn('<p style="margin:0 0 16px;">Hi all,<br', html)
                self.assertIn('href="https://lnl.example.com/join"', html)
                self.assertIn('href="mailto:lnl-s@example.com"', html)
                self.assertNotRegex(html, r'href="/(?!/)')
                self.assertIn('Vote on the truck (https://example.com/truck).', text)
                self.assertNotIn('**', text)

    def test_a_notice_says_when_its_meeting_is(self):
        """A message with no time in it left the time out of the whole email."""
        for part in previews.build('meeting-notice', ('Meeting', 'Come along.'))[1:]:
            self.assertRegex(part, r'Meeting notice for \w+, [^<]*7:00\sPM in Campus Center 219')

    def test_what_leaves_the_club_has_no_nicknames(self):
        """Anyone with the link reads a crew list's page, and a handover goes to the client."""
        person = User(first_name='Riley', last_name='Moss', nickname='Mossy')
        notice = previews._notice()
        notice.reverse_ordered_events[0].chiefs[0].person = person
        transfer = previews.SAMPLES['transfer'].context()
        transfer['object'].initiator = transfer['object'].old_user_in_charge = transfer['object'].new_user_in_charge = person
        for template, context in (('email_notice_cc', {'object': notice}), ('email_transfer', transfer)):
            for ending in ('.html', '.txt'):
                drawn = render_to_string('emails/%s%s' % (template, ending), context)
                self.assertIn('Riley Moss', drawn)
                self.assertNotIn('Mossy', drawn)
                # Someone with no name yet is their username, never a blank
                person.first_name = person.last_name = ''
                person.username = 'rmoss'
                self.assertIn('[rmoss]', render_to_string('emails/%s%s' % (template, ending), context))
                person.first_name, person.last_name = 'Riley', 'Moss'

    def test_a_table_of_events_is_read_out_as_a_table(self):
        """Only a table that lays the email out is role="presentation": one with headings keeps them for a screen reader."""
        for key in previews.SAMPLES:
            with self.subTest(key):
                self.assertNotRegex(previews.build(key)[1], r'<table role="presentation"[^>]*>\s*<tr[^>]*>\s*<th')
        self.assertIn('<th', previews.build('billing-digest')[1])  # finance's digest is all tables of this kind

    def test_the_opt_out_link_has_no_slash(self):
        """#995: the address with a trailing slash is a broken page."""
        _, html, text = previews.build('meeting-notice')
        self.assertIn('href="https://lnl.wpi.edu/legal/opt-out"', html)
        self.assertIn('https://lnl.wpi.edu/legal/opt-out\n', text)
        for key in previews.SAMPLES:
            self.assertNotIn('opt-out/', ''.join(previews.build(key)[1:]))

    def test_a_message_cannot_write_html(self):
        html = render_to_string('emails/email_generic.html', {'subject': 'Hi', 'body': '<b>bold</b> & co'})
        self.assertIn('&lt;b&gt;bold&lt;/b&gt; &amp; co', html)

    def test_the_plain_message_sample_is_a_notice_the_site_sends(self):
        """The preview lists what the site sends, and nobody emails a client that their event was declined
        (events/notices.py), so the sample is the crew's notice, in the notice's own words."""
        from django.utils.formats import date_format
        from events.notices import NOTICES
        sample, event = previews.SAMPLES['generic'], previews._event()
        words = {'event': event.event_name, 'when': date_format(event.datetime_start, 'l, F j, Y'), 'status': '',
                 'by': '', 'reason': ''}
        self.assertIn((sample.subject, sample.context()['body'].split('\n')[0]),
                      [(notice.subject.format(**words), notice.body.format(**words)) for notice in NOTICES])

    def test_the_billing_digest_sample_has_every_list_and_the_subject_they_give(self):
        from finance.management.commands.billing_digest import LISTS, subject_for
        sample = previews.SAMPLES['billing-digest']
        found = sample.context()
        self.assertEqual([key for key, _ in LISTS if not found.get(key)], [])
        self.assertEqual(sample.subject, subject_for(found))

    def test_the_welcome_greets_by_nickname_or_first_name(self):
        _, html, text = previews.build('welcome')
        self.assertIn('Hi Jordan,', text)
        values = letters.welcome_values(previews.Person(first_name='Jordan', last_name='Lee', nickname='Jo'), [])
        self.assertEqual(values['first_name'], 'Jo')
        self.assertIn('lnl.wpi.edu/contact', values['meetings'])
        self.assertNotIn('outlook.office.com', html)

    def test_a_typed_name_in_the_welcome_is_text_and_the_meetings_keep_their_bold(self):
        values = {'first_name': '[Jo](https://example.com) *Lee*', 'meetings': ['**General**: Wednesdays']}
        made = letters.context('Hi {first_name},\n\n{meetings}', values)
        self.assertNotIn('<a ', made['letter_html'])
        self.assertNotIn('<em', made['letter_html'])
        self.assertIn('[Jo](https://example.com) *Lee*', made['letter_html'])
        self.assertIn('General</strong>', made['letter_html'])
        self.assertEqual(made['letter_text'], 'Hi [Jo](https://example.com) *Lee*,\n\n- General: Wednesdays')
        # The line for a term with no meetings is ours, and reads the same
        self.assertIn('href="https://lnl.wpi.edu/contact"', letters.context('{meetings}', letters.welcome_values(
            previews.Person(first_name='Jordan', last_name='Lee', nickname=''), []))['letter_html'])


class LetterTests(TestCase):
    """Placeholders, the warnings, and how a letter's Markdown becomes the two parts of an email."""

    def test_placeholders_are_filled_and_lists_go_one_to_a_line(self):
        self.assertEqual(letters.fill('Hi {first_name}, {nope}\n{meetings}', {'first_name': 'Jo', 'meetings': ['A', 'B']}),
                         'Hi Jo, {nope}\n- A\n- B')

    def test_a_list_in_a_subject_stays_on_one_line(self):
        # A newline in a subject raises BadHeaderError when sent, which the welcome email's send didn't catch
        with mock.patch.object(letters, 'words', return_value=('Welcome {meetings}', 'Hi')):
            message = letters.email('welcome', {'first_name': 'Jo', 'meetings': ['A', 'B']}, ['jo@example.com'])
        self.assertEqual(message.email.subject, 'Welcome - A - B')

    def test_unknown_and_missing_placeholders_are_warned_about(self):
        found = letters.problems('welcome', 'Hi', 'Hi {first_name} {firstname}')
        self.assertEqual(len(found), 2)
        self.assertIn('{firstname}', found[0])
        self.assertIn('{meetings} is missing', found[1])
        self.assertEqual(letters.problems('welcome', 'Hi', 'Hi {first_name}\n{meetings}'), [])

    def test_what_is_typed_as_html_stays_text(self):
        html = letters.to_html('<b>bold</b> & <script>x</script> [a](javascript:alert(1))')
        self.assertIn('&lt;b&gt;bold&lt;/b&gt;', html)
        self.assertNotIn('<script', html)
        self.assertNotIn('javascript:', html)

    def test_only_the_sites_own_html_is_in_a_letter(self):
        html = letters.to_html('![x](y.png\\"class=big//) and ![Plan](https://a.example/b.png)')
        self.assertNotIn('class=', html)
        self.assertEqual(html.count('<img'), 1)

    def test_styles_go_only_on_tags(self):
        html = letters.to_html('[a](https://lnl.wpi.edu "<p <a")')
        self.assertEqual(html.count('style='), 2)  # the paragraph's and the link's

    def test_a_list_is_indented_whether_bulleted_or_numbered(self):
        self.assertIn('<ul style="margin:0 0 16px; padding-left:22px;">', letters.to_html('- one\n- two'))
        self.assertIn('<ol style="margin:0 0 16px; padding-left:22px;">', letters.to_html('1. one\n2. two'))
        # The welcome's meetings are a list, so the email a new member gets has it
        self.assertIn('<ul style="margin:0 0 16px; padding-left:22px;">', previews.build('welcome', ('Hi', '{meetings}'))[1])

    def test_links_and_addresses(self):
        html = letters.to_html('See https://lnl.wpi.edu/list. Write to lnl-s@wpi.edu or [us](https://lnl.wpi.edu/contact).')
        self.assertIn('<p style="margin:0 0 16px;">', html)
        self.assertIn('<a style="color:#0b57d0;" href="https://lnl.wpi.edu/list">', html)
        self.assertIn('href="mailto:lnl-s@wpi.edu"', html)
        self.assertEqual(letters.to_text('**Slack**: [us](https://x.test/) and [https://y.test](https://y.test)'),
                         'Slack: us (https://x.test/) and https://y.test')
        self.assertEqual(letters.to_text('![Map](https://x.test/a.webp) ![](https://x.test/b.webp)'),
                         'Map (https://x.test/a.webp) https://x.test/b.webp')

    def test_the_text_part_keeps_an_address_with_double_underscores(self):
        for address in ('https://x.test/d/1a__b__c/edit', 'https://x.test/d/__b__/edit', 'https://x.test/open?id=__b__'):
            self.assertEqual(letters.to_text('__Look__: [plan](%s)' % address), 'Look: plan (%s)' % address)
        self.assertEqual(letters.to_text('**Tech**s'), 'Techs')

    def test_a_name_with_a_bar_reads_as_typed(self):
        self.assertIn('Dance | Drama', letters.to_html(letters.escape_markdown('Dance | Drama')))

    def test_the_bill_samples_pay_link_is_the_one_its_button_has(self):
        link = reverse('events:worktag-form', args=[1234]) + '?verification=preview'
        self.assertTrue(letters.KINDS['bill'].sample['pay_link'].endswith(link))
        self.assertIn(link + '"', previews.build('bill')[1])

    def test_the_meeting_notice_preview_uses_the_letter(self):
        subject, html, text = previews.build('meeting-notice', ('{meeting_type} soon', 'Come on {date}.'))
        self.assertEqual(subject, 'General soon')
        self.assertIn('Come on %s.' % previews.sample_values('meeting-notice')['date'], text)


class WelcomeNumbersTests(TestCase):
    """What makes someone active, in the welcome letter, follows the settings that decide it."""

    def says(self):
        subject, body = letters.words('welcome')
        text = letters.context(body, letters.welcome_values(
            previews.Person(first_name='Jo', last_name='Lee', nickname=''), []))['letter_text']
        return text[text.index('attend '):].split('.')[0]

    def test_the_numbers_and_categories_are_the_settings_own(self):
        rules = MembershipSettings.load()
        rules.activation_meetings, rules.activation_events = 3, 5
        rules.save()
        Category.objects.update(required_for_activation=False)
        self.assertEqual(self.says(), 'attend 3 meetings and work 5 events')
        for name in ('Lighting', 'DJ', 'Sound'):
            Category.objects.update_or_create(name=name, defaults={'required_for_activation': True})
        rules.activation_meetings, rules.activation_events = 1, 7
        rules.save()
        words = self.says()
        self.assertTrue(words.startswith('attend 1 meeting and work 7 events, with at least one '), words)
        for name in ('one lighting', 'one DJ', 'one sound'):
            self.assertIn(name, words)
        self.assertTrue(words.endswith(' event among them'), words)

    def test_a_saved_letter_changes_only_where_it_has_the_old_sentence(self):
        change = import_module('emails.migrations.0011_welcome_numbers_and_slack_welcome')
        welcome, slack = Letter.objects.filter(key='welcome'), Letter.objects.filter(key='slack-welcome')
        for before, after in (('To join, %s Bye' % change.OLD, 'To join, %s Bye' % change.NEW),
                              ('Attend 4 meetings.', 'Attend 4 meetings.')):
            welcome.update(body=before)
            slack.update(subject='Our own')
            change.forward(apps, None)
            self.assertEqual((welcome.get().body, slack.get().subject), (after, 'Our own'))
            change.back(apps, None)
            self.assertEqual((welcome.get().body, slack.exists()), (before, False))
            change.forward(apps, None)
        self.assertEqual((slack.get().subject, slack.get().body), letters.words('slack-welcome'))
        self.assertEqual(slack.get().body, letters.SLACK_WELCOME_BODY)

    def test_the_bill_letters_sign_as_the_site_does_unless_reworded(self):
        change = import_module('emails.migrations.0012_bill_letters_signature')
        editor = SimpleNamespace(connection=connection)
        for key in ('bill', 'multibill'):
            self.assertTrue(Letter.objects.get(key=key).body.endswith('\nWPI Lens and Lights Treasurer'))
        bill = Letter.objects.filter(key='bill')
        for before, after in (('Pay us.\n\nWPI Lens & Lights Treasurer', 'Pay us.\n\nWPI Lens and Lights Treasurer'),
                              ('Pay us.\n\nThe Lens & Lights bursar', 'Pay us.\n\nThe Lens & Lights bursar')):
            bill.update(body=before)
            change.resign(change.OLD, change.NEW)(apps, editor)
            self.assertEqual(bill.get().body, after)
            change.resign(change.NEW, change.OLD)(apps, editor)
            self.assertEqual(bill.get().body, before)

    def test_officers_may_see_the_list_and_no_longer_once_rolled_back(self):
        change = import_module('emails.migrations.0011_welcome_numbers_and_slack_welcome')
        officer = Group.objects.create(name='Officer')
        change.let_officers_look(apps, None)
        self.assertEqual([p.codename for p in officer.permissions.all()], ['view_letter'])
        change.stop_them(apps, None)
        self.assertFalse(officer.permissions.exists())


class EmailPreviewPageTests(ViewTestCase):
    """The preview is for officers, and sends nothing."""

    def test_officers_see_every_email(self):
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        response = self.client.get(reverse('emails:preview-list'))
        self.assertEqual(response.status_code, 200)
        for key in previews.SAMPLES:
            self.assertOk(self.client.get(reverse('emails:preview', args=[key])))
            response = self.client.get(reverse('emails:preview-html', args=[key]) + '?nostyle=1')
            self.assertOk(response)
            self.assertNotIn(b'<style>', response.content)
        self.assertEqual(self.client.get(reverse('emails:preview', args=['nothing'])).status_code, 404)
        self.assertEqual(mail.outbox, [])

    def test_a_slack_message_is_not_drawn_as_an_email(self):
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        page = self.client.get(reverse('emails:preview', args=['slack-welcome']))
        self.assertContains(page, 'Its words, as typed')
        self.assertNotContains(page, '<iframe')
        drawn = self.client.get(reverse('emails:preview-html', args=['slack-welcome']))
        self.assertContains(drawn, '*Default channels*')
        self.assertContains(drawn, '&gt;*Reply in threads.*')  # typed text, never HTML
        self.assertNotContains(drawn, 'Contact us')

    def test_others_are_refused(self):
        self.assertEqual(self.client.get(reverse('emails:preview-list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('emails:preview-html', args=['welcome'])).status_code, 403)


class LetterEditorTests(ViewTestCase):
    """Editing a letter on the site: who may, the warnings, the test send, the history, and that what is sent follows."""

    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        self.url = reverse('emails:letter-edit', args=['welcome'])

    def may_edit(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_membership'))

    def test_only_its_owner_may_edit_it(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertNotContains(self.client.get(reverse('emails:preview-list')), self.url)
        self.may_edit()
        self.assertContains(self.client.get(self.url), '>Save changes</button>')
        # One name and one color for it, on the list and on the letter's own page
        self.assertContains(self.client.get(reverse('emails:preview', args=['welcome'])),
                            '<a class="btn btn-outline-primary" href="%s">' % self.url)
        self.assertContains(self.client.get(reverse('emails:preview-list')), self.url)
        self.assertEqual(self.client.get(reverse('emails:letter-edit', args=['meeting-notice'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('emails:letter-edit', args=['bill'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('emails:letter-edit', args=['nothing'])).status_code, 404)

    def test_whoever_may_edit_a_letter_may_look_at_it(self):
        self.user.groups.clear()
        pages = [reverse('emails:' + name, args=['welcome']) for name in ('preview', 'preview-html')]
        for page in pages:
            self.assertOk(self.client.get(page), 403)
        self.may_edit()
        for page in pages + [self.url]:
            self.assertOk(self.client.get(page))
        self.assertNotContains(self.client.get(pages[0]), 'class="lnl-page-back"')  # the list is the officers'
        self.assertOk(self.client.get(reverse('emails:preview-list')), 403)
        for key in ('meeting-notice', 'transfer', 'nothing'):  # another letter, not a letter, no email
            for name in ('preview', 'preview-html'):
                self.assertOk(self.client.get(reverse('emails:' + name, args=[key])), 403)

    def test_the_list_shows_a_letters_saved_subject(self):
        from emails.models import Letter
        Letter.objects.filter(key='welcome').update(subject='Hello {first_name}')
        response = self.client.get(reverse('emails:preview-list'))
        self.assertContains(response, 'Hello Jordan')
        self.assertContains(response, 'General meeting on %s' % previews.sample_values('meeting-notice')['date'])

    def test_a_wrong_placeholder_needs_save_anyway(self):
        from emails.models import Letter
        self.may_edit()
        data = {'subject': 'Welcome!', 'body': 'Hi {firstname}', 'save': ''}
        response = self.client.post(self.url, data)
        self.assertContains(response, '{firstname} is not a placeholder')
        self.assertContains(response, 'Save anyway')
        self.assertContains(response, 'alert-danger')
        self.assertContains(response, 'data-typed')  # so the preview is redrawn with these words, not the saved ones
        self.assertNotContains(self.client.get(self.url), 'data-typed')
        self.assertEqual(Letter.objects.get(key='welcome').subject, 'Welcome to LNL!')
        self.client.post(self.url, dict(data, anyway='on'))
        self.assertEqual(Letter.objects.get(key='welcome').body, 'Hi {firstname}')

    def test_two_people_with_a_letter_open_keep_what_each_changed(self):
        from emails.models import Letter
        self.may_edit()
        opened = self.client.get(self.url).context['form'].opened_with
        body = Letter.objects.get(key='welcome').body
        Letter.objects.filter(key='welcome').update(subject='Theirs')
        page = self.client.post(self.url, {'subject': 'Mine', 'body': body, 'opened': opened, 'save': ''})
        self.assertContains(page, 'Theirs', status_code=409)
        self.assertContains(page, 'value="Mine"', status_code=409)
        self.assertEqual(Letter.objects.get(key='welcome').subject, 'Theirs')
        self.client.post(self.url, {'subject': 'Mine', 'body': body, 'opened': page.context['form'].opened_with, 'save': ''})
        self.assertEqual(Letter.objects.get(key='welcome').subject, 'Mine')
        # Another box than the one changed since: both are kept
        self.client.post(self.url, {'subject': 'Welcome to LNL!', 'body': body + ' More.', 'opened': opened, 'save': ''})
        letter = Letter.objects.get(key='welcome')
        self.assertEqual((letter.subject, letter.body.endswith(' More.')), ('Mine', True))

    def test_a_test_goes_to_the_editor_and_saves_nothing(self):
        from emails.models import Letter
        self.may_edit()
        self.user.email = 'secretary@example.com'
        self.user.save()
        self.client.post(self.url, {'subject': 'Hello {first_name}', 'body': 'Hi {first_name}\n{meetings}', 'test': ''})
        self.assertEqual([(m.subject, m.to) for m in mail.outbox], [('[Test] Hello Jordan', ['secretary@example.com'])])
        self.assertIn('lnl@wpi.edu', mail.outbox[0].from_email)
        self.assertEqual(Letter.objects.get(key='welcome').subject, 'Welcome to LNL!')

    def test_a_test_that_cant_go_says_so_and_keeps_what_was_typed(self):
        self.may_edit()
        data = {'subject': 'Hello', 'body': 'Brand new words {first_name}\n{meetings}', 'test': ''}
        self.user.email = ''
        self.user.save()
        page = self.client.post(self.url, data)
        self.assertContains(page, 'has no email address')
        self.assertContains(page, 'Brand new words')
        self.assertEqual(mail.outbox, [])
        self.user.email = 'secretary@example.com'
        self.user.save()
        with mock.patch('emails.views.EmailMultiAlternatives.send', side_effect=TimeoutError):
            page = self.client.post(self.url, data)
        self.assertContains(page, 'be sent. What you typed is still here')
        self.assertContains(page, 'Brand new words')

    def test_the_first_wording_can_be_put_back_after_one_change(self):
        from emails.models import Letter
        self.may_edit()
        self.assertNotContains(self.client.get(self.url), 'value="first"')
        self.client.post(self.url, {'subject': 'Hey', 'body': 'Changed {first_name}\n{meetings}', 'save': ''})
        self.assertContains(self.client.get(self.url), 'value="first"')
        self.client.post(self.url, {'put_back': 'first'})
        letter, kind = Letter.objects.get(key='welcome'), letters.KINDS['welcome']
        self.assertEqual((letter.subject, letter.body), (kind.subject, kind.body))

    def test_a_letter_never_saved_has_nothing_to_put_back(self):
        from emails.models import Letter
        self.may_edit()
        Letter.objects.filter(key='welcome').delete()
        self.assertEqual(self.client.post(self.url, {'put_back': 'first'}).status_code, 404)
        self.assertFalse(Letter.objects.filter(key='welcome').exists())

    def test_the_script_shows_only_the_latest_draft(self):
        """A browser showed it: on a slow line the answer to earlier words came last, and the preview went back to them.
        A dropped line leaves the preview as it was."""
        from django.contrib.staticfiles import finders
        with open(finders.find('js/letter-editor.js'), encoding='utf8') as script:
            script = script.read()
        self.assertIn('if (html && mine === turn) frame.srcdoc = html;', script)
        self.assertIn('.catch(function () { if (mine === turn) { shown = null; said.textContent = OLD; } })', script)
        self.assertIn("if (mine === turn) said.textContent = html ? '' : OLD;", script)

    def test_the_script_asks_only_for_words_the_preview_does_not_show(self):
        """A browser showed it: every arrow key in the box asked for the preview again, though nothing had changed. And
        words that could not be drawn are asked for again at the next key."""
        from django.contrib.staticfiles import finders
        with open(finders.find('js/letter-editor.js'), encoding='utf8') as script:
            script = script.read()
        self.assertIn('if (typed === shown) return;', script)
        self.assertIn("var shown = 'typed' in form.dataset ? null : words();", script)
        self.assertIn('if (!html && mine === turn) shown = null;', script)

    def test_a_longer_history_takes_no_more_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.may_edit()

        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(self.url))
            return len(queries)
        for number in range(2):
            self.client.post(self.url, {'subject': 'Hey', 'body': 'Wording %d {first_name}\n{meetings}' % number, 'save': ''})
        count()
        two = count()
        for number in range(2, 5):
            self.client.post(self.url, {'subject': 'Hey', 'body': 'Wording %d {first_name}\n{meetings}' % number, 'save': ''})
        self.assertContains(self.client.get(self.url), 'Put this one back', count=5)  # four older ones and the first
        self.assertEqual(count(), two)

    def test_the_list_reads_the_letters_once(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            self.assertOk(self.client.get(reverse('emails:preview-list')))
        self.assertEqual(len([query for query in queries if 'emails_letter' in query['sql']]), 1)

    def test_the_draft_preview_draws_what_is_typed(self):
        self.may_edit()
        response = self.client.post(reverse('emails:letter-draft', args=['welcome']),
                                    {'subject': 'x', 'body': 'Hiya {first_name}'})
        self.assertContains(response, 'Hiya Jordan')

    def test_an_older_wording_can_be_put_back(self):
        import reversion
        from emails.models import Letter
        from reversion.models import Version
        self.may_edit()
        letter = Letter.objects.get(key='welcome')
        with reversion.create_revision():
            letter.save()
        for body in ('First {first_name}\n{meetings}', 'Second {first_name}\n{meetings}'):
            self.client.post(self.url, {'subject': 'Welcome!', 'body': body, 'save': ''})
        older = Version.objects.get_for_object(letter)[1]
        self.assertEqual(older.field_dict['body'], 'First {first_name}\n{meetings}')
        self.client.post(self.url, {'put_back': older.pk})
        self.assertEqual(Letter.objects.get(key='welcome').body, 'First {first_name}\n{meetings}')

    def test_the_welcome_sent_uses_the_saved_words_and_falls_back_without_them(self):
        from emails.models import Letter
        person = previews.Person(first_name='Sam', last_name='Diaz', nickname=None)
        Letter.objects.filter(key='welcome').update(subject='Hey {first_name}', body='Hello {first_name}!')
        letters.email('welcome', letters.welcome_values(person, []), ['sam@example.com']).send()
        Letter.objects.filter(key='welcome').delete()
        letters.email('welcome', letters.welcome_values(person, []), ['sam@example.com']).send()
        self.assertEqual([m.subject for m in mail.outbox], ['Hey Sam', 'Welcome to LNL!'])
        self.assertIn('Hello Sam!', mail.outbox[0].body)

    def test_a_new_meeting_notice_starts_from_its_letter(self):
        from emails.models import Letter
        from meetings.forms import AnnounceSendForm
        from meetings.models import Meeting, MeetingType
        meeting = Meeting.objects.create(datetime=timezone.now() + timezone.timedelta(days=2),
                                         meeting_type=MeetingType.objects.create(name='Exec'))
        Letter.objects.filter(key='meeting-notice').update(subject='{meeting_type} at {time}', body='In {place}.')
        form = AnnounceSendForm(meeting)
        self.assertTrue(form.fields['subject'].initial.startswith('Exec at '))
        self.assertEqual(form.fields['message'].initial, 'In a room to be announced.')


class PartLettersTests(ViewTestCase):
    """Phase 3: the crew chief's resources, the survey and the report reminder are parts of their emails, and the bills
    start from the Treasurer's letters."""

    def setUp(self):
        super().setUp()
        from emails.models import Letter
        self.letter = Letter.objects

    def render(self, key):
        template = previews.SAMPLES[key].template
        context = dict(previews.SAMPLES[key].context(), subject='x')
        return render_to_string(template + '.html', context), render_to_string(template + '.txt', context)

    def test_the_saved_words_are_what_is_sent(self):
        self.letter.filter(key='crew-chief').update(body='Ask **Sam** for help: lnl-td@wpi.edu')
        self.letter.filter(key='survey').update(body='How was {event}?')
        self.letter.filter(key='report-reminder').update(body='Report on {event}, please.')
        html, text = self.render('crew-chief')
        self.assertIn('<strong>Sam</strong>', html)
        self.assertIn('href="mailto:lnl-td@wpi.edu"', html)
        self.assertIn('Ask Sam for help: lnl-td@wpi.edu', text)
        self.assertIn('How was Spring Fling & Battle of the Bands?', self.render('survey')[1])
        self.assertIn('Report on Spring Fling & Battle of the Bands, please.', self.render('report-reminder')[1])

    def test_a_typed_name_cant_make_a_link(self):
        from django.template import Context, Template
        self.letter.filter(key='survey').update(body='How was {event}?')
        name = '[Pay your bill here](https://evil.example/pay) *now*'
        html = Template('{% load letters %}{% letter "survey" "html" event=name %}').render(Context({'name': name}))
        self.assertNotIn('<a ', html)
        self.assertNotIn('<em>', html)
        self.assertIn('[Pay your bill here](https://evil.example/pay) *now*', html)

    def test_a_crew_member_gets_no_resources(self):
        self.assertNotIn('first event as a crew chief', self.render('crew')[1])

    def test_the_survey_subject_comes_from_its_letter(self):
        self.letter.filter(key='survey').update(subject='Tell us about {event}')
        self.assertEqual(letters.fill(letters.words('survey')[0], {'event': 'Gala'}), 'Tell us about Gala')

    def test_a_part_has_no_subject_to_edit(self):
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        self.user.user_permissions.add(Permission.objects.get(codename='approve_event'))
        url = reverse('emails:letter-edit', args=['crew-chief'])
        response = self.client.get(url)
        self.assertNotContains(response, 'name="subject"')
        self.client.post(url, {'body': 'New help list', 'save': ''})
        self.assertEqual(self.letter.get(key='crew-chief').body, 'New help list')

    def test_every_letter_has_a_preview_and_is_seeded(self):
        self.assertEqual(set(letters.KINDS) - set(previews.SAMPLES), set())
        self.assertEqual(set(self.letter.values_list('key', flat=True)), set(letters.KINDS))
