"""Factories and helpers the tests of every app use to make events and what hangs off them: users, places, categories and
services, 2012 and 2019 events (``mark`` and ``MarkedFactory`` take the old true-or-false flags and set the state they
stood for), booked services, crew chiefs and crew rows, crew chief reports, clients, and WPI terms."""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from factory import Faker, LazyAttribute, LazyAttributeSequence, Sequence, SubFactory
from factory.django import DjangoModelFactory

from events.models import (Building, CCReport, Event, Event2019, Location, Category, Organization,
                           EventKind, Position, Service, ServiceInstance)

from events.states import AGREED, State
from events.visibility import Visibility

__author__ = 'jmerdich'


def visibility_for_tests(event):
    """An event made for a test can be seen by anyone, so a test only says who can see it when that is its subject."""
    return Visibility.PUBLIC


FLAGS = ('approved', 'reviewed', 'closed', 'cancelled')


def mark(event, **flags):
    """Give an event the status that some plain words come to: ``mark(event, approved=True, closed=True)``. Remembers the
    words already given, so ``closed=False`` goes back to what it was. Doesn't save, and skips the checks and the log that
    ``events.workflow.move`` would do. The factories take the same words."""
    said = event.__dict__.setdefault('_marked', {name: getattr(event, name) for name in FLAGS})
    said.update(flags)
    if said['cancelled']:
        state = State.DECLINED if said['closed'] and not said['approved'] else State.CANCELLED
    elif said['closed']:
        state = State.CLOSED
    elif said['reviewed']:
        state = State.REVIEWED
    elif said['approved']:
        state = State.HAPPENED if event.datetime_end < timezone.now() else State.CONFIRMED
    else:
        state = State.REQUESTED
    event.state = state
    if state in AGREED:
        event.publish()


class MarkedFactory(DjangoModelFactory):
    """An event factory that takes the words ``mark`` does, and ``sensitive`` and ``test_event`` for a hidden event and a
    test."""
    class Meta:
        abstract = True

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        flags = {name: kwargs.pop(name) for name in FLAGS if name in kwargs}
        if kwargs.pop('test_event', False):
            kwargs.update(kind=EventKind.for_purpose(EventKind.Purpose.TEST), visibility='officers',
                          visibility_by_hand=True)
        if kwargs.pop('sensitive', False):
            kwargs.update(visibility='involved', visibility_by_hand=True)
        event = model_class(*args, **kwargs)
        if flags:
            if event.kind_id is None:
                event.kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
            mark(event, **flags)
        event.save()
        return event


class UserFactory(DjangoModelFactory):
    class Meta:
        model = settings.AUTH_USER_MODEL
        django_get_or_create = ('username',)
    username = Sequence(lambda n: 'testuser%d' % n)
    email = Faker('email')
    is_superuser = True
    password = '12345'

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Store the password hashed, as a real account's is, so a test can sign in with it."""
        manager = cls._get_manager(model_class)
        kwargs['password'] = make_password(kwargs['password'])
        return manager.create(*args, **kwargs)


class BuildingFactory(DjangoModelFactory):
    class Meta:
        model = Building


class LocationFactory(DjangoModelFactory):
    class Meta:
        model = Location
    building = SubFactory(BuildingFactory)


class CategoryFactory(DjangoModelFactory):
    """A category called what a new install calls one of its own (Lighting, Sound) is that one to old events."""
    class Meta:
        model = Category

    purpose = LazyAttribute(lambda category: category.name.lower() if getattr(category, 'name', '') in
                            Category.Purpose.labels else '')


class ServiceFactory(DjangoModelFactory):
    class Meta:
        model = Service
    longname = Faker('company')
    base_cost = 100000.00
    addtl_cost = 1.00
    category = SubFactory(CategoryFactory)


class EventFactory(MarkedFactory):
    class Meta:
        model = Event
    submitted_ip = '127.0.0.1'
    datetime_setup_complete = timezone.now()
    datetime_start = timezone.now() + timedelta(hours=1)
    datetime_end = timezone.now() + timedelta(hours=3)
    event_name = Faker('company')
    location = SubFactory(LocationFactory)
    submitted_by = SubFactory(UserFactory)
    visibility = LazyAttribute(visibility_for_tests)


