"""The admin as a whole: every page of every list opens for whoever may see it, every list has a section and asks the
database no more as it grows, and the shared pieces in ``helpers/admin.py`` do what they say."""
import datetime
import uuid
from itertools import count
from unittest import mock

from django.contrib import admin
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.admin.templatetags.admin_urls import admin_urlname
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.contrib.sites.models import Site
from django.core import management
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone
from reversion import create_revision
from reversion.models import Version

from access.models import Access, AccessReason, AccessRequest, TempCard, TempCardLog
from accounts.acting import BEGAN
from accounts.models import MembershipSettings, User
from data.models import HomeSection, QuickLink
from data.tests.test_fixtures import avp_permissions
from data.tests.util import ViewTestCase
from events.admin import SeesAllOfAnEvent
from events.models import BaseEvent, CallQuestion, EventKind, Location, LocationRole, Organization, Quote
from events.tests.generators import Event2019Factory, LocationFactory, OrgFactory, UserFactory
from finance.models import FinanceSettings, ParsedTransaction, ProjectTag
from helpers.admin import OneRowMixin, ReadOnlyAdmin
from lnldb.admin_site import LOGS, OFTEN, SECTIONS
from meetings.models import Meeting, MeetingType, MtgAttachment, TargetEmailList
from projection.models import PITLevel

number = count(1)
#: What only a superuser edits, since a change there could break the site, let people in or spoil the books. Officers
#: edit every other list, and the AVP every one about events (``docs/plans/admin.md``, A7).
SUPERUSERS = {
    'auth.Group', 'accounts.GroupRole', 'accounts.Superuser', 'accounts.Officer', 'sites.Site',
    'access.AccessRequest', 'access.TempIDRequest',
    'finance.BooksTransfer', 'finance.FundingRequest', 'finance.ParsedTransaction', 'finance.Billing',
    'finance.MultiBilling', 'finance.BalanceCheckpoint', 'finance.FundTransfer', 'finance.FiscalYearClose',
}
#: Changed on a page of its own on the site, which the admin leads to.
ELSEWHERE = {'emails.Letter'}
ABOUT_EVENTS = ('Events', 'Prices and services', 'Clients')
#: The database refuses an entry that is spending and income at once, so a row of one is spending.
SPENDING = {'amount': -1, 'non_event_revenue_type': None, 'linked_multibill': None, 'refund_of': None,
            'funding_request': None}
#: The admin lists only the standard call questions, in no call and on no card.
STANDARD_QUESTION = {'call': None, 'option': None}


def a_row(model, depth=0):
    """A row of any model, with the rows it points at, so a list that looks each of those up is caught."""
    if model is BaseEvent:
        return Event2019Factory.create()
    if model is User:
        return UserFactory.create()
    n, values = next(number), dict({ParsedTransaction: SPENDING, CallQuestion: STANDARD_QUESTION}.get(model, {}))
    for field in model._meta.concrete_fields:
        if field.name in values or (field.primary_key and not field.is_relation):
            continue
        if field.is_relation:
            if not field.null or (depth < 2 and field.related_model is not model):
                parent = field.related_model
                values[field.name] = (ContentType.objects.get_for_model(Location) if parent is ContentType
                                      else a_row(parent, depth + 1))
        elif field.has_default() or field.null or getattr(field, 'auto_now', False) or getattr(field, 'auto_now_add', False):
            continue
        elif isinstance(field, models.UUIDField):
            values[field.name] = uuid.uuid4()
        elif field.choices and not field.unique:
            choices = [value for value, label in field.flatchoices if value is not None]
            values[field.name] = choices[n % len(choices)]
        elif isinstance(field, models.BooleanField):
            values[field.name] = False
        elif isinstance(field, models.DateTimeField):
            values[field.name] = timezone.now()
        elif isinstance(field, models.DateField):
            values[field.name] = datetime.date(2030, 1, 1) + datetime.timedelta(days=n)
        elif isinstance(field, models.TimeField):
            values[field.name] = datetime.time(12)
        elif isinstance(field, (models.IntegerField, models.DecimalField)):
            values[field.name] = n
        elif isinstance(field, models.CharField):
            values[field.name] = ('Row %d' % n)[-(field.max_length or 99):]
        elif isinstance(field, (models.TextField, models.FileField)):
            values[field.name] = 'Row %d' % n
    return model.objects.create(**values)


