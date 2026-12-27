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

#: A tag colored as Projection, whatever else is in its class, and its words.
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
    """ A tab's page has no line of facts on screen. Paper says the days its year covers. """

    # Not projects: with one picked, its page is a record's and says which project it is in.
    TABS = ('dashboard', 'ledger', 'queue', 'event_pnl', 'billing', 'funding_list',
            'multibillings')

    def test_a_tab_does_not_describe_itself(self):
        pages = dict(templates())
        for tab in self.TABS:
            sub = re.search(r'{% block page_sub %}(.*?){% endblock %}', pages['%s.html' % tab])
            if sub:
                self.assertEqual(sub.group(1), '<span class="d-none d-print-inline">{% year_dates filter_state.fiscal_year %}</span>', tab)


class FormFootTests(SimpleTestCase):
    """ Every form ends the site's way: the main button first, at the left, then Cancel. """

    BLOCK = re.compile(r'<div class="lnl-form-actions[^"]*">(.*?)</div>', re.S)

    def test_cancel_comes_after_the_main_button(self):
        for path, text in templates():
            for foot in self.BLOCK.findall(text):
                main = re.search(r'btn-(?:primary|danger)\b', foot)
                self.assertIsNotNone(main, path)
                if 'Cancel</' in foot:
                    self.assertLess(main.start(), foot.index('Cancel</'), path)

    def test_a_cancel_is_always_in_a_form_foot(self):
        for path, text in templates():
            self.assertNotRegex(self.BLOCK.sub('', text), r'>Cancel</(?:a|button)>', path)

    def test_the_bills_own_forms_put_cancel_last_too(self):
        from finance import billing_forms
        with io.open(billing_forms.__file__, encoding='utf-8') as source:
            text = source.read()
        feet = re.findall(r'FormActions\((.*?)\n            \)', text, re.S)
        self.assertEqual(len(feet), 4)
        for foot in feet:
            self.assertRegex(foot, r"CANCEL,\s+css_class='lnl-form-actions',\s*$")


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


def stylesheet():
    """ The text of finance.css. """
    with io.open(os.path.join(TEMPLATES, '..', '..', 'static', 'css', 'finance.css'), encoding='utf-8') as source:
        return source.read()


