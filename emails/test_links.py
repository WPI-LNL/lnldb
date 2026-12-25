"""Links in a letter and in what somebody typed for one email: an email is read away from the site, so each has to carry
the site's address."""
from django.template import Context, Template
from django.test import SimpleTestCase, override_settings

from . import letters


@override_settings(ALLOWED_HOSTS=['lnl.example.edu'], SESSION_COOKIE_SECURE=True)
class SiteLinkTests(SimpleTestCase):
    def test_a_link_typed_without_the_sites_address_gets_it_in_both_parts(self):
        typed = 'See [the calendar](/list) and ![the plan](/static/img/plan.png).'
        html = letters.to_html(typed)
        self.assertIn('href="https://lnl.example.edu/list"', html)
        self.assertIn('src="https://lnl.example.edu/static/img/plan.png"', html)
        self.assertNotIn('="/', html)
        self.assertEqual(letters.to_text('See [the calendar](/list).'), 'See the calendar (https://lnl.example.edu/list).')

    def test_a_link_with_an_address_of_its_own_is_left_as_typed(self):
        typed = '[us](https://lnl.wpi.edu/contact), [them](//other.example/page) and [mail](mailto:lnl@wpi.edu)'
        html = letters.to_html(typed)
        for address in ('https://lnl.wpi.edu/contact', '//other.example/page', 'mailto:lnl@wpi.edu'):
            self.assertIn('href="%s"' % address, html)
        self.assertNotIn('lnl.example.edu', html + letters.to_text(typed))

    def test_a_message_typed_for_one_email_gets_it_too(self):
        drawn = Template('{% load letters %}{{ message|letter_html }}|{{ message|letter_text }}').render(
            Context({'message': 'The [agenda](/db/meetings/) is up.'}))
        self.assertEqual(drawn.count('https://lnl.example.edu/db/meetings/'), 2)
