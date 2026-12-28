"""
Guards for the front end: every page runs on Bootstrap 5, Bootstrap Icons and one copy of
jQuery, all loaded by ``site_tmpl/partials/_vendor_assets.html``, and keeps the site's design rules
(``DESIGN.md``, ``docs/develop/front-end.rst``) as far as a scan can tell.

Nearly all scan the source rather than render pages, so they catch a Bootstrap 3 class pasted into
a template nobody happens to open in a test.
"""
import datetime
import os
import pathlib
import re
import sys

from django.conf import settings
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.views.defaults import server_error

TEMPLATES = str(settings.TEMPLATES[0]['DIRS'][0])
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATIC_JS = os.path.join(REPO, 'static', 'js')

#: Not lnldb's pages: emails and PDFs carry their own inline styles, and admin/ overrides
#: Django admin's templates, as events_admin/ adds pages to it.
SKIP_DIRS = {'emails', 'pdf_templates', 'admin', 'events_admin'}
#: Our own scripts: everything in static/js but the one library there.
OWN_JS = sorted(name for name in os.listdir(STATIC_JS) if name.endswith('.js') and name != 'Chart.bundle.min.js')

#: Bootstrap 3 and 4 class names with no meaning in Bootstrap 5.
OLD_CLASSES = re.compile(
    r'(?<![\w-])(glyphicon(?:-[\w-]+)?|btn-default|btn-xs|btn-block|pull-(?:left|right)|col-xs-\d+|'
    r'panel(?:-[\w-]+)?|well(?:-sm|-lg)?|label-(?:default|primary|success|info|warning|danger)|'
    r'help-block|control-label|form-group|has-(?:error|success|warning)|input-(?:sm|lg)|'
    r'table-condensed|img-responsive|sr-only|navbar-(?:default|inverse|toggle|header)|'
    r'dropdown-menu-(?:right|left)|form-inline|text-(?:left|right)|float-(?:left|right)|'
    r'[mp][lr]-(?:\d|auto)|badge-(?:primary|secondary|success|danger|warning|info)|'
    r'badge-(?:light|dark)|hidden-(?:xs|sm|md|lg|print)|visible-(?:xs|sm|md|lg|print)(?:-[\w]+)?|hide|'
    r'form-row|no-gutters|custom-(?:select|control|file|range|switch|checkbox|radio)|input-group-(?:addon|btn)|'
    r'pager|page-header|media(?:-[\w]+)?|thumbnail|nav-stacked|nav-justified|dl-horizontal|btn-group-justified|'
    r'checkbox-inline|radio-inline|help-inline|center-block|img-rounded|'
    r'fa[srb]?|fa-[\w-]+|jumbotron|caret|ui)(?![\w-])')
#: A button or link whose text is an X, however it is written: the entity, the
#: character, its number, or a letter X on its own, perhaps inside a span.
AN_X = re.compile(r'<(?:button|a)\b[^>]*>\s*(?:<span\b[^>]*>\s*)*'
                  r'(?:&times;|&#0*215;|&#x0*d7;|×|x(?=\s*<))', re.IGNORECASE)
CLASS_ATTR = re.compile(r'\bclass="([^"]*)"')
OLD_DATA = re.compile(r'\bdata-(?:toggle|dismiss|parent|ride|slide)=')
CDN = re.compile(r'(?:bootstrapcdn|code\.jquery\.com|ajax\.googleapis\.com/ajax/libs/jquery|'
                 r'use\.fontawesome\.com|semantic-ui|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com)')


def read(path):
    """ The text of a file, closed again: a bare open(path).read() leaves a ResourceWarning per file. """
    return pathlib.Path(path).read_text(encoding='utf-8')


def our_templates():
    for root, dirs, files in os.walk(TEMPLATES):
        rel_root = os.path.relpath(root, TEMPLATES).replace('\\', '/')
        top = rel_root.split('/')[0]
        if top in SKIP_DIRS:
            dirs[:] = []
            continue
        for name in files:
            if name.endswith(('.html', '.tmpl')):
                yield os.path.join(root, name), (name if rel_root == '.' else rel_root + '/' + name)


def drawn_on_paper_or_in_email(rel):
    """ PDFs and emails load none of our stylesheets, so they carry sizes and colors of their own. """
    return rel.endswith('_pdf.html') or rel == 'finance/multibill_invoice.html' or '/emails/' in rel


def extends(text):
    """ The template this one extends, or None. """
    found = re.search(r'\{%\s*extends\s+[\'"]([^\'"]+)[\'"]', text)
    return found.group(1) if found else None


def members_pages():
    """ (name, text) of every template that ends up extending base_admin.html, however many steps away. """
    texts = {}
    for path, rel in our_templates():
        with open(path, encoding='utf-8') as f:
            texts[rel] = f.read()
    for rel, text in sorted(texts.items()):
        parent = extends(text)
        while parent and parent != 'base_admin.html':
            parent = extends(texts.get(parent, ''))
        if parent:
            yield rel, text


def pages_and_their_parts():
    """ (name, text) of every members' page and of every partial, which are drawn in one. """
    yield from members_pages()
    for path, rel in our_templates():
        if 'partials/' in rel and not drawn_on_paper_or_in_email(rel):
            yield rel, read(path)


def class_values(text):
    for value in CLASS_ATTR.findall(text):
        # Template tags inside a class attribute are not class names.
        yield re.sub(r'\{[%{].*?[%}]\}', ' ', value)