class ReachTests(SimpleTestCase):
    """ What a finger, a keyboard and a screen reader need of a finance page. """

    #: A label holding only words, tied to no box.
    A_LABEL_OF_NOTHING = re.compile(r'<label(?![^>]*\bfor=)[^>]*>[^<{]*</label>')

    def test_a_label_names_a_box(self):
        for path, text in templates():
            self.assertEqual(self.A_LABEL_OF_NOTHING.findall(text), [], path)

    def test_the_word_over_a_tick_box_opens_its_help_on_a_tap(self):
        queue = dict(templates())['queue.html']
        words = re.findall(r'<span class="fin-field-label"[^>]*>', queue)
        self.assertEqual(len(words), 4)
        for word in words:
            self.assertIn('data-bs-toggle="tooltip"', word)
            self.assertIn('tabindex="0"', word)

    def test_the_ledgers_tick_boxes_have_a_label_to_press(self):
        ledger = dict(templates())['ledger.html']
        boxes = re.findall(r'(<label class="fin-row-select"[^>]*>\s*)?<input type="checkbox"', ledger)
        self.assertEqual(len(boxes), 2)
        self.assertTrue(all(boxes), 'each tick box sits in a fin-row-select label')

    def test_the_ledger_uses_the_sites_columns_menu(self):
        ledger = dict(templates())['ledger.html']
        self.assertIn('data-lnl-columns="#fin-ledger-table"', ledger)
        self.assertNotIn('fin-col-toggle', ledger)

    def test_the_billing_stages_never_wrap(self):
        # The site's scrolling tabs: one line at every width, and a finger's height on a touch screen. Finance's own
        # rule kept them on one line only below 768px, so a tablet got two rows of tabs.
        self.assertIn('<ul class="nav nav-tabs fin-subnav lnl-scroll-tabs d-print-none">', dict(templates())['billing.html'])

    def test_a_copy_button_always_goes_back_to_copy(self):
        # Putting back the words read off the button kept "Copied" for good after two quick presses.
        script = os.path.join(TEMPLATES, '..', '..', 'static', 'js', 'billing.js')
        with io.open(script, encoding='utf-8') as source:
            text = source.read()
        self.assertIn("button.textContent = 'Copy';", text)
        self.assertNotIn('= button.textContent', text)

    def test_the_tab_is_named_like_the_rest_of_the_site(self):
        base = dict(templates())['base_finance.html']
        self.assertIn('{% block title %}{{ h2|default:"Finance" }} | {{ title_of|default:"Finance" }} | Lens and Lights at WPI{% endblock %}', base)

    def test_the_blue_button_of_a_multi_bill_comes_first(self):
        page = dict(templates())['multibill_detail.html']
        actions = page[page.index('{% block page_actions %}'):]
        actions = actions[:actions.index('{% endblock %}')]
        first_link = re.search(r"<a href=\"\{% url '([\w:-]+)'", actions).group(1)
        self.assertEqual(first_link, 'finance:multibill-isd')
        self.assertLess(actions.rindex('btn-primary'), actions.index('finance:multibill-edit'))

    def test_a_multi_bill_offers_email_client_once(self):
        self.assertEqual(dict(templates())['multibill_detail.html'].count('finance:multibill-email'), 1)

    def test_edit_buttons_are_the_sites_soft_blue(self):
        for path, page in templates():
            for style in re.findall(r'class="btn ([^"]*)"><span class="bi bi-pencil"></span> Edit</a>', page):
                self.assertEqual(style, 'btn-outline-primary', path)

    def test_the_funding_lines_dropdowns_are_the_sites(self):
        from finance.forms import FRLineItemForm
        self.assertIn('form-select', FRLineItemForm.Meta.widgets['lnl_spend_category'].attrs['class'])
        self.assertIn('class="form-select fin-line-move"', dict(templates())['partials/_fr_line_row.html'])
        self.assertIn('#fin-fr-lines .form-select', stylesheet())

    def test_the_stylesheet_keeps_these_readable_and_pressable(self):
        css = stylesheet()
        touch = css[css.index('@media (pointer: coarse) {'):]
        for rule in ('.fin-row-select {', '#fin-browse {', '.fin-howto > summary, .fin-panel-fold > summary {'):
            self.assertIn(rule, touch)
        self.assertIn('.fin-immutable .text-success { color: var(--lnl-ok) !important; }', css)
        self.assertIn('.fin-dropzone-hint a { color: var(--lnl-edit); }', css)
        # On a phone the ledger's amount sits beside the description.
        self.assertRegex(css, r'max-width: 767\.98px\) \{\s*#fin-ledger-table \[data-col="payee"\]')


class ColorTests(SimpleTestCase):
    """ A burndown takes the charts' colors from finance.css, not Bootstrap's, and a purple tag says Projection. """

    #: The queue's tag names the account a line was paid from, 226-AG or
    #: 315-AG, and is colored for the side that account starts it on.
    ACCOUNT_TAGS = {('queue.html', '{{ row.txn.partition_code_label }}')}

    def test_no_page_asks_for_bootstraps_bar_colors(self):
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


class PoorWifiTests(SimpleTestCase):
    """ What a finance script does when the server is slow to answer, or doesn't. """

    def test_a_queue_row_stops_waiting_and_says_so(self):
        # Without a limit a row whose answer never came stayed busy, its button off, until the page was reloaded,
        # which loses what was typed into every other row.
        script = os.path.join(TEMPLATES, '..', '..', 'static', 'js', 'queue.js')
        with io.open(script, encoding='utf-8') as source:
            text = source.read()
        requests = text.split('$.ajax({')[1:]
        self.assertEqual(len(requests), 2)  # settling or matching a row, and Undo
        for request in requests:
            self.assertIn('timeout: ANSWER_MS', request.split('}).done(')[0])
            # No answer is told apart from a refusal: it says to try again, not to reload.
            self.assertIn('if (!xhr.status) {', request.split('.fail(')[1])
            self.assertIn('rowMessage($row, NO_ANSWER,', request.split('.fail(')[1])
