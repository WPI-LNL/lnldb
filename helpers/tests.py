"""``helpers/util.py``: following only this site's addresses, reading an id, and filling in a form class's arguments.
``helpers/challenges.py``: who counts as an officer or a site admin.
``helpers/admin.py``: which saved versions the admin opens."""
import json

import reversion
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse
from reversion.models import Version

from data.tests.util import ViewTestCase
from events.tests.generators import OrgFactory, UserFactory

from .admin import _readable
from .challenges import is_officer_or_superuser
from .util import curry_class, own_page, row_id, row_ids


class OwnRecordTests(ViewTestCase):
    """A version shows and reverts only its own record."""

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        with reversion.create_revision():
            self.client_row = OrgFactory.create(name='Paper Lantern Society')
        self.version = Version.objects.get_for_object(self.client_row).get()
        self.own = json.loads(self.version.serialized_data)

    def holding(self, rows):
        Version.objects.filter(pk=self.version.pk).update(
            serialized_data=rows if isinstance(rows, str) else json.dumps(rows))
        return Version.objects.get(pk=self.version.pk)

    def opens(self):
        page = self.client.get(reverse('admin:events_organization_revision',
                                       args=[self.client_row.pk, self.version.pk]), follow=True)
        return 'be opened. It was saved with' not in page.content.decode()

    def test_an_ordinary_version_opens(self):
        self.assertTrue(_readable(self.version))
        self.assertTrue(self.opens())

    def test_one_that_holds_another_kind_of_record_does_not(self):
        someone = UserFactory.create(is_superuser=False)
        theirs = {'model': 'accounts.user', 'pk': someone.pk, 'fields': {'username': someone.username}}
        for rows in ([theirs] + self.own, self.own + [theirs], [theirs]):
            self.assertFalse(_readable(self.holding(rows)))
            self.assertFalse(self.opens())

    def test_one_that_holds_another_record_of_its_kind_does_not(self):
        other = OrgFactory.create(name='Kite Repair Society')
        self.assertFalse(_readable(self.holding([dict(self.own[0], pk=other.pk)])))
        self.assertFalse(self.opens())

    def test_one_that_holds_no_record_does_not(self):
        for rows in ([], {}, self.own[0], [None], 'not json', '"%s"' % self.own[0]['model']):
            self.assertFalse(_readable(self.holding(rows)), rows)


class OwnPageTests(SimpleTestCase):
    def test_only_a_page_of_this_site_is_followed(self):
        request = RequestFactory().get('/')
        for address, expected in (('/db/events/', '/db/events/'), ('http://testserver/db/', 'http://testserver/db/'),
                                  ('https://example.com/db/', '/db/'), ('//example.com', '/db/'), ('', '/db/'),
                                  (None, '/db/')):
            self.assertEqual(own_page(request, address, '/db/'), expected, address)
        secure = RequestFactory().get('/', secure=True)
        self.assertEqual(own_page(secure, 'http://testserver/db/events/', '/db/'), '/db/')
        self.assertEqual(own_page(secure, 'https://testserver/db/events/', '/db/'), 'https://testserver/db/events/')


class WhoTests(SimpleTestCase):
    def test_a_site_admin_need_not_be_in_the_officer_group(self):
        self.assertTrue(is_officer_or_superuser(get_user_model()(is_superuser=True)))
        self.assertFalse(is_officer_or_superuser(AnonymousUser()))
        self.assertFalse(is_officer_or_superuser(None))


class RowIdTests(SimpleTestCase):
    def test_only_a_number_an_id_could_be_is_read(self):
        for text, expected in (('12', 12), (' 12 ', 12), ('', None), (None, None), ('abc', None), ('-1', None),
                               ('\u00b2', None), ('9' * 18, int('9' * 18)), ('9' * 19, None), ('9' * 5000, None)):
            self.assertEqual(row_id(text), expected, text)
        self.assertEqual(row_ids(['3', '\u00b2', '4']), [3, 4])


class EventForm(forms.Form):
    """ A form that takes an extra constructor argument, as the event formsets' forms do """
    name = forms.CharField()

    def __init__(self, event, *args, **kwargs):
        self.event = event
        super().__init__(*args, **kwargs)


class CurryClassTests(SimpleTestCase):
    def test_the_filled_in_argument_reaches_the_form(self):
        form = curry_class(EventForm, event='spring show')(data={'name': 'x'})
        self.assertEqual(form.event, 'spring show')
        self.assertTrue(form.is_valid())

    def test_each_form_of_a_formset_gets_the_argument(self):
        # Formsets call self.form(...). From Python 3.14 a functools.partial stored like this
        # binds like a method, and the formset arrived as the form's event.
        formset_class = forms.formset_factory(EventForm, extra=2)
        formset_class.form = curry_class(EventForm, event='spring show')
        formset = formset_class()
        self.assertEqual([f.event for f in formset.forms], ['spring show', 'spring show'])
        self.assertEqual(formset.empty_form.event, 'spring show')

    def test_it_is_still_the_same_kind_of_form(self):
        curried = curry_class(EventForm, event='spring show')
        self.assertTrue(issubclass(curried, EventForm))
        self.assertEqual(curried.__name__, 'EventForm')
        self.assertIn('name', curried.base_fields)

    def test_arguments_given_later_win(self):
        form = curry_class(EventForm, event='spring show')(event='fall show')
        self.assertEqual(form.event, 'fall show')