class EveryPageTests(ViewTestCase):
    @classmethod
    def setUpTestData(cls):
        management.call_command('loaddata', 'fixtures/groups.json', verbosity=0)
        Group.objects.create(name='AVP').permissions.set([*avp_permissions(), *Permission.objects.filter(
            codename__in=[name.split('.')[1] for name in SeesAllOfAnEvent.SEES_ALL])])

    def setUp(self):
        super().setUp()
        #: Event and Event2019 rows are changed under Events, which knows both.
        self.lists = [(model, page) for model, page in admin.site._registry.items()
                     if model._meta.label not in ('events.Event', 'events.Event2019')]

    def sign_in(self, who):
        self.user.is_superuser = who == 'superuser'
        self.user.save()
        self.user.groups.set(Group.objects.filter(name=who))
        self.user = User.objects.get(pk=self.user.pk)
        self.client.force_login(self.user)

    def test_every_list_has_a_section(self):
        placed = [label for name, labels in (*SECTIONS, LOGS) for label in labels]
        self.assertEqual(sorted(placed), sorted(model._meta.label for model, page in self.lists),
                         "Place a new list in SECTIONS, in lnldb/admin_site.py")
        self.assertLessEqual(set(OFTEN), set(placed))

    def test_officers_edit_all_but_what_could_break_the_site_and_the_avp_all_about_events(self):
        for who in ('Officer', 'AVP'):
            self.sign_in(who)
            request = self.client.get(reverse('admin:index')).wsgi_request
            may = {model._meta.label for model, page in self.lists if page.has_change_permission(request)}
            for name, labels in SECTIONS:
                if who == 'Officer' or name in ABOUT_EVENTS:
                    with self.subTest(who=who, section=name):
                        self.assertEqual(set(labels) - may, set(labels) & (SUPERUSERS | ELSEWHERE))
            self.assertFalse(may & SUPERUSERS)
            for name in ('events.EventFee', 'events.ServicePrompt', 'events.EventSubtype'):
                app, model = name.lower().split('.')
                self.assertTrue(self.user.has_perm('%s.change_%s' % (app, model)), (who, name))

    def test_every_page_opens_for_whoever_may_see_it(self):
        rows = {model: page.the_row() if isinstance(page, OneRowMixin) else a_row(model) for model, page in self.lists}
        for who in ('superuser', 'Officer', 'AVP'):
            self.sign_in(who)
            front = self.client.get(reverse('admin:index'))
            self.assertOk(front)
            request = front.wsgi_request
            for model, page in self.lists:
                base = 'admin:%s_%s_' % (model._meta.app_label, model._meta.model_name)
                seen = page.has_view_or_change_permission(request)
                pages = ((reverse(base + 'changelist'), seen, 302 if isinstance(page, OneRowMixin) else 200),
                         (reverse(base + 'change', args=[rows[model].pk]), seen, 200),
                         (reverse(base + 'add'), page.has_add_permission(request), 200))
                for url, allowed, status in pages:
                    with self.subTest(who=who, url=url):
                        # The one-row pages lead on without asking, and the form they lead to asks.
                        if not allowed and status == 302:
                            continue
                        # Adding an event leads on to the one kind of event that is added.
                        self.assertEqual(self.client.get(url, follow=status == 200).status_code, status if allowed else 403)

    def test_no_list_asks_more_as_it_grows(self):
        self.sign_in('superuser')
        for model, page in self.lists:
            if not isinstance(page, OneRowMixin):
                with self.subTest(model=model._meta.label), transaction.atomic():
                    self.assertQueriesHold(
                        reverse('admin:%s_%s_changelist' % (model._meta.app_label, model._meta.model_name)),
                        lambda rows: [a_row(model) for _ in range(rows)])

    def test_logs_and_old_records_are_only_read(self):
        self.sign_in('superuser')
        request = self.client.get(reverse('admin:index')).wsgi_request
        by_label = {model._meta.label: page for model, page in self.lists}
        for label in LOGS[1]:
            with self.subTest(label=label):
                self.assertIsInstance(by_label[label], ReadOnlyAdmin)
                self.assertFalse(by_label[label].has_change_permission(request))


