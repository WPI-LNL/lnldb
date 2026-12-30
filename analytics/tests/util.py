"""What the tests of analytics share: a few invented shows, what a page asks for, and a page's own setup."""
import itertools
from unittest import mock

from django.contrib.auth.models import Permission

from analytics import explore, overview
from analytics.charts import Ask
from events import terms
from events.models import EventKind
from events.tests.generators import OrgFactory
from finance.tests.test_activity import TODAY, Catalog, show, type_in_terms, when

YEARS = (2025, 2026, 2027)
#: Counts clients made by ``new_client``, whose names have to differ.
NUMBER = itertools.count(1)


def new_client(**fields):
    """A client with a name no other has. The factory's own names are random, and two can be the same."""
    return OrgFactory.create(name='Example Client %d' % next(NUMBER), **fields)


class Shows(Catalog):
    """
    A25 (Sep 10, 2025): Masque with L2 and S2.
    C26 (Feb 10, 2026): the Music Department with S2.
    A26, which is on (today is Oct 2, 2026): Masque with L2 on Sep 10; a film on Sep 12; the Music Department with S2
    on Sep 15, hidden by an officer; and one of LNL's own events on Sep 20.
    """
    #: The tab whose charts ``answer`` asks.
    tab = overview

    def setUp(self):
        super().setUp()
        type_in_terms()
        self.addCleanup(terms.forget)
        self.build_catalog()
        self.book(show('Fall Show', when(2025, 9, 10), self.student), self.l2, self.s2)
        self.book(show('Concert', when(2026, 2, 10), self.department), self.s2)
        self.book(show('Fall Show 2', when(2026, 9, 10), self.student), self.l2)
        self.film = self.book(show('A Film', when(2026, 9, 12), self.student,
                                   kind=EventKind.for_purpose(EventKind.Purpose.FILM)), self.dp)
        # An officer hid this one by hand. Without that, approving an event shows it to whoever its kind says.
        self.hidden = self.book(show('Quiet Dinner', when(2026, 9, 15), self.department, sensitive=True), self.s2)
        self.own = show('Club Picnic', when(2026, 9, 20), self.student, lnl_own=True)

    def ask(self, years=YEARS, picks=None, **choices):
        """An ``Ask`` of three years. ``choices`` are its fields or what a menu picked, by its name in the address. Only
        ``coming`` is the name of both, so what that menu picked goes in ``picks``."""
        fields = {name: choices.pop(name) for name in list(choices) if name in Ask.__dataclass_fields__}
        return Ask(TODAY, years, picks={**(picks or {}), **choices}, **fields)

    def loaded(self, **choices):
        """What the tab loaded, and the ``Ask`` it was for."""
        ask = self.ask(**choices)
        return self.tab.load(ask), ask

    def answer(self, key, **choices):
        """What one of the tab's charts answers."""
        return {chart.key: chart for chart in self.tab.CHARTS}[key].answer(*self.loaded(**choices))

    def explored(self, **choices):
        """What Explore's first chart answers: any count, split any way. Overview's first chart is one of them."""
        ask = self.ask(**choices)
        return explore.over_time(explore.load(ask), ask)

    def figures(self, answer):
        return {series.label: series.data for series in answer.series}


class PageShows(Shows):
    """The same shows for the tests of a page (``ViewTestCase``), where today is held at October 2, 2026."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch('django.utils.timezone.localdate', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def allow(self, *names):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=names))