class FrontEndTests(SimpleTestCase):

    def test_no_bootstrap_3_or_4_classes_in_templates(self):
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for value in class_values(text):
                for match in OLD_CLASSES.finditer(value):
                    found.append('%s: %s' % (rel, match.group(1)))
        self.assertEqual(found, [], 'Bootstrap 3/4 classes left in templates')

    def test_no_bootstrap_3_or_4_classes_in_python(self):
        """ Forms and views build markup too: crispy css_class values and HTML snippets in strings. """
        python_classes = re.compile(r'''(?:\bclass=\\?["']|\bcss_class\s*=\s*["'])([^"'\\]*)''')
        found = []
        for rel, text in our_python():  # comments can quote old markup; only code counts
            for value in python_classes.findall(text):
                for match in OLD_CLASSES.finditer(re.sub(r'\{[%{].*?[%}]\}', ' ', value)):
                    found.append('%s: %s' % (rel, match.group(1)))
        self.assertEqual(found, [], 'Bootstrap 3/4 classes left in Python strings')

    def test_no_bootstrap_3_data_attributes(self):
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                if OLD_DATA.search(f.read()):
                    found.append(rel)
        for name in OWN_JS:
            with open(os.path.join(STATIC_JS, name), encoding='utf-8') as f:
                text = f.read()
            if OLD_DATA.search(text) or 'data-toggle' in text:
                found.append(name)
        self.assertEqual(found, [], 'Bootstrap 5 names these data-bs-*')

    def test_no_bootstrap_3_classes_in_our_scripts(self):
        found = []
        for name in OWN_JS:
            with open(os.path.join(STATIC_JS, name), encoding='utf-8') as f:
                text = f.read()
            for old in ('glyphicon', 'btn-default', 'has-error', 'help-block', '.form-group', 'panel-heading', 'panel-body',
                        'hidden-print'):
                if re.search(r'(?<![\w-])' + re.escape(old) + r'(?![\w-])', text):
                    found.append('%s: %s' % (name, old))
        self.assertEqual(found, [])

    def test_libraries_come_from_the_shared_include_only(self):
        """ No page loads its own copy of Bootstrap, jQuery, Font Awesome or Semantic UI from a CDN. """
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                if CDN.search(f.read()):
                    found.append(rel)
        self.assertEqual(found, [])

    def test_nothing_comes_from_the_public_websites_folder(self):
        """ /assets/ is the static website's folder. Production serves it beside LNLDB, a dev server doesn't, and LNLDB
        must work without it: icons, logos and styles come from static/. """
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                if re.search(r"""(?:href|src)=["']?/?assets/""", f.read()):
                    found.append(rel)
        self.assertEqual(found, [])

    def test_every_static_file_a_template_names_exists(self):
        """ A deleted script fails quietly: the page still opens, without what the script did. """
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                for name in re.findall(r"""\{%\s*static\s+['"]([^'"]+)['"]""", f.read()):
                    if not finders.find(name):
                        found.append('%s: %s' % (rel, name))
        self.assertEqual(found, [])

    def test_no_semantic_ui_form_layouts(self):
        """ Forms lay themselves out with crispy's FormHelper, not Semantic UI's field lists. """
        found = []
        for app in settings.INSTALLED_APPS:
            app_dir = pathlib.Path(REPO, app.split('.')[0])
            # A forms package (finance/forms/) is read module by module.
            for path in [app_dir / 'forms.py', *sorted(app_dir.glob('forms/*.py'))]:
                if not path.is_file():
                    continue
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                if re.search(r'\(\s*"(?:Field|Text|Two Fields)",|_no_label|_field_class|ui dividing header', text):
                    found.append(str(path))
        self.assertEqual(found, [])

    def test_every_base_template_uses_the_shared_include(self):
        for name in ('base.html', 'base_centered.html'):
            with open(os.path.join(TEMPLATES, name), encoding='utf-8') as f:
                self.assertIn("partials/_vendor_assets.html", f.read(), name)

    def test_the_full_screen_pages_leave_out_the_pickers(self):
        """ Login, the welcome wizard and the error pages have no people picker, date box or table of lines, so they
        don't fetch jQuery UI, flatpickr or the table-rows script. The members' pages still do. """
        from django.template.loader import render_to_string
        heavy = ('jquery-ui', 'flatpickr', 'formset_rows.js')
        signed_out = render_to_string('registration/logout.html')
        for name in heavy:
            self.assertNotIn(name, signed_out)
        for name in ('bootstrap.min.css', 'lnl-theme.css', 'jquery.min.js', 'bootstrap.bundle.min.js', 'js/lnl.js'):
            self.assertIn(name, signed_out)
        members = render_to_string('partials/_vendor_assets.html')
        for name in heavy:
            self.assertIn(name, members)

    def test_jquery_ui_is_only_autocomplete(self):
        """ Every page loads it for its pickers, so an upgrade must not bring the whole library back. """
        script, styles = (read(os.path.join(REPO, 'static', 'vendor', 'jquery-ui-1.14.2', name))
                          for name in ('jquery-ui.min.js', 'jquery-ui.min.css'))
        self.assertEqual(sorted(set(re.findall(r'\.widget\("ui\.(\w+)"', script))), ['autocomplete', 'menu'])
        self.assertIn('.ui-autocomplete', styles)
        for text in (script, styles):
            self.assertIn('jQuery UI - v1.14.2', text)
            self.assertIn('Licensed MIT', text)
            self.assertLess(len(text), 40000)

    def test_help_opens_the_user_guides(self):
        self.assertIn('/en/latest/help/user-guides.html"', read(os.path.join(TEMPLATES, 'base.html')))
        self.assertTrue(os.path.exists(os.path.join(REPO, 'docs', 'help', 'user-guides.rst')))

    def test_dates_and_times_use_the_vendored_flatpickr(self):
        """ flatpickr draws every date and time box (lnl.js), so it loads once, from the shared include, before the
        theme that dresses it and the script that starts it; the forms still send the browser's own boxes. """
        with open(os.path.join(TEMPLATES, 'partials', '_vendor_assets.html'), encoding='utf-8') as f:
            include = f.read()
        self.assertLess(include.index('vendor/flatpickr-4.6.13/flatpickr.min.css'), include.index('css/lnl-theme.css'))
        self.assertLess(include.index('vendor/flatpickr-4.6.13/flatpickr.min.js'), include.index('js/lnl.js'))
        self.assertTrue(os.path.exists(os.path.join(REPO, 'static', 'vendor', 'flatpickr-4.6.13', 'LICENSE.md')))

    def test_every_week_starts_on_monday(self):
        for name, setting in (('lnl.js', 'firstDayOfWeek: 1'), ('lnl-calendar.js', 'firstDay: 1')):
            with open(os.path.join(REPO, 'static', 'js', name), encoding='utf-8') as script:
                self.assertIn(setting, script.read(), name)
        from helpers.widgets import NativeDateInput, NativeTimeInput
        self.assertIn('type="date"', NativeDateInput().render('day', None))
        self.assertIn('type="time"', NativeTimeInput().render('at', None))

    def test_a_full_screen_page_always_has_a_title(self):
        """ A page that sets no title and is given none gets the club's name: a missing variable is "", never None. """
        self.assertIn('<title>WPI Lens and Lights</title>', render_to_string('base_centered.html'))
        self.assertIn('<title>Log in</title>', render_to_string('base_centered.html', {'title': 'Log in'}))

    def test_500_page_stands_alone(self):
        """ 500.html is drawn when the site has failed, so it must need nothing: here Django's own view gives it no context. """
        response = server_error(RequestFactory().get('/'))
        self.assertEqual(response.status_code, 500)
        html = response.content.decode()
        self.assertIn('Something went wrong</h1>', html)
        self.assertIn('vendor/bootstrap-5.3.9/css/bootstrap.min.css', html)
        self.assertIn('img/lnl-mark.svg', html)  # the other error pages' look, from Bootstrap's classes
        self.assertNotIn('<script', html)

    def test_print_layout_is_generated_from_the_vendored_bootstrap(self):
        """ print-layout.css gives printed pages Bootstrap's desktop layout; after a Bootstrap upgrade it must be
        made again, or print keeps the old version's rules. """
        sys.path.insert(0, os.path.join(REPO, 'tools'))
        try:
            import print_layout
        finally:
            sys.path.pop(0)
        with open(print_layout.OUTPUT, encoding='utf-8') as f:
            self.assertEqual(f.read(), print_layout.build(), 'run python tools/print_layout.py')
        with open(os.path.join(TEMPLATES, 'partials', '_vendor_assets.html'), encoding='utf-8') as f:
            self.assertIn(print_layout.bootstrap_css().relative_to(REPO).as_posix().replace('static/', '', 1), f.read())

    def test_no_script_holds_up_the_page(self):
        """ On slow wifi a page shows once its styles are in: scripts wait (defer), and run in the order they are named.
        One without defer would run before lnl.js, which it may need. jQuery is the exception (_vendor_assets.html). """
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                html = f.read()
            found += ['%s: %s' % (rel, tag) for tag in re.findall(r'<script\b[^>]*\bsrc=[^>]*>', html)
                      if ' defer ' not in tag and 'jquery.min.js' not in tag]
            found += ['%s: %s' % (rel, tag) for tag in re.findall(r'{{ *\w+\.media *}}', html)]
        self.assertEqual(found, [], 'write <script defer src=...>, and {{ form.media|deferred }}')

    def test_hidden_columns_are_hidden_before_the_table_is_drawn(self):
        """ lnl.js runs once the whole page is in, so on slow wifi a table was drawn with every column and then jumped.
        The partial reads what lnl.js saves, and leaves its style where lnl.js looks for it. """
        early, script = read(os.path.join(TEMPLATES, 'partials', '_columns_early.html')), read(os.path.join(STATIC_JS, 'lnl.js'))
        for shared in ("'lnl-cols:' + box.getAttribute('data-lnl-columns-key')", "box.getAttribute('data-lnl-columns-hidden')",
                       'box.lnlColumnsStyle', '"] { display: none; }'):
            self.assertIn(shared, early)
            self.assertIn(shared, script)
        self.assertIn('document.currentScript.previousElementSibling', early)

    def test_every_columns_menu_is_followed_by_the_partial_that_hides_its_columns_early(self):
        """ The partial reads the box before it, so it goes straight after the menu's closing tag, as its next sibling. """
        follows = re.compile(r'lnl-columns-menu"></div>\s*</div>\s*{% include \'partials/_columns_early.html\' %}')
        menus = [(rel, read(path)) for path, rel in our_templates() if 'data-lnl-columns=' in read(path)]
        self.assertGreaterEqual(len(menus), 2)
        self.assertEqual([rel for rel, html in menus if html.count('data-lnl-columns=') != len(follows.findall(html))], [])

    def test_the_small_icon_font_has_every_icon_we_use(self):
        """ An icon it lacks still shows, but the page downloads all 130 KB of Bootstrap Icons for it. """
        sys.path.insert(0, os.path.join(REPO, 'tools'))
        try:
            import icon_font
        finally:
            sys.path.pop(0)
        names = {code: name for name, code in icon_font.codes().items()}
        self.assertEqual(sorted(names[code] for code in icon_font.used(guess=False) - icon_font.in_font()), [],
                         'run uv run --no-project --with fonttools --with brotli python tools/icon_font.py')
        with open(icon_font.CSS, encoding='utf-8') as f:
            self.assertIn(icon_font.vendored().parent.name, f.readline())

    def test_print_uses_the_desktop_layout(self):
        """ A printed page is narrower than the md breakpoint but laid out at desktop width (local_styles.css), so
        our own md and lg rules must name print too, and our rules for narrow screens must be screen only. """
        found = []
        for name in ('lnl-theme.css', 'local_styles.css', 'finance.css'):
            with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
                for query in re.findall(r'@media([^{]*)\{', f.read()):
                    width = re.search(r'(min|max)-width:\s*(\d+)', query)
                    if not width or not 700 < int(width.group(2)) < 1000:
                        continue
                    needed = 'print' if width.group(1) == 'min' else 'screen'
                    if needed not in query:
                        found.append('%s: @media%s' % (name, query))
        self.assertEqual(found, [], 'a min-width rule from 768px to 992px needs "print, ", a max-width one "screen and "')

    def test_our_stylesheets_have_no_stray_comment_text(self):
        """ A comment that closes without opening turns the text before it into a selector, and the browser drops
        the rule that follows it without a word. """
        found = []
        for name in ('lnl-theme.css', 'local_styles.css', 'finance.css', 'centered.css', 'survey.css'):
            with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
                body = re.sub(r'/\*.*?\*/', ' ', f.read(), flags=re.S)
            if '*/' in body or '/*' in body:
                found.append(name)
        self.assertEqual(found, [])

    def test_table_rows_use_bootstrap_5_colors(self):
        """ <tr class="warning"> colored a row in Bootstrap 3; Bootstrap 5 needs table-warning. """
        row = re.compile(r'''<(?:tr|td|th)\b[^>]*\bclass=["']([^"']*)["']''')
        token = re.compile(r'(?<![\w-])(?:warning|info|success|danger|active|error)(?![\w-])')
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                for value in row.findall(f.read()):
                    if token.search(re.sub(r'\{[%{].*?[%}]\}', ' ', value)):
                        found.append('%s: %s' % (rel, value))
        self.assertEqual(found, [])