class Event2019Factory(MarkedFactory):
    class Meta:
        model = Event2019
    datetime_setup_complete = timezone.now()
    datetime_start = timezone.now() + timedelta(hours=1)
    datetime_end = timezone.now() + timedelta(hours=3)
    event_name = Faker('company')
    location = SubFactory(LocationFactory)
    submitted_by = SubFactory(UserFactory)
    visibility = LazyAttribute(visibility_for_tests)
    submitted_ip = '127.0.0.1'


class ServiceInstanceFactory(DjangoModelFactory):
    class Meta:
        model = ServiceInstance
    service = SubFactory(ServiceFactory)
    event = SubFactory(Event2019Factory)


class LeadFactory(DjangoModelFactory):
    """A crew chief on an event: a chief crew row. ``crew_chief`` is who, and the first of ``departments``, if any, the
    category they cover: a row has one department."""
    class Meta:
        model = Position

    event = SubFactory(Event2019Factory)

    @classmethod
    def _create(cls, model_class, *args, crew_chief=None, departments=(), **kwargs):
        position = super()._create(model_class, *args, person=crew_chief, tier=Position.CHIEF, **kwargs)
        for category in departments[:1]:  # one department per crew row
            position.areas.create(category=category)
        return position


#: The department a test's role is in, when the test doesn't say. Looked up by name, so only once the test has made it.
ROLE_DEPARTMENTS = {'LD': 'Lighting', 'A1': 'Sound', 'A2': 'Sound'}


def crew_row(tier=Position.ASSIGNED, roles=(), departments=(), leads=(), **values):
    """A crew row with its role and its one department. ``roles`` are joined into the free-text role; the department is
    the first of ``departments``, else the first role's in ``ROLE_DEPARTMENTS`` that the test has made, else the first
    of ``leads``. It is the lead when it is in ``leads``."""
    position = Position.objects.create(tier=tier, role=', '.join(roles), **values)
    leads = list(leads)
    found = [Category.objects.filter(name=ROLE_DEPARTMENTS[role]).first() for role in roles if role in ROLE_DEPARTMENTS]
    candidates = [*departments, *(category for category in found if category is not None), *leads]
    if candidates:
        position.areas.create(category=candidates[0], is_lead=candidates[0] in leads)
    return position


class CCReportFactory(DjangoModelFactory):
    class Meta:
        model = CCReport

    event = SubFactory(Event2019Factory)
    crew_chief = SubFactory(UserFactory)


class OrgFactory(DjangoModelFactory):
    class Meta:
        model = Organization
    user_in_charge = SubFactory(UserFactory)
    # A client's name is unique and a made-up company name can come up twice, so each also carries a number
    name = LazyAttributeSequence(lambda org, n: '%s %d' % (org.company, n))

    class Params:
        company = Faker('company')


def clear_academic_calendar(test=None):
    """Take away the WPI terms and calendar notes migration 0079 seeds, for a test that counts what is on a calendar.
    Pass the test, so the cached terms are forgotten again when it ends: rolling its rows back sends no signal, and
    the next test in the same process would otherwise see this one's terms."""
    from events import terms
    from events.models import CalendarNote, Term
    CalendarNote.objects.all().delete()
    Term.objects.all().delete()
    terms.forget()
    if test is not None:
        test.addCleanup(terms.forget)


def term_around(day, letter='A', before=10, after=30, test=None):
    """Take away the seeded terms and make one whose classes run from ``before`` days before ``day`` to ``after`` days
    after it, so a test doesn't depend on today's date. Pass the test, as for ``clear_academic_calendar``."""
    from events.models import Term
    clear_academic_calendar(test)
    start = day - timedelta(days=before)
    return Term.objects.create(term=letter, year=start.year, classes_start=start, classes_end=day + timedelta(days=after))
