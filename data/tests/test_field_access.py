"""What ``data.forms.FieldAccessForm`` lets each person do with each field: its rules, one by one."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from data.forms import FieldAccessForm, FieldAccessLevel
from data.models import QuickLink


def is_named(name):
    """A rule that passes for the person with this username."""
    return lambda user, instance: user.username == name


class LinkForm(FieldAccessForm):
    """A form with a rule for each kind of person the tests sign in as."""

    class Meta:
        model = QuickLink
        fields = ('name', 'url', 'icon', 'order', 'active')

    class FieldAccess:
        _note = 'a name that starts with an underscore is not a rule'
        writer = FieldAccessLevel(is_named('writer'), enable=('name', 'url'), exclude=('order',))
        sorter = FieldAccessLevel(is_named('writer'), enable=('icon',))
        hider = FieldAccessLevel(is_named('hider'), enable=('name', 'active'), exclude=('name',))
        looker = FieldAccessLevel(is_named('looker'))


class FieldAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.link = QuickLink.objects.create(name='Wiki', url='/db/', icon='book', order=3)

    def form(self, username, **kwargs):
        user = get_user_model()(username=username, **kwargs)
        return LinkForm(user, instance=self.link)

    def editable(self, form):
        return sorted(name for name, field in form.fields.items() if not field.disabled)

    def test_a_superuser_edits_every_field(self):
        form = self.form('admin', is_superuser=True)
        self.assertEqual(list(form.fields), ['name', 'url', 'icon', 'order', 'active'])
        self.assertEqual(self.editable(form), ['active', 'icon', 'name', 'order', 'url'])
        self.assertIs(form.user.is_superuser, True)

    def test_every_rule_that_passes_adds_its_fields(self):
        form = self.form('writer')
        self.assertEqual(list(form.fields), ['name', 'url', 'icon', 'active'])  # order is removed
        self.assertEqual(self.editable(form), ['icon', 'name', 'url'])

    def test_a_field_nobody_enabled_is_read_only_and_shows_what_is_saved(self):
        field = self.form('writer').fields['active']
        self.assertIs(field.disabled, True)
        self.assertIs(field.required, False)
        self.assertEqual(field.widget.attrs['readonly'], 'readonly')
        self.assertEqual(field.widget.attrs['disabled'], 'disabled')
        self.assertIs(field.value, True)
        enabled = self.form('writer').fields['name']
        self.assertNotIn('readonly', enabled.widget.attrs)
        self.assertIs(enabled.required, True)

    def test_a_field_both_enabled_and_excluded_is_removed(self):
        form = self.form('hider')
        self.assertNotIn('name', form.fields)
        self.assertEqual(self.editable(form), ['active'])

    def test_with_no_rule_passing_every_field_is_read_only(self):
        for username in ('nobody', 'looker'):  # looker's rule passes and names no field
            form = self.form(username)
            self.assertEqual(list(form.fields), ['name', 'url', 'icon', 'order', 'active'])
            self.assertEqual(self.editable(form), [])

    def test_the_models_own_rules_count_too(self):
        class OnTheModel:
            opener = FieldAccessLevel(is_named('nobody'), enable=['active'], exclude=['icon'])

        with mock.patch.object(QuickLink, 'FieldAccess', OnTheModel, create=True):
            form = self.form('nobody')
            both = self.form('writer')
        self.assertEqual(list(form.fields), ['name', 'url', 'order', 'active'])
        self.assertEqual(self.editable(form), ['active'])
        self.assertEqual(self.editable(both), ['icon', 'name', 'url'])  # the model's rule did not pass for this one

    def test_a_rule_is_asked_about_the_person_and_the_record(self):
        asked = []

        class Watching(LinkForm):
            class FieldAccess:
                watch = FieldAccessLevel(lambda user, instance: asked.append((user.username, instance)) or True)

        user = get_user_model()(username='someone')
        Watching(user, instance=self.link)
        Watching(user)
        self.assertEqual(asked, [('someone', self.link), ('someone', None)])

    def test_what_the_browser_sends_for_a_read_only_field_is_ignored(self):
        user = get_user_model()(username='writer')
        form = LinkForm(user, {'name': 'Docs', 'url': '/db/docs/', 'icon': 'book', 'order': '99', 'active': ''},
                        instance=self.link)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(sorted(form.cleaned_data), ['icon', 'name', 'url'])
        self.assertEqual(form.changed_data, ['name', 'url'])
        saved = form.save()
        self.assertEqual((saved.name, saved.order, saved.active), ('Docs', 3, True))

    def test_a_real_form_keeps_what_is_saved_in_a_locked_field(self):
        from accounts.forms import UserEditForm

        person = get_user_model().objects.create(username='pat', first_name='Pat', last_name='Doe',
                                                 email='pat@example.com')
        sent = {'username': 'someone-else', 'first_name': 'Patricia', 'last_name': 'Doe', 'email': 'pat@example.com'}
        form = UserEditForm(request_user=person, instance=person, data=sent)
        self.assertIs(form.fields['username'].disabled, True)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        person.refresh_from_db()
        self.assertEqual((person.username, person.first_name), ('pat', 'Patricia'))
