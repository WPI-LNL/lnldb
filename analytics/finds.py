"""Ways to a chart for somebody who doesn't know which tab has it: every chart and report by its name in the site's
search, the questions on Overview that lead to the chart answering each, and the ready-made questions on Explore.

A question names a chart by its tab and key, and a ready-made question names Explore's choices by their words in the
address. ``analytics/tests/test_finds.py`` fails when one names something that is gone.
"""
from django.urls import reverse

#: Overview's *Where to find*: a question, and the tab and chart that answer it.
GUIDE = (
    ('When are we busiest?', 'timing', 'weeks'),
    ('How far ahead do people ask?', 'timing', 'notice'),
    ('Who are our biggest clients?', 'clients', 'regulars'),
    ('Who is new this year?', 'clients', 'new'),
    ('Which buildings do we work in?', 'clients', 'buildings'),
    ('What do people book?', 'services', 'booked'),
    ('What was the work worth?', 'money', 'worth'),
    ('What does a typical event look like?', 'money', 'typical'),
    ('What do we hire in?', 'money', 'charges'),
    ('How many crew-hours go in?', 'crew', 'crew-hours'),
    ('Are people staying?', 'crew', 'staying'),
    ('How many members are there?', 'crew', 'members'),
)

#: Explore's ready-made questions: what the link says, and the choices it makes.
PRESETS = (
    ('Crew-hours by building', {'count': 'hours', 'split': 'building'}),
    ('Service value by client type', {'count': 'value', 'split': 'client'}),
    ('Events by service and building', {'count': 'events', 'split': 'service', 'and': 'building'}),
    ('Not charged, by funding', {'count': 'uncharged', 'split': 'funding'}),
)


def tab_address(key):
    """A tab's address, by its key in ``views.TABS``."""
    return reverse('analytics:' + ('charts' if key == 'overview' else key))


def chart_address(tab, chart):
    """Where a chart is: its tab, scrolled to its card."""
    return '%s#chart-%s' % (tab_address(tab), chart)


def destinations(user):
    """Every chart and report this person may open, as ``(label, address, where)`` for the site's search
    (``data.navigation.MORE_DESTINATIONS``). Explore's two charts are named by what was picked, so they are left to the
    tab's own name."""
    from . import report_views, reports, views
    found = []
    if user.has_perm('analytics.view_analytics'):
        for key, tab in views.TABS.items():
            if key != 'explore':
                found += [(chart.title, chart_address(key, chart.key), 'Analytics › %s' % tab.TITLE)
                          for chart in views._offered(tab, user)]
    found += [(listed.title, reverse('analytics:report', args=[slug]), 'Analytics › Reports')
              for slug, listed in reports.REPORTS.items() if report_views._may_open(user, listed)]
    return found
