"""
Rules of the finance pages' look that a new template could break without any
page failing, checked against the templates themselves. See Page layout in
docs/reference/finance.rst.
"""
import functools
import io
import os
import re

from django.conf import settings
from django.test import SimpleTestCase

TEMPLATES = os.path.join(str(settings.TEMPLATES[0]['DIRS'][0]), 'finance')

#: A tag coloured as Projection, whatever else is in its class, and its words.
A_PROJECTION_TAG = re.compile(
    r'class="[^"]*\blnl-tag-projection\b[^"]*"[^>]*>([^<]*)<')


@functools.lru_cache(maxsize=None)
def templates():
    """
    ``(path relative to finance/, its text)`` for every finance page, read once
    for the whole module.
    """
    found = []
    for folder, _, names in os.walk(TEMPLATES):
        for name in names:
            if name.endswith('.html'):
                path = os.path.join(folder, name)
                with io.open(path, encoding='utf-8') as source:
                    found.append((os.path.relpath(path, TEMPLATES).replace(os.sep, '/'),
                                  source.read()))
    return tuple(found)


class HeaderTests(SimpleTestCase):
    """ The line under a title is for facts, not for saying what the page is. """

    TABS = ('dashboard', 'ledger', 'queue', 'event_pnl', 'billing', 'projects', 'funding_list',
            'multibillings')

    def test_a_tab_does_not_describe_itself(self):
        pages = dict(templates())
        for tab in self.TABS:
            self.assertNotIn('block page_sub', pages['%s.html' % tab], tab)


class SharedPiecesTests(SimpleTestCase):
    """ Finance uses the site's panel, tile, table, tag and utilities. Its own copies drifted, so they were removed. """

    REMOVED = re.compile(r'(?<![\w-])fin-(?:panel(?:-head|-body|-note)?|stats?|stat-(?:label|value|sub)|tag|table(?:-wrap)?|'
                         r'num|na|empty|muted|small|nowrap|inline|regular|push|page|m[tblrxy]?-\d+|p[tblrxy]?-\d+)(?![\w-])')

    def test_the_copies_stay_gone(self):
        for path, text in templates():
            self.assertEqual(self.REMOVED.findall(text), [], path)
        stylesheet = os.path.join(TEMPLATES, '..', '..', 'static', 'css', 'finance.css')
        with io.open(stylesheet, encoding='utf-8') as source:
            self.assertEqual(self.REMOVED.findall(source.read()), [],
                             'use card, lnl-stat, lnl-table, lnl-tag and Bootstrap\'s utilities')


class ColourTests(SimpleTestCase):
    """ A burndown takes the charts' colours from finance.css, not Bootstrap's. """

    #: The queue's tag names the account a line was paid from, 226-AG or
    #: 315-AG, and is coloured for the side that account starts it on.
    ACCOUNT_TAGS = {('queue.html', '{{ row.txn.partition_code_label }}')}

    def test_no_page_asks_for_bootstraps_bar_colours(self):
        for path, text in templates():
            self.assertNotIn('progress-bar-danger', text, path)
            self.assertNotIn('progress-bar-success', text, path)

    def test_a_projection_tag_says_projection(self):
        for path, text in templates():
            for words in A_PROJECTION_TAG.findall(text):
                if (path, words.strip()) not in self.ACCOUNT_TAGS:
                    self.assertEqual(words.strip(), 'Projection', path)

    def test_the_projection_rule_sees_a_tag_with_more_classes(self):
        self.assertEqual(
            A_PROJECTION_TAG.findall('<span class="lnl-tag lnl-tag-projection ms-1">PROJ</span>'),
            ['PROJ'])