class LinkRuleTests(TestCase):
    def test_a_link_to_a_new_tab_gives_it_no_hold_on_this_one(self):
        found = []
        for root, dirs, files in os.walk(TEMPLATES):
            for name in files:
                text = pathlib.Path(root, name).read_text(encoding='utf-8')
                found += [name for tag in re.findall(r'<a\b[^>]*target="_blank"[^>]*>', text) if 'noopener' not in tag]
        # A link written in Python (a form's layout) is held to the same
        for rel, text in our_python():
            found += [rel for tag in re.findall(r'<a\b[^>]*target="_blank"[^>]*>', text) if 'noopener' not in tag]
        self.assertEqual(found, [])

    @override_settings(GA_ID='')
    def test_nothing_is_asked_of_google_without_an_id(self):
        self.assertNotContains(self.client.get('/login/'), 'google-analytics')


class DesignRuleTests(SimpleTestCase):
    """ The site's design rules (docs/develop/front-end.rst, "Shared pieces"), as far as a scan can tell. """

    def test_a_buttons_size_comes_from_where_it_sits(self):
        size = re.compile(r'(?<![\w-])(?:btn-sm|btn-lg|btn-group-sm|btn-group-lg|form-control-sm|form-select-sm)(?![\w-])')
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for value in class_values(text):
                if size.search(value):
                    found.append('%s: %s' % (rel, value))
        # A form's widgets get their classes in Python.
        found += [path for path, text in our_python() if size.search(text)]
        self.assertEqual(found, [], 'size classes: the theme sizes a button by where it sits')

    def test_no_class_stands_in_for_one_of_ours(self):
        """ Bootstrap's own names for what the theme already has: quiet words, red words, and a row set apart. """
        ours = {'text-muted': 'text-body-secondary', 'text-danger-emphasis': 'text-danger', 'table-active': 'lnl-row-apart',
                'form-horizontal': 'nothing: labels go above their boxes'}
        found = ['%s: %s, use %s' % (rel, name, ours[name]) for path, rel in our_templates()
                 for value in class_values(read(path)) for name in value.split() if name in ours]
        self.assertEqual(found, [])

    def test_the_space_between_sections_is_the_themes(self):
        """ One gap over every section (DESIGN.md, "Spacing"): lnl-section has it. A page that adds a margin or a line of
        its own is how there came to be seven. """
        found = []
        for rel, text in pages_and_their_parts():
            found += ['%s: %s' % (rel, value) for value in class_values(text) if re.search(r'(?<![\w-])m[tby]-[45](?![\w-])', value)]
            found += ['%s: %s' % (rel, line) for line in re.findall(r'<hr\b[^>]*>', text) if 'dropdown-divider' not in line]
        self.assertEqual(found, [], 'use <section class="lnl-section">')

    def test_no_style_is_written_on_an_element(self):
        """ But a column's width, what a script shows or hides, and a value that comes from the record. """
        may = re.compile(r'\s*(?:(?:min-)?width:\s*[\d.]+(?:px|rem|%);?|display:\s*none;?)\s*')
        found = ['%s: %s' % (rel, style) for path, rel in our_templates() if not drawn_on_paper_or_in_email(rel)
                 for style in re.findall(r'\sstyle="([^"]*)"', read(path)) if '{{' not in style and not may.fullmatch(style)]
        self.assertEqual(found, [], 'use a class')

    def test_every_column_name_says_what_it_heads(self):
        """ scope="col" in a heading row, "row" at the start of a row, for a screen reader. Finance's tables wait. """
        found = ['%s: %s' % (rel, cell) for path, rel in our_templates()
                 if not drawn_on_paper_or_in_email(rel) and not rel.startswith('finance/')
                 for cell in re.findall(r'<th\b[^>]*>', read(path)) if 'scope=' not in cell]
        self.assertEqual(found, [])

    def test_a_table_wider_than_the_phone_scrolls_in_its_box(self):
        """ Words for screen readers are positioned, so they hang outside a box that isn't, and the page slides. """
        with open(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'), encoding='utf-8') as f:
            self.assertIn('.lnl-table-wrap, .table-responsive { position: relative; }', f.read())

    def test_an_error_message_is_drawn_like_every_other_error(self):
        """ Django tags messages.error() "error", which base.html writes as alert-error: it shares alert-danger's rule. """
        with open(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'), encoding='utf-8') as f:
            css = f.read()
        self.assertEqual(re.findall(r'^[^{}\n]*\.alert-error[^{}\n]*\{', css, re.M), ['.alert-danger, .alert-error {'])
        self.assertNotIn('var(--bs-', re.search(r'\.alert-debug \{[^}]*\}', css).group(0))

    def test_the_search_drop_down_is_big_enough_for_a_thumb(self):
        """ Its rows grow with the menus on a touch screen, and only there. """
        with open(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'), encoding='utf-8') as f:
            css = f.read()
        rule = '.lnl-quick-item { padding-top: .7rem; padding-bottom: .7rem; }'
        touch = css.index('/* ---- Touch screens')
        self.assertIn(rule, css[touch:])
        self.assertNotIn(rule, css[:touch])

    def test_a_pickers_matches_are_easy_to_tap(self):
        """ They grow like the menus on a touch screen, and only there. """
        css = read(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'))
        rule = '.ui-menu .ui-menu-item .ui-menu-item-wrapper { padding-top: .7rem; padding-bottom: .7rem; }'
        touch = css.index('/* ---- Touch screens')
        self.assertIn(rule, css[touch:])
        self.assertNotIn(rule, css[:touch])

    def test_the_search_drop_down_holds_only_options(self):
        """ It is a listbox, which may own nothing but options: a heading is hidden from a screen reader, and the line
        that says nothing matched is an option that can't be chosen, so it is read. """
        with open(os.path.join(STATIC_JS, 'lnl.js'), encoding='utf-8') as f:
            script = f.read()
        self.assertNotIn("appendChild(el('div', 'lnl-quick-", script)
        self.assertIn("h.setAttribute('aria-hidden', 'true')", script)
        self.assertIn("none.setAttribute('role', 'option')", script)

    def test_the_search_shortcut_copes_with_a_keydown_that_has_no_key(self):
        """ A browser filling in a form sends one, and e.key.toLowerCase() would throw on it. """
        script = read(os.path.join(STATIC_JS, 'lnl.js'))
        shortcut = script[script.index("document.addEventListener('keydown'"):]
        self.assertLess(shortcut.index('!e.key'), shortcut.index('e.key.toLowerCase()'))

    def test_a_tags_note_opens_without_a_mouse(self):
        """ The body listens for every tag, so a new one needs only its title; a link or a button is pressed instead. """
        script = read(os.path.join(STATIC_JS, 'lnl.js'))
        self.assertIn("new bootstrap.Tooltip(document.body, {selector: NOTES, container: 'body', trigger: 'hover focus'", script)
        notes = script[script.index('var NOTES'):script.index("].join('')")]
        for part in ('.lnl-tag', '.lnl-status', '.fin-cross-badge', '[title]', '[data-bs-original-title]',
                     'button, label, summary) *'):
            self.assertIn(part, notes)
        self.assertIn("note.tabIndex = stops.has(table) ? -1 : 0", script)
        css = read(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'))
        self.assertIn('.fin-cross-badge):is([title], [data-bs-original-title]) { cursor: pointer; }',
                      css[css.index('/* ---- Touch screens'):])

    def test_files_are_never_called_attachments(self):
        """ In a page's own words. The names of fields, addresses and blocks keep the old one. """
        found = []
        for root, dirs, files in os.walk(TEMPLATES):
            for name in files:
                text = read(os.path.join(root, name))
                words = re.sub(r'\{%\s*comment.*?endcomment\s*%\}|\{#.*?#\}|<!--.*?-->|\{%.*?%\}|\{\{.*?\}\}|<[^>]*>', ' ',
                               text, flags=re.S)
                labels = re.findall(r'(?:label|title)="([^"]*)"', text)
                found += [name for each in [words] + labels if re.search(r'\battachments?\b', each, re.I)]
        self.assertEqual(found, [], 'say file')

    def test_charts_are_in_the_pages_font(self):
        with open(os.path.join(STATIC_JS, 'lnl.js'), encoding='utf-8') as f:
            self.assertIn('Chart.defaults.global.defaultFontFamily = getComputedStyle(document.body).fontFamily', f.read())

    def test_a_stacked_tables_cells_say_what_they_are(self):
        """ On a phone the column names are gone, so a cell names itself or is one the theme places by data-col. """
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for table in re.findall(r'<table\b[^>]*lnl-stack-table.*?</table>', text, re.DOTALL):
                found += ['%s: %s' % (rel, cell) for cell in re.findall(r'<td\b[^>]*', table)
                          if not re.search(r'\b(?:data-label|data-col|colspan)=', cell)]
        self.assertEqual(found, [])

    def test_row_stripes_come_from_the_theme(self):
        """ The theme tints every second row; Bootstrap's class tints the other ones too, so no row would stand out. """
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                for value in class_values(f.read()):
                    if 'table-striped' in value:
                        found.append('%s: %s' % (rel, value))
        self.assertEqual(found, [], 'lnl-theme.css stripes every .table already')

    def test_no_green_or_amber_buttons(self):
        """ Gold is the one main action, outline any other, red only the last step of a delete. """
        color = re.compile(r'(?<![\w-])btn-(?:success|warning|info|outline-success|outline-warning|outline-info)(?![\w-])')
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for value in class_values(text):
                if color.search(value):
                    found.append('%s: %s' % (rel, value))
        self.assertEqual(found, [])

    def test_tags_not_bootstrap_badges(self):
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for value in class_values(text):
                if re.search(r'(?<![\w-])text-bg-\w+', value) and re.search(r'(?<![\w-])badge(?![\w-])', value):
                    found.append('%s: %s' % (rel, value))
        self.assertEqual(found, [], 'use lnl-tag (lnl-tag-ok, -warn, -danger, -info)')

    def test_projections_purple_is_written_once(self):
        """ Purple means Projection (DESIGN.md, "The two sides"), and comes from --lnl-projection. """
        purple = re.compile(r'#(?:6f42c1|c3aef0)\b', re.IGNORECASE)
        found = []
        for name in ('local_styles.css', 'finance.css', 'centered.css', 'survey.css'):
            with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
                if purple.search(f.read()):
                    found.append(name)
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                if purple.search(f.read()):
                    found.append(rel)
        self.assertEqual(found, [], 'use var(--lnl-projection)')

    def test_a_projection_row_has_a_bar_and_no_fill(self):
        """ The maintainer chose the thin purple bar over a tinted row, and it is the same rule on every page. """
        rules = []
        for name in ('lnl-theme.css', 'local_styles.css', 'finance.css'):
            with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
                css = re.sub(r'/\*.*?\*/', ' ', f.read(), flags=re.S)
            rules += [(name, body) for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css)
                      if 'row-projection' in selector]
        self.assertEqual({name for name, body in rules}, {'lnl-theme.css'})
        self.assertTrue(any('border-left: 3px solid var(--lnl-projection)' in body for name, body in rules))
        for name, body in rules:
            self.assertNotIn('background', body)
            self.assertNotIn('--bs-table-bg', body)

    def test_words_on_the_partition_switch_are_readable(self):
        """ 4.5:1 on the solid blue and purple, in light and dark mode. """
        def luminance(color):
            if len(color) == 4:
                color = '#' + ''.join(c * 2 for c in color[1:])
            parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            parts = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
            return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

        with open(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'), encoding='utf-8') as f:
            css = f.read()
        values = {token: re.findall(r'--lnl-%s:\s*(#[0-9a-fA-F]+)' % token, css)
                  for token in ('accent', 'projection', 'on-partition')}
        for mode in (0, 1):
            words = luminance(values['on-partition'][mode])
            for side in ('accent', 'projection'):
                fill = luminance(values[side][mode])
                ratio = (max(words, fill) + 0.05) / (min(words, fill) + 0.05)
                self.assertGreaterEqual(ratio, 4.5, '%s in %s mode' % (side, ('light', 'dark')[mode]))

    def test_the_main_button_reads_and_shows(self):
        """ Near-black words on the gold are 4.5:1, and its edge is 3:1 on the page, in both modes. The admin has its own
        copy of the values, which must be the same. """
        sheet = css('lnl-theme.css')
        value = {name: re.findall(r'--lnl-%s:\s*(#[0-9a-fA-F]{6})' % name, sheet) for name in ('main', 'main-hover', 'main-active', 'main-edge')}
        words = re.findall(r'--lnl-on-main:\s*(#[0-9a-fA-F]{6})', sheet)[0]
        for name in ('main', 'main-hover', 'main-active'):
            self.assertEqual(len(value[name]), 2)
            for gold in value[name]:
                self.assertGreaterEqual(contrast(words, gold), 4.5, '%s %s' % (name, gold))
        self.assertGreaterEqual(contrast(value['main-edge'][0], '#ffffff'), 3)
        self.assertGreaterEqual(contrast(value['main'][1], '#212529'), 3)  # its own edge on a dark page
        admin = read(os.path.join(TEMPLATES, 'admin', 'base_site.html'))
        self.assertIn('--default-button-bg: light-dark(%s, %s);' % tuple(value['main']), admin)
        self.assertIn('--default-button-hover-bg: light-dark(%s, %s);' % tuple(value['main-hover']), admin)
        self.assertIn('--default-button-fg: %s; --default-button-edge: light-dark(%s, %s);'
                      % (words, value['main-edge'][0], value['main'][1]), admin)

    def test_no_style_blocks_in_page_templates(self):
        """ Styles live in the stylesheets. The exception is finance's no-script fallback. """
        allowed = {'finance/base_finance.html'}
        found = []
        for path, rel in our_templates():
            if rel in allowed or drawn_on_paper_or_in_email(rel):
                continue
            with open(path, encoding='utf-8') as f:
                for block in re.findall(r'<style[^>]*>(.*?)</style>', f.read(), re.S):
                    if block.strip() != '{{ styles }}':
                        found.append(rel)
        self.assertEqual(found, [])

    def test_type_comes_from_the_scale(self):
        """ A size is a step of the scale (--lnl-fs-*), or in rem or em, so it grows with a reader's larger default
        font. A size in pt or px does neither. """
        found = []
        for name in ('lnl-theme.css', 'local_styles.css', 'finance.css', 'centered.css', 'survey.css', 'admin.css'):
            with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
                if re.search(r'font-size:\s*[\d.]+p[tx]', f.read()):
                    found.append(name)
        for path, rel in our_templates():
            if drawn_on_paper_or_in_email(rel):
                continue
            with open(path, encoding='utf-8') as f:
                if re.search(r'font-size:\s*[\d.]+p[tx]', f.read()):
                    found.append(rel)
        self.assertEqual(found, [])

    def test_no_literal_none_or_true_in_cells(self):
        """ Nothing there is the gray dash (lnldb_tags or_dash); a yes/no is |yesno:"Yes,No". """
        literal = re.compile(r'<(?:td|li)[^>]*>\s*(?:None|True|False|N/A)\s*</(?:td|li)>|^\s*None (?:Assigned|Set)\s*$', re.M)
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                if literal.search(f.read()):
                    found.append(rel)
        self.assertEqual(found, [])


def our_python():
    """ (path, text) of every Python file of ours but migrations and tests, comments left out. """
    for app in settings.INSTALLED_APPS:
        folder = os.path.join(REPO, app.split('.')[0])
        if not os.path.isdir(folder):
            continue
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in ('migrations', 'tests', '__pycache__')]
            for name in files:
                if name.endswith('.py') and not name.startswith('test'):
                    with open(os.path.join(root, name), encoding='utf-8') as f:
                        text = '\n'.join(line for line in f.read().splitlines() if not line.lstrip().startswith('#'))
                    yield os.path.relpath(os.path.join(root, name), REPO), text


def css(name):
    """ One of our stylesheets, without its comments. """
    return re.sub(r'/\*.*?\*/', ' ', read(os.path.join(REPO, 'static', 'css', name)), flags=re.S)


def contrast(words, *under):
    """ The contrast of a color on layers of others, the first on top: "#rrggbb", or "rgba(r, g, b, a)" for a layer. """
    def parts(color):
        if color.startswith('#'):
            return [int(color[i:i + 2], 16) for i in (1, 3, 5)] + [1]
        return [float(n) for n in re.findall(r'[\d.]+', color)]

    def luminance(color):
        channels = [c / 255 for c in color[:3]]
        channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    ground = [255, 255, 255, 1]
    for layer in reversed([parts(color) for color in under]):
        ground = [layer[i] * layer[3] + ground[i] * (1 - layer[3]) for i in range(3)] + [1]
    light, dark = sorted((luminance(parts(words)), luminance(ground)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


class ShellTests(TestCase):
    """ What every page shares: the way past the bars, the folded menu on a phone, and what a thumb presses. """

    def test_a_keyboard_can_skip_the_bars(self):
        """ The first link of a page goes past the top bar and the tabs to the messages and the page, in <main>. """
        page = self.client.get('/list/', follow=True).content.decode()
        body = page[page.index('<body'):]
        self.assertRegex(re.search(r'<a\b[^>]*>', body).group(0), r'class="[^"]*visually-hidden-focusable[^"]*" href="#lnl-page"')
        main = body[body.index('<main id="lnl-page">'):body.index('</main>')]
        self.assertLess(body.index('lnl-skip'), body.index('<header'))
        self.assertIn('lnl-page-title', main)
        self.assertNotIn('lnl-footer', main)
        self.assertEqual(body.count('<main'), 1)

    def test_the_folded_menus_menus_open_from_the_left_edge(self):
        """ Color mode's menu hung from its short button's right end, and ran off the left of a phone. """
        sheet = css('lnl-theme.css')
        folded = sheet[sheet.index('@media screen and (max-width: 991.98px)'):sheet.index('.lnl-search { position: relative; }')]
        rule = re.search(r'\.lnl-navbar :is\(\.lnl-theme-switch, \.lnl-account\) > \.dropdown-menu\[data-bs-popper\] \{([^}]*)\}', folded)
        self.assertIsNotNone(rule)
        self.assertRegex(rule.group(1), r'right: auto;\s*left: 0;')
        self.assertIn('.lnl-navbar :is(.lnl-theme-switch, .lnl-account) { position: static; }', folded)
        # Signed out there are no areas to rule off.
        self.assertIn('.navbar-nav:first-child:not(:has(> li)) { display: none; }', folded)

    def test_the_bar_is_big_enough_for_a_thumb(self):
        """ The button that opens the menu and the way home are 44px (1rem is 14px), on a touch screen only. """
        sheet = read(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'))
        touch = sheet.index('/* ---- Touch screens')
        for rule in ('.lnl-navbar .navbar-toggler { min-width: 3.1429rem; min-height: 3.1429rem; }',
                     '.lnl-navbar .navbar-brand { padding-top: .6429rem; padding-bottom: .6429rem; }',
                     '.lnl-area-actions .btn { min-width: 2.75rem; }',
                     '.lnl-views, .lnl-scopes, .nav-pills { --bs-nav-link-padding-y: .7rem; }'):
            self.assertIn(rule, sheet[touch:])
            self.assertNotIn(rule, sheet[:touch])
        self.assertRegex(sheet[touch:], r'\.lnl-footer a \{\s*padding-top: \.8rem;')

    def test_a_pickers_matches_are_as_wide_as_its_box_on_a_phone(self):
        """ django-ajax-selects keeps the list to 60% of the page, narrower than the box on a phone. """
        self.assertIn('@media screen and (max-width: 767.98px) { ul.ui-autocomplete.ui-menu { max-width: calc(100vw - 3rem); } }',
                      css('lnl-theme.css'))

    def test_the_columns_menu_opens_from_its_buttons_left_on_a_phone(self):
        self.assertIn('@media screen and (max-width: 767.98px) { .lnl-columns-menu { --bs-position: start; } }', css('lnl-theme.css'))

    def test_quiet_words_read_on_a_row_under_the_pointer(self):
        """ DESIGN.md's Contrast Rule: 4.5:1 on what the words sit on, and the darkest of those is a hovered row. """
        sheet = css('lnl-theme.css')
        for mode, page in ((0, '#ffffff'), (1, '#212529')):   # Bootstrap's body background in each mode
            muted = re.findall(r'--lnl-muted:\s*(#[0-9a-fA-F]{6})', sheet)[mode]
            hover = re.findall(r'--lnl-row-hover:\s*(rgba\([^)]*\))', sheet)[mode]
            stripe = re.findall(r'--lnl-row-alt:\s*(rgba\([^)]*\))', sheet)[mode]
            for name, layers in (('page', []), ('striped row', [stripe]), ('hovered row', [hover])):
                self.assertGreaterEqual(contrast(muted, *layers, page), 4.5, '%s, %s mode' % (name, ('light', 'dark')[mode]))
        # The date and time boxes draw their icons in the same color.
        self.assertEqual(len(re.findall(r"fill='%23" + re.findall(r'--lnl-muted:\s*#([0-9a-fA-F]{6})', sheet)[0], sheet)), 2)

    def test_a_menus_heading_reads_on_a_dark_menu(self):
        """ The name over the account menu. Bootstrap's own gray for it is 3.3:1 there, and does not change with the mode. """
        self.assertIn('.dropdown-menu { --bs-dropdown-header-color: var(--bs-secondary-color); }', css('lnl-theme.css'))
        self.assertLess(contrast('#6c757d', '#212529'), 4.5)  # why the rule is there

    def test_a_printed_event_list_is_not_cut_off(self):
        """ With every date on one line the list is wider than the sheet. The way back is not printed either. """
        sheet = css('local_styles.css')
        self.assertIn('@media print { .event-list td[data-col^="datetime"] { white-space: normal; } }', sheet)
        printed = sheet[sheet.index('@media print {'):]
        self.assertIn('.lnl-page-back', printed[:printed.index('display: none !important')])

    def test_what_stands_alone_is_big_enough_for_a_thumb(self):
        """ A card's tick, a page number and a link in a notice had 25, 34 and 17px to press. On a touch screen only. """
        sheet = css('lnl-theme.css')
        touch = sheet.index('@media (pointer: coarse) {\n    .btn, .btn-lg')
        for rule in ('.lnl-stack-table > tbody > tr > td[data-col="tick"] input[type="checkbox"] { width: 2.75rem; height: 2.75rem; }',
                     '.page-link { min-width: 2.75rem; min-height: 2.75rem; }',
                     '.alert li:has(> a:not(.btn)) { padding: .45rem 0; }'):
            self.assertIn(rule, sheet[touch:])
            self.assertNotIn(rule, sheet[:touch])
        self.assertRegex(sheet[touch:], r'\.alert a:not\(\.btn\) \{\s*padding-top: \.6rem;')
        # The title beside the larger tick is as tall as it and stops short of it.
        self.assertIn('> td:is([data-col="title"], [data-col="event_name"]) { min-height: 2.75rem; padding-right: 3.25rem; }',
                      sheet[touch:])

    def test_a_link_on_its_own_is_38px_and_its_row_as_tall(self):
        """ It was 34px, in rows of 30px, so a press near its edge was the next row's. A link among words, or one of
        several in a cell, stays smaller, or it would answer for the line over it. On a touch screen only. """
        sheet = css('lnl-theme.css')
        touch = sheet.index('@media (pointer: coarse) {\n    .btn, .btn-lg')
        alone = re.search(r'\.table a:not\(\.btn, a ~ a, a ~ \* > a, :has\(~ a, ~ \* > a\)\)[^{}]*\{\s*padding-top: \.8rem;\s*padding-bottom: \.8rem;',
                          sheet)
        self.assertGreater(alone.start(), touch)
        rows = '.table > :not(caption) > * > :where(:has(> a:not(.btn), > * > a:not(.btn)), thead > :has(a) > *) { padding-top: .66rem; padding-bottom: .66rem; }'
        self.assertIn(rows, sheet[touch:])
        self.assertNotIn(rows, sheet[:touch])

    def test_the_edge_of_a_box_can_be_seen(self):
        """ A box to type in or pick from shows by its edge: 3:1 on every surface one sits on, in both modes. It was
        1.3:1. The lines of cards and tables keep the quiet color. """
        sheet = css('lnl-theme.css')
        edges = re.findall(r'--lnl-field-border:\s*(#[0-9a-fA-F]{6})', sheet)
        self.assertEqual(len(edges), 2)
        for mode, page in ((0, '#ffffff'), (1, '#212529')):
            surfaces = [re.findall(r'--lnl-surface-%s:\s*(#[0-9a-fA-F]{6})' % name, sheet)[mode] for name in ('faint', 'soft', 'tint')]
            for surface in [page] + surfaces:
                self.assertGreaterEqual(contrast(edges[mode], surface), 3, '%s, %s mode' % (surface, ('light', 'dark')[mode]))
        self.assertIn('.form-control, .form-select, .input-group-text { border-color: var(--lnl-field-border); }', sheet)
        self.assertIn('.form-control:focus, .form-select:focus { border-color: var(--lnl-focus); }', sheet)
        self.assertRegex(sheet, r'\.lnl-picker-one \.results_on_deck > div \{[^}]*solid var\(--lnl-field-border\)')
        self.assertIn(':root .EasyMDEContainer :is(.editor-toolbar, .CodeMirror) { border-color: var(--lnl-field-border); }', sheet)
        self.assertEqual(re.findall(r'--bs-border-color: (.*?);', sheet), ['var(--lnl-border)'] * 2)
        self.assertRegex(css('finance.css'), r'#fin-fr-lines textarea \{[^}]*border: 1px solid var\(--lnl-field-border\)')

    def test_a_table_of_lines_stacks_on_a_touch_tablet(self):
        """ It scrolled sideways there, with the X that removes a line off the screen. """
        query = '@media screen and (max-width: 767.98px), screen and (max-width: 991.98px) and (pointer: coarse) {'
        sheet = css('lnl-theme.css')
        stacked = [sheet[found.end():].split('\n}')[0] for found in re.finditer(re.escape(query), sheet)]
        self.assertTrue(any('.lnl-lines:not(.lnl-new-services *) > tbody > tr > td { display: block; width: 100%; }' in part for part in stacked))
        self.assertTrue(any('.lnl-new-services :is(table, tbody, tr, td) { display: block; width: 100%; }' in part for part in stacked))
        self.assertRegex(sheet, r'\(min-width: 992px\) \{\s*\.lnl-lines td > :is\(select')  # wider boxes only where it doesn't stack
        self.assertRegex(css('finance.css'), re.escape(query) + r'\s*#fin-fr-lines > tbody')

    def test_a_week_of_films_is_a_card_on_a_phone(self):
        """ Its days were off the side of the screen. Each box says its day, and the film's box says Film. """
        from django.forms import formset_factory
        from projection.forms import DateEntryFormSetBase
        weeks = formset_factory(DateEntryFormSetBase, extra=0, can_delete=True)(initial=[{'date': datetime.date(2027, 1, 16)}])
        page = render_to_string('formset_crispy_generic.html', {'formset': weeks})
        self.assertIn('lnl-weeks', page)
        self.assertEqual(re.findall(r'<td data-label="(\w+)" data-col="day">', page), ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'])
        self.assertIn('<td data-label="Film">', page)
        self.assertRegex(css('lnl-theme.css'), r'\.lnl-weeks > tbody > tr \{\s*display: grid; grid-template-columns: repeat\(7,')

    def test_a_notices_events_stack_on_a_phone(self):
        """ Four columns ran off a 360px screen. Only a narrow screen stacks them, and the crew list's table does the same. """
        from emails import previews
        page = previews.build('meeting-notice')[1]
        phone = page[page.index('@media (max-width: 480px)'):page.index('</style>')]
        self.assertIn('.lnl-events td { display: block !important; }', phone)
        self.assertIn('<table class="lnl-events"', page)
        self.assertIn('<table class="lnl-events"', previews.build('crew-list')[1])

    def test_buttons_in_the_tab_row_give_way_to_the_tabs(self):
        """ Where the tabs don't fit beside them they keep only their icons, so every one has an icon or is short, and the
        row is measured before it is drawn. """
        row = read(os.path.join(TEMPLATES, 'admin.nav.html'))
        self.assertIn("['is-tight', 'is-tighter'].forEach(", row)
        sheet = css('lnl-theme.css')
        self.assertIn('.is-tight .lnl-tab-actions .btn:has(> .bi) {', sheet)
        self.assertIn('.is-tighter .lnl-area-action-label {', sheet)
        self.assertNotIn('is-bare', sheet)

    def test_a_row_of_tabs_hides_its_bar_on_touch(self):
        """ The rule that hides it comes before the row's own "thin", which won. Finance's billing tabs had their own. """
        sheet = css('lnl-theme.css')
        hidden = sheet.index('.lnl-scroll-tabs { --bs-nav-link-padding-y: .85rem; scrollbar-width: none; }')
        self.assertLess(sheet.index('.lnl-scroll-tabs { flex-wrap: nowrap;'), hidden)
        self.assertLess(sheet.index('@media (pointer: coarse) {\n    .btn, .btn-lg'), hidden)
        self.assertNotRegex(css('finance.css'), r'\.fin-subnav \{[^}]*(?:nowrap|scrollbar)')

    def test_a_table_typed_in_markdown_has_lines(self):
        """ A meeting's agenda and minutes: the table had no lines and no room, and ran off a phone. """
        sheet = css('lnl-theme.css')
        self.assertIn('.note-body th, .note-body td { padding: .25rem .5rem; border: 1px solid var(--bs-border-color); }', sheet)
        self.assertIn('.note-body { overflow-x: auto; }', sheet)
        self.assertIn('class="note-body', read(os.path.join(TEMPLATES, 'meeting_view.html')))

    def test_small_marks_read_in_both_modes(self):
        """ A ticked Back on a pull list was Bootstrap's blue on a dark page, and finance's fold carets the faint gray. """
        self.assertIn('.lnl-pull-item.is-returned .lnl-pull-back { color: var(--bs-link-color); }', css('lnl-theme.css'))
        self.assertLess(contrast('#0d6efd', '#212529'), 4.5)  # --bs-primary, the same in both modes
        self.assertGreaterEqual(contrast('#6ea8fe', '#212529'), 4.5)  # --bs-link-color on a dark page
        sheet, theme = css('finance.css'), css('lnl-theme.css')
        for caret in ('fin-cat-caret', 'fin-line-caret'):
            self.assertRegex(sheet, r'\.%s \{[^}]*color: var\(--lnl-muted\)' % caret)
        faint = re.findall(r'--lnl-faint:\s*(#[0-9a-fA-F]{6})', theme)[0]
        self.assertLess(contrast(faint, '#ffffff'), 3)  # why not the faint gray: 3:1 is the floor for a control

    def test_boxes_in_a_table_of_lines_hold_their_words(self):
        """ "Assigned crew" was cut in the crew form, and an entry's Description was narrower than its Note. """
        self.assertIn('.lnl-lines select[name$="-tier"] { min-width: 9.5rem; }', css('lnl-theme.css'))
        sheet = css('finance.css')
        desktop = sheet[sheet.index('(min-width: 768px) and (pointer: fine) {\n    .lnl-lines > tbody > tr > td:has('):]
        desktop = desktop[:desktop.index('\n}')]  # a phone stacks the boxes, each as wide as the screen
        self.assertIn('#fin-split-table td:has(> input[name$="-description"]) { width: 22%; }', desktop)


class FilterButtonTests(SimpleTestCase):
    """The button that applies a filter says Show (DESIGN.md, "Buttons"). One that changes records may say Apply."""

    def test_no_filter_form_says_apply(self):
        found = [rel for path, rel in our_templates()
                 for form in re.findall(r'<form\b[^>]*method="get".*?</form>', read(path), re.S | re.I)
                 if re.search(r'>\s*Apply\s*</button>', form)]
        self.assertEqual(found, [])


class TemplateCommentTests(SimpleTestCase):
    """ Django ends a ``{# #}`` comment at the end of its line, and prints one that runs on. """

    def test_no_short_comment_runs_onto_another_line(self):
        # Every .html template, the emails and PDFs with them.
        found = [str(path) for path in pathlib.Path(TEMPLATES).rglob('*.*ml')
                 if any('{#' in line and '#}' not in line.split('{#')[-1] for line in read(path).splitlines())]
        self.assertEqual(found, [], 'use {% comment %} for a comment of several lines')


class FormRuleTests(SimpleTestCase):
    """ One way to lay out and send a form (docs/develop/front-end.rst, "Form pages"). """

    def test_no_form_puts_its_labels_at_the_left(self):
        found = [path for path, text in our_python() if re.search(r'\blabel_class\s*=|form-horizontal', text)]
        self.assertEqual(found, [], 'labels go above their boxes; a form in parts uses data.forms.Section')

    def test_no_form_is_in_tabs(self):
        found = [path for path, text in our_python() if re.search(r'crispy_forms\.bootstrap import[^\n]*\bTab', text)]
        self.assertEqual(found, [], 'a form in parts uses data.forms.Section, listed at its left')

    def test_one_confirmation_dialog(self):
        """ Asking first is data-confirm (lnl.js), never the browser's own confirm() popup. """
        found = [rel for path, rel in our_templates() if 'confirm(' in read(path)]
        found += [path for path, text in our_python() if re.search(r'(?<![\w.])confirm\(\s*\\?[\'"]', text)]
        found += [name for name in OWN_JS if name != 'lnl.js' and
                  re.search(r'(?<![\w.])confirm\(', read(os.path.join(STATIC_JS, name)))]
        self.assertEqual(found, [], 'use data-confirm="The question?" (docs/develop/front-end.rst)')

    def test_a_button_says_what_it_does(self):
        vague = re.compile(r"""Submit\(\s*['"]\w+['"]\s*,\s*['"](?:Submit|Update|Yes!|Enter|OK)['"]""")
        found = [path for path, text in our_python() if vague.search(text)]
        found += [rel for path, rel in our_templates() if re.search(r'>\s*(?:Submit|Update|Yes!|Enter|OK)\s*</button>', read(path))]
        self.assertEqual(found, [], 'name the button for its action: Save changes, Send, Mark as reviewed')

    def test_making_something_is_add(self):
        """ Add, not New or Create, on the button that opens the form, its title and the button that saves it. """
        made = re.compile(r"""Submit\(\s*['"]\w+['"]\s*,\s*['"](?:New|Create) |\blabel=['"](?:New|Create) (?!password)""")
        found = [path for path, text in our_python() if made.search(text)]
        found += [rel for rel, text in members_pages() if re.search(r'block page_title\s*%\}\s*(?:New|Create) ', text)]
        found += [rel for path, rel in our_templates()
                  if re.search(r'(?:</i>|class="[^"]*\bbtn\b[^"]*"[^>]*>)\s*(?:New|Create) \w+[^<]*</(?:a|button)>', read(path))]
        self.assertEqual(found, [], 'say Add')

    def test_the_main_button_comes_before_cancel(self):
        """ A form's foot is the main button, Cancel, then a quiet Delete, at the left. """
        after = re.compile(r'>\s*Cancel\s*</a>(?:(?!</div>|</form>).)*?class="btn btn-(?:primary|danger)', re.S)
        found = [rel for path, rel in our_templates() if after.search(read(path))]
        found += ['%s: %s' % (rel, value) for path, rel in our_templates() for value in class_values(read(path))
                  if 'lnl-form-actions' in value and 'text-end' in value]
        self.assertEqual(found, [])

    def test_a_table_of_lines_opens_with_its_saved_lines(self):
        """
        A formset of lines is built on data.forms.LinesInlineFormSet or LinesModelFormSet, or a class that mixes in
        SavedLinesFirst, so it opens with its saved lines and no blank ones; one only for adding lines opens with none
        (extra=0). Finance's tables keep their own blank rows (finance/forms/); the calendar notes page is a known
        exception (docs/plans/events-ui.md, follow-ups).
        """
        sources = [(path.replace(os.sep, '/'), text) for path, text in our_python()]
        lines = {'LinesInlineFormSet', 'LinesModelFormSet', 'SavedLinesFirst'}
        defined = [(name, bases) for path, text in sources for name, bases in re.findall(r'^class (\w+)\(([^)]*)\)', text, re.M)]
        grew = True
        while grew:
            grew = False
            for name, bases in defined:
                if name not in lines and lines & set(re.findall(r'\w+', bases)):
                    lines.add(name)
                    grew = True
        made = re.compile(r'(?:inline|model)formset_factory\(((?:[^()]|\([^()]*\))*)\)')
        found = [path for path, text in sources if not path.startswith('finance/') and path != 'events/views/notes.py'
                 for args in made.findall(text) if not re.search(r'\bextra=0\b', args) and (
                     re.search(r'\bformset=(\w+)', args) is None or re.search(r'\bformset=(\w+)', args).group(1) not in lines)]
        self.assertEqual(found, [], 'pass formset=LinesInlineFormSet (data.forms), or a formset that mixes in SavedLinesFirst')

    def test_a_person_is_written_one_way(self):
        """
        {{ person }} prints First "Nickname" Last (accounts.models.User.__str__). Only these keep the plain First Last
        (get_full_name): the signed-in person's own menu, the public calendar, and what goes outside the club as written
        (a bill's Workday copy, client documents, finance's reports).
        """
        plain = {'admin.nav.html', 'events_public.html', 'form_crispy_workday.html', 'finance/bill_workday_form.html',
                 'finance/billing.html', 'finance/multibill_detail.html', 'finance/report.html'}
        by_hand = re.compile(r'get_full_name|first_name\s*}}\s*{{[^}]*last_name')
        found = [rel for path, rel in our_templates() if rel not in plain and by_hand.search(read(path))]
        self.assertEqual(found, [], 'write {{ person }}, not first_name and last_name (DESIGN.md, "A person\'s name")')


class CalendarRuleTests(SimpleTestCase):
    """ One calendar piece for every calendar (docs/develop/front-end.rst, "Calendars"). """

    def test_a_calendar_is_only_built_by_the_shared_script(self):
        found = [rel for path, rel in our_templates() if 'FullCalendar.Calendar' in read(path)]
        found += [name for name in OWN_JS if name not in ('lnl-calendar.js', 'event-schedule.js') and
                  'FullCalendar.Calendar' in read(os.path.join(STATIC_JS, name))]
        self.assertEqual(found, [], 'include partials/_calendar.html, or build on lnlCalendar.options')
        with open(os.path.join(STATIC_JS, 'event-schedule.js'), encoding='utf-8') as f:
            self.assertIn('lnlCalendar.options(', f.read())

    def test_every_calendar_has_the_show_filter(self):
        calendars = {rel: read(path) for path, rel in our_templates() if "partials/_calendar.html'" in read(path)}
        self.assertTrue({'calendar.html', 'events_public.html'} <= calendars.keys(), calendars.keys())
        found = [rel for rel, text in calendars.items() if "partials/_calendar_show.html'" not in text]
        self.assertEqual(found, [], "a calendar's page puts partials/_calendar_show.html in its filter bar")

    def test_a_list_leaves_a_break_that_is_over_where_it_was(self):
        """ A phone's list moves a break that began earlier to its first day in sight. The months a page comes with
        hold the month before too, so one that ended there must be left out of the move, or it is drawn on the 1st. """
        script = read(os.path.join(STATIC_JS, 'lnl-calendar.js'))
        stretch = script[script.index('function asStretch('):script.index('var TIMED_IN_A_MONTH')]
        self.assertLess(stretch.index('if (raw.end.slice(0, 10) <= firstDay) { return raw; }'),
                        stretch.index('raw.start.slice(0, 10) < firstDay ? firstDay'))


class PageHeaderTests(SimpleTestCase):
    """ base_admin.html draws every members' page's header. A page fills in its blocks (page_title and the rest). """

    def test_no_page_takes_the_header_away(self):
        """ A page that overrides "content" loses the header: its own part of the page is the block "page". """
        found = [rel for rel, text in members_pages() if re.search(r'\{%\s*block\s+content\s*%\}', text)]
        self.assertEqual(found, [], 'put the page in {% block page %}, under the header')

    def test_no_page_draws_its_own_header(self):
        """ Nor a second title: the header's is the page's only h1. """
        found = []
        for path, rel in our_templates():
            if rel == 'base_admin.html':
                continue
            with open(path, encoding='utf-8') as f:
                for value in class_values(f.read()):
                    if re.search(r'(?<![\w-])lnl-page-(?:head|heading|title|sub|actions)(?![\w-])', value):
                        found.append('%s: %s' % (rel, value))
        found += ['%s: <h1>' % rel for rel, text in members_pages() if '<h1' in text]
        self.assertEqual(found, [], 'fill in page_title, page_sub, page_back and page_actions')

    def test_the_line_under_a_title_is_about_this_record(self):
        """ Words that are the same every time say what the page is for: they go in a paragraph on it, or nowhere. """
        subs = {rel: re.search(r'\{%\s*block page_sub\s*%\}(.*?)\{%\s*endblock', text, re.S)
                for rel, text in members_pages()}
        found = [rel for rel, sub in subs.items() if sub and sub.group(1).strip() and '{' not in sub.group(1)]
        self.assertEqual(found, [], 'page_sub is for facts; put instructions in page')
        self.assertIn('orgs.html', subs)

    def test_the_scan_sees_pages_several_steps_from_the_base(self):
        pages = dict(members_pages())
        for rel in ('events.html', 'formset_crispy_rentals.html', 'finance/ledger.html'):
            self.assertIn(rel, pages)
        self.assertNotIn('registration/login.html', pages)


class ColorTests(SimpleTestCase):
    """
    Every color on the members' pages is a token (DESIGN.md, "Colors"), written once at the top of lnl-theme.css with
    its dark-mode pair. A color written anywhere else stays the same in dark mode and drifts from the rest.
    """

    #: A hex color, or rgb() and hsl() with figures in them. Black see-through shadows are the one kind left as figures.
    WRITTEN = re.compile(r'#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])|'
                         r'(?:rgb|hsl)a?\(\s*(?!0\s*,\s*0\s*,\s*0\s*,)[\d.]', re.IGNORECASE)
    STYLESHEETS = ('local_styles.css', 'finance.css', 'centered.css', 'survey.css', 'admin.css')

    @staticmethod
    def declarations(name):
        """ (property, value) of every declaration in one of our stylesheets. """
        with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
            css = re.sub(r'/\*.*?\*/', ' ', f.read(), flags=re.S)
        for body in re.findall(r'\{([^{}]*)\}', css):
            for declaration in body.split(';'):
                if ':' in declaration:
                    prop, value = declaration.split(':', 1)
                    yield prop.strip(), value.strip()

    def test_there_is_one_yellow(self):
        """ LNL's, on the site and where a stylesheet can't reach: emails, LNL's mark and the docs. """
        yellow = re.search(r'--lnl-yellow: (#\w+);', read(os.path.join(REPO, 'static', 'css', 'lnl-theme.css'))).group(1)
        self.assertEqual(yellow, '#fff204')
        for name in ('site_tmpl/emails/email_base.html', 'site_tmpl/emails/parts/button.html', 'static/img/lnl-mark.svg',
                     'docs/_static/css/custom.css', 'DESIGN.md'):
            text = read(os.path.join(REPO, name)).lower()
            self.assertIn(yellow, text, name)
            for other in ('#ffff00', '#ffe303', 'color: yellow'):
                self.assertNotIn(other, text, name)

    def test_page_stylesheets_use_the_tokens(self):
        found = ['%s: %s: %s' % (name, prop, value) for name in self.STYLESHEETS
                 for prop, value in self.declarations(name) if self.WRITTEN.search(value)]
        self.assertEqual(found, [], 'use a --lnl-* token from lnl-theme.css, or add one there for both modes')

    def test_the_theme_writes_a_color_only_to_name_it(self):
        found = ['%s: %s' % (prop, value) for prop, value in self.declarations('lnl-theme.css')
                 if not prop.startswith('--') and self.WRITTEN.search(value)]
        self.assertEqual(found, [], 'give the color a --lnl-* name at the top of the file')

    def test_no_color_is_written_in_a_template(self):
        attribute = re.compile(r'(?:\bstyle|\bfill|\bstroke|\bbgcolor|\bcolor)\s*=\s*"([^"]*)"')
        found = []
        for path, rel in our_templates():
            if drawn_on_paper_or_in_email(rel):
                continue
            with open(path, encoding='utf-8') as f:
                found += ['%s: %s' % (rel, value) for value in attribute.findall(f.read()) if self.WRITTEN.search(value)]
        self.assertEqual(found, [], 'use var(--lnl-...) or a class')

    def test_no_color_is_written_in_our_scripts(self):
        """ A script reads a token with lnlCssVar('--lnl-...'). """
        found = []
        for name in OWN_JS:
            with open(os.path.join(STATIC_JS, name), encoding='utf-8') as f:
                for text in re.findall(r"""'([^'\n]*)'|"([^"\n]*)\"""", f.read()):
                    value = text[0] or text[1]
                    if self.WRITTEN.fullmatch(value) or re.match(r'(?:rgb|hsl)a?\(', value):
                        found.append('%s: %s' % (name, value))
        self.assertEqual(found, [])

    def test_the_rule_sees_every_way_of_writing_a_color(self):
        for text in ('#fff', '#FF8800', '1px solid #ccc', 'rgb(1, 2, 3)', 'rgba(50, 63, 75, .08)', 'hsl(20 10% 5%)'):
            self.assertTrue(self.WRITTEN.search(text), text)
        for text in ('var(--lnl-text)', 'rgba(0, 0, 0, .2)', 'rgba(var(--bs-danger-rgb), .25)', "url('#add-person')",
                     'color-mix(in srgb, var(--lnl-accent) 12%, transparent)'):
            self.assertIsNone(self.WRITTEN.search(text), text)


class RemovingARowTests(SimpleTestCase):
    """ Everything that removes a row is an X, never a box to tick. """

    @staticmethod
    def templates():
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                yield rel, f.read()

    def test_no_delete_box_is_drawn_outside_the_x(self):
        allowed = {'partials/_row_remove.html', 'finance/partials/_budget_category_row.html'}
        drawn = {rel for rel, text in self.templates() if re.search(r'\.DELETE\b', text)}
        self.assertEqual(drawn - allowed, set(), 'use {% formset_table %} or partials/_row_remove.html')

    def test_no_column_is_headed_delete(self):
        for rel, text in self.templates():
            self.assertNotRegex(text, r'<th[^>]*>\s*Del(?:ete)?\??\s*</th>', rel)

    def test_every_x_in_a_table_is_the_same_x(self):
        for rel, text in self.templates():
            for button in AN_X.findall(text):
                self.assertIn('lnl-x', button, rel)

    def test_the_x_rule_sees_every_way_of_writing_an_x(self):
        for text in ('<button class="btn btn-link text-danger">&times;</button>',
                     '<button class="btn btn-link">×</button>',
                     '<a href="#" class="text-danger">&#215;</a>',
                     '<button class="close"><span aria-hidden="true">&times;</span></button>',
                     '<button type="button">X</button>'):
            self.assertTrue(AN_X.search(text), text)
        self.assertIsNone(AN_X.search('<a href="#">xlsx</a>'))


#: British spellings someone would read. The stored names that keep them (CLAUDE.md, "American English everywhere") are
#: code: joined by _ or ., in backticks, or a quoted name on its own, which british_words leaves out.
BRITISH = re.compile(r'\b\w*(?:colour|behaviour|favour|honour|neighbour|grey|centre|licence|catalogue|cancelled|'
                     r'cancelling|labelled(?!by)|modelled|totalled|travell|judgement|acknowledgement|'
                     r'(?:normal|recogn|serial|initial|custom|categor|summar|organ|optim|real|apolog|author|minim|'
                     r'maxim|priorit|standard|visual|final|emphas)is(?:e|es|ed|ing|ation|ations|able))\w*', re.I)
#: Written the British way on purpose: what Workday writes, matched as it comes, and Django's own label for the stored
#: field cancelled_reason.
BRITISH_ON_PURPOSE = ('cost centre', 'Cancelled reason')


def british_words(text):
    """ The British spellings in some words people read, leaving out code names and what is meant to stay. """
    for phrase in BRITISH_ON_PURPOSE:
        text = text.replace(phrase, '')
    text = re.sub(r'``.*?``|`[^`\n]*`', '', text)
    found = []
    for m in BRITISH.finditer(text):
        before, after = text[m.start() - 1:m.start()], text[m.end():m.end() + 1]
        if '_' in m.group(0) or before in ('.', '-', "'", '"') or after in ('_', '(', '=', '-', "'", '"'):
            continue
        found.append(m.group(0))
    return found


class SpellingTests(SimpleTestCase):
    """ American English in everything people read (CLAUDE.md): color, gray, canceled, license, organization. """

    def test_templates_are_in_american_english(self):
        tags = re.compile(r'{%\s*comment\s*%}.*?{%\s*endcomment\s*%}|{#.*?#}|<script\b.*?</script>|<style\b.*?</style>|'
                          r'{{.*?}}|{%.*?%}', re.S)
        words = re.compile(r'\b(?:title|alt|placeholder|aria-label|data-confirm|data-confirm-button)="([^"]*)"')
        found = []
        for root, dirs, files in os.walk(TEMPLATES):
            for name in files:
                if not name.endswith(('.html', '.txt', '.tmpl')):
                    continue
                path = os.path.join(root, name)
                with open(path, encoding='utf-8') as f:
                    text = tags.sub(' ', f.read())
                read = words.findall(text) + [re.sub(r'<[^>]*>', ' ', text)]
                found += ['%s: %s' % (os.path.relpath(path, TEMPLATES), word) for part in read
                          for word in british_words(part)]
        self.assertEqual(found, [])

    def test_python_and_script_strings_are_in_american_english(self):
        import io
        import tokenize
        found = []
        for rel, _ in our_python():
            with open(os.path.join(REPO, rel), encoding='utf-8') as f:
                source = f.read()
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type == tokenize.STRING and re.search(r'\s', token.string):
                    found += ['%s: %s' % (rel, word) for word in british_words(token.string)]
        for name in OWN_JS:
            with open(os.path.join(STATIC_JS, name), encoding='utf-8') as f:
                for text in re.findall(r"""'([^'\n]*\s[^'\n]*)'|"([^"\n]*\s[^"\n]*)\"""", f.read()):
                    found += ['%s: %s' % (name, word) for word in british_words(text[0] or text[1])]
        self.assertEqual(found, [])

    def test_the_spelling_rule_sees_british_words_and_leaves_code_names(self):
        self.assertEqual(british_words('Colour mode, a grey dash, the event was cancelled. Organisation unrecognised.'),
                         ['Colour', 'grey', 'cancelled', 'Organisation', 'unrecognised'])
        self.assertEqual(british_words("event.cancelled, cancelled_reason, `link.colour`, 'cancelled', "
                                       "aria-labelledby, Cancelled reason, cost centre"), [])