class FrontPageTests(ViewTestCase):
    def sections(self):
        return {section['name']: [row['name'] for row in section['models']]
                for section in self.client.get(reverse('admin:index')).context['app_list']}

    def test_a_superusers_starts_with_what_is_changed_most_and_ends_with_the_logs(self):
        User.objects.update(is_superuser=True)
        names = list(self.sections())
        self.assertEqual((names[0], names[1], names[-1]), ('Shortcuts', 'Changed on the site', LOGS[0]))
        self.assertNotIn('Everything else', names)

    def test_a_list_nobody_placed_still_shows(self):
        User.objects.update(is_superuser=True)
        with mock.patch('lnldb.admin_site.SECTIONS', SECTIONS[1:]):
            self.assertIn('Terms', self.sections()['Everything else'])

    def test_someone_with_one_list_sees_that_one(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_term'))
        self.assertEqual(self.sections(), {'Events': ['Terms']})

    def test_every_page_says_it_is_the_admin(self):
        User.objects.update(is_superuser=True)
        for name in ('index', 'accounts_user_changelist', 'accounts_user_add', 'events_term_import'):
            with self.subTest(page=name):
                self.assertContains(self.client.get(reverse('admin:' + name)), 'id="admin-strip"', count=1)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse('admin:login')), 'id="admin-strip"')

    def test_a_long_list_has_the_sites_pager(self):
        """It keeps the search and the filters, and its box sends a form of its own: the list is inside another. """
        User.objects.update(is_superuser=True)
        for _ in range(5):
            UserFactory.create(first_name='Example', is_active=True)
        address = reverse('admin:accounts_user_changelist')
        with mock.patch.object(admin.site._registry[User], 'list_per_page', 2), \
                mock.patch.object(admin.site._registry[User], 'list_max_show_all', 2):
            page = self.client.get(address, {'q': 'Example', 'is_active__exact': 1, 'p': 2}).content.decode()
            pager = '<nav' + page.split('class="admin-pager"')[1].split('<nav')[1].split('</nav>')[0] + '</nav>'
            self.assertInHTML('<a class="page-link" href="?p=3&amp;is_active__exact=1&amp;q=Example">3</a>', pager)
            self.assertIn('of 3 &middot; 5 in all', pager)
            self.assertInHTML('<input type="hidden" name="q" value="Example" form="admin-pager-jump">', pager)
            self.assertNotIn('<form', pager)
            self.assertEqual(page.count('<form id="admin-pager-jump" method="get">'), 1)
        self.assertContains(self.client.get(address, {'q': 'Example'}), '<span>5 users</span>')

    def test_a_list_edited_in_place_keeps_its_save_button(self):
        User.objects.update(is_superuser=True)
        self.assertContains(self.client.get(reverse('admin:data_homesection_changelist')), 'name="_save"')

    def test_view_on_site_stays_on_this_site(self):
        Site.objects.update(domain='elsewhere.example.com')
        event = Event2019Factory.create()
        response = self.client.get(reverse('admin:view_on_site', args=[
            ContentType.objects.get_for_model(event).pk, event.pk]))
        self.assertRedirects(response, event.get_absolute_url(), fetch_redirect_response=False)


class SharedPieceTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def refuses(self, row, why):
        """Deleting it is refused on its own page and from the list, with the reason."""
        base = 'admin:%s_%s_' % (row._meta.app_label, row._meta.model_name)
        for url, data in ((reverse(base + 'delete', args=[row.pk]), {'post': 'yes'}),
                          (reverse(base + 'changelist'),
                           {'action': 'delete_selected', '_selected_action': [row.pk], 'post': 'yes'})):
            with self.subTest(url=url):
                response = self.client.post(url, data)
                self.assertTrue(type(row)._base_manager.filter(pk=row.pk).exists())
                self.assertContains(response, why)

    def test_what_the_site_needs_is_kept(self):
        settings = MembershipSettings.load()
        settings.activation_level = PITLevel.objects.create(name_short='PX', name_long='Example', ordering=99)
        settings.meeting_type = MeetingType.objects.create(name='Example')
        settings.save()
        used = ProjectTag.objects.create(name='Example')
        ParsedTransaction.objects.filter(pk=a_row(ParsedTransaction).pk).update(project_tag=used)
        self.refuses(settings.activation_level, 'choose another there first')
        self.refuses(settings.meeting_type, 'Tick Archived instead')
        self.refuses(used, 'Tick Archived instead')
        self.refuses(EventKind.objects.exclude(purpose='').exclude(purpose=None).first(), 'Give its purpose')
        self.refuses(LocationRole.objects.get(purpose=LocationRole.Purpose.RAIN), 'Give its purpose')

    def test_what_to_do_instead_is_above_the_reasons_not_one_of_them(self):
        role = LocationRole.objects.get(purpose=LocationRole.Purpose.RAIN)
        event, plain = Event2019Factory.create(), a_row(TempCardLog).card
        Quote.objects.create(event=event, html='<p>Example</p>')
        for row, advice in ((role, "Give its purpose to another role first."),
                            (event, "Cancel it on its own page instead."),
                            (plain, "Mark it lost on the Physical temp IDs page instead, and its log stays.")):
            with self.subTest(row=row):
                page = self.client.get(reverse(admin_urlname(row._meta, 'delete'), args=[row.pk]))
                self.assertContains(page, '<p>%s</p>' % advice, html=True)
                self.assertNotContains(page, '<li>%s</li>' % advice, html=True)
                self.assertTrue(page.context['reasons'])

    def test_a_file_has_the_name_people_know(self):
        request = AccessRequest.objects.create(made_by=self.user, file='access-requests/example')
        file = MtgAttachment.objects.create(name='Example', author=self.user, meeting=a_row(Meeting),
                                            file='meeting_uploads/1/example', original_name='Budget slides.pdf')
        for row, name in ((request, request.download_name), (file, 'Budget slides.pdf')):
            page = self.client.get(reverse(admin_urlname(row._meta, 'change'), args=[row.pk]))
            self.assertContains(page, '<a href="%s">%s</a>' % (row.file.url, name), html=True)
            self.assertNotContains(page, '>%s<' % row.file.name)
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.add(Permission.objects.get(codename='view_accessrequest'))
        page = self.client.get(reverse('admin:access_accessrequest_change', args=[request.pk]))
        self.assertContains(page, request.download_name)
        self.assertNotContains(page, request.file.name)
        with create_revision():
            request.save()
        version = Version.objects.get_for_object(request).get()
        self.assertOk(self.client.get(reverse('admin:access_accessrequest_revision', args=[request.pk, version.pk])))
        self.user.user_permissions.set(Permission.objects.filter(codename='add_accessrequest'))
        self.assertOk(self.client.get(reverse('admin:access_accessrequest_add')))

    def test_the_log_says_what_was_changed_in_words(self):
        entry = LogEntry.objects.create(
            user=self.user, object_repr='Example', action_flag=CHANGE, content_type=ContentType.objects.get_for_model(Location),
            change_message='[{"changed": {"fields": ["Name"]}}]')
        for url in (reverse('admin:admin_logentry_changelist'), reverse('admin:admin_logentry_change', args=[entry.pk])):
            page = self.client.get(url)
            self.assertContains(page, 'Changed Name.')
            self.assertNotContains(page, '&quot;changed&quot;')

    def test_what_would_go_without_a_word_is_kept(self):
        access, reason, few = a_row(Access), a_row(AccessReason), Group.objects.create(name='Example')
        access.reasons.add(reason)
        self.refuses(reason, 'access is held for it')
        self.refuses(a_row(TempCardLog).card, 'Mark it lost on the Physical temp IDs page')
        link = QuickLink.objects.create(name='Example link', url='/db/')
        link.groups.add(few)
        self.refuses(few, 'Example link')
        link.groups.clear()
        section = HomeSection.objects.first()
        section.groups.add(few)
        self.refuses(few, 'is shown to it')
        for row in (a_row(AccessReason), a_row(TempCard), Group.objects.create(name='Spare')):
            with self.subTest(row=row):
                self.client.post(reverse('admin:%s_%s_delete' % (row._meta.app_label, row._meta.model_name), args=[row.pk]),
                                 {'post': 'yes'})
                self.assertFalse(type(row).objects.filter(pk=row.pk).exists())

    def test_groups_can_be_picked_by_whoever_changes_them(self):
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.set(Permission.objects.filter(codename__in=('change_user', 'view_user', 'change_membership')))
        person, group = UserFactory.create(is_superuser=False), Group.objects.create(name='Example')
        page = reverse('admin:accounts_user_change', args=[person.pk])
        self.assertContains(self.client.get(page), '<option value="%d">Example</option>' % group.pk, html=True)
        self.user.user_permissions.add(Permission.objects.get(codename='change_group', content_type__app_label='auth'))
        self.assertNotContains(self.client.get(page), '<option value="%d">Example</option>' % group.pk, html=True)

    def test_someone_who_acted_as_another_is_kept_with_the_log_of_it(self):
        acted, other = UserFactory.create(), UserFactory.create()
        for person, message in ((acted, BEGAN), (other, 'Changed name.')):
            LogEntry.objects.create(user=person, action_flag=2, object_id=self.user.pk, change_message=message,
                                    content_type=ContentType.objects.get_for_model(User), object_repr='Example')
        self.refuses(acted, 'Untick Active')
        self.client.post(reverse('admin:accounts_user_delete', args=[other.pk]), {'post': 'yes'})
        self.assertFalse(User.objects.filter(pk=other.pk).exists())

    def test_settings_open_their_form_and_stay_one_row(self):
        for row in (FinanceSettings.load(), MembershipSettings.load(), Site.objects.get_current()):
            base = 'admin:%s_%s_' % (row._meta.app_label, row._meta.model_name)
            with self.subTest(base=base):
                form = reverse(base + 'change', args=[row.pk])
                self.assertRedirects(self.client.get(reverse(base + 'changelist')), form)
                self.assertEqual(self.client.get(reverse(base + 'add')).status_code, 403)
                self.assertEqual(self.client.post(reverse(base + 'delete', args=[row.pk]), {'post': 'yes'}).status_code, 403)

    def test_a_bulk_action_is_in_each_rows_history(self):
        changed, already = OrgFactory.create(name='Example'), OrgFactory.create(name='Other', archived=True)
        Version.objects.all().delete()
        self.client.post(reverse('admin:events_organization_changelist'),
                         {'action': 'client_archive', '_selected_action': [changed.pk, already.pk]})
        self.assertTrue(Organization.objects.get(pk=changed.pk).archived)
        self.assertEqual(Version.objects.get_for_object(changed).count(), 1)
        self.assertEqual(list(LogEntry.objects.values_list('object_id', flat=True)), [str(changed.pk)])
        place = LocationFactory.create(name='Example', setup_only=False)
        self.client.post(reverse('admin:events_location_changelist'),
                         {'action': 'enable_setup_only', '_selected_action': [place.pk]})
        self.assertTrue(Location.objects.get(pk=place.pk).setup_only)

    def test_an_order_changed_in_the_list_is_in_the_history(self):
        link = QuickLink.objects.first() or QuickLink.objects.create(name='Example', url='/db/')
        rows = list(QuickLink.objects.all())
        data = {'form-TOTAL_FORMS': len(rows), 'form-INITIAL_FORMS': len(rows), '_save': 'Save'}
        for at, row in enumerate(self.client.get(reverse('admin:data_quicklink_changelist')).context['cl'].result_list):
            data.update({'form-%d-id' % at: row.pk, 'form-%d-order' % at: 77 if row == link else row.order,
                         'form-%d-active' % at: 'on' if row.active else ''})
        self.client.post(reverse('admin:data_quicklink_changelist'), data)
        self.assertEqual(QuickLink.objects.get(pk=link.pk).order, 77)
        self.assertEqual(Version.objects.get_for_object(link).count(), 1)

    def test_a_new_default_list_takes_the_tick_from_the_old(self):
        for name in ('First', 'Second'):
            TargetEmailList.objects.create(name=name, email='%s@example.com' % name.lower(), is_default=True)
        self.assertEqual(TargetEmailList.objects.get(is_default=True).name, 'Second')
