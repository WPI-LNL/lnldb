"""
Guards for the front end: every page runs on Bootstrap 5, Bootstrap Icons and one copy of
jQuery, all loaded by ``site_tmpl/partials/_vendor_assets.html``.

These scan the source rather than render pages, so they catch a Bootstrap 3 class pasted into
a template nobody happens to open in a test.
"""
import os
import re

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase
from django.views.defaults import server_error

TEMPLATES = str(settings.TEMPLATES[0]['DIRS'][0])
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATIC_JS = os.path.join(REPO, 'static', 'js')

#: Not lnldb's pages: emails and PDFs carry their own inline styles, and admin/ overrides
#: Django admin's templates.
SKIP_DIRS = {'emails', 'pdf_templates', 'admin'}
#: Our own scripts; the vendored libraries in static/js are left alone.
OWN_JS = ('budget.js', 'charts.js', 'encumbrance.js', 'fr_lines.js', 'ledger.js', 'lnl.js', 'po_review.js',
          'queue.js', 'refresh-event-pricelist.js', 'routing.js', 'row_remove.js', 'split.js')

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
CLASS_ATTR = re.compile(r'\bclass="([^"]*)"')
OLD_DATA = re.compile(r'\bdata-(?:toggle|dismiss|parent|ride|slide)=')
CDN = re.compile(r'(?:bootstrapcdn|code\.jquery\.com|ajax\.googleapis\.com/ajax/libs/jquery|'
                 r'use\.fontawesome\.com|semantic-ui)')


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
        for app in settings.INSTALLED_APPS:
            folder = os.path.join(REPO, app.split('.')[0])
            if not os.path.isdir(folder):
                continue
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if d not in ('migrations', 'tests', '__pycache__')]
                for name in files:
                    if not name.endswith('.py') or name.startswith('test'):
                        continue
                    with open(os.path.join(root, name), encoding='utf-8') as f:
                        # Comments can quote old markup; only code counts.
                        text = '\n'.join(line for line in f.read().splitlines() if not line.lstrip().startswith('#'))
                    for value in python_classes.findall(text):
                        for match in OLD_CLASSES.finditer(re.sub(r'\{[%{].*?[%}]\}', ' ', value)):
                            found.append('%s: %s' % (os.path.relpath(os.path.join(root, name), REPO), match.group(1)))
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

    def test_no_semantic_ui_form_layouts(self):
        """ Forms lay themselves out with crispy's FormHelper; django-semanticui-forms is gone. """
        found = []
        for app in settings.INSTALLED_APPS:
            path = os.path.join(REPO, app.split('.')[0], 'forms.py')
            if os.path.isfile(path):
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                if re.search(r'\(\s*"(?:Field|Text|Two Fields)",|_no_label|_field_class|ui dividing header', text):
                    found.append(path)
        self.assertEqual(found, [])

    def test_every_base_template_uses_the_shared_include(self):
        for name in ('base.html', 'base_static.html', 'base_error.html', 'base_centered.html'):
            with open(os.path.join(TEMPLATES, name), encoding='utf-8') as f:
                self.assertIn("partials/_vendor_assets.html", f.read(), name)

    def test_500_page_stands_alone(self):
        """ Django renders 500.html with no context when the site has failed: it must need nothing. """
        response = server_error(RequestFactory().get('/'))
        self.assertEqual(response.status_code, 500)
        html = response.content.decode()
        self.assertIn("I don't know what went wrong!", html)
        self.assertIn('vendor/bootstrap-5.3.9/css/bootstrap.min.css', html)
        self.assertNotIn('<script', html)

    def test_our_stylesheets_have_no_stray_comment_text(self):
        """ A comment that closes without opening turns the text before it into a selector, and the browser drops
        the rule that follows it without a word. """
        found = []
        for name in ('lnl-theme.css', 'local_styles.css', 'finance.css', 'centered.css', 'survey.css', 'public.css'):
            with open(os.path.join(REPO, 'static', 'css', name), encoding='utf-8') as f:
                body = re.sub(r'/\*.*?\*/', ' ', f.read(), flags=re.S)
            if '*/' in body or '/*' in body:
                found.append(name)
        self.assertEqual(found, [])

    def test_table_rows_use_bootstrap_5_colours(self):
        """ <tr class="warning"> coloured a row in Bootstrap 3; Bootstrap 5 needs table-warning. """
        row = re.compile(r'''<(?:tr|td|th)\b[^>]*\bclass=["']([^"']*)["']''')
        token = re.compile(r'(?<![\w-])(?:warning|info|success|danger|active)(?![\w-])')
        found = []
        for path, rel in our_templates():
            with open(path, encoding='utf-8') as f:
                for value in row.findall(f.read()):
                    if token.search(re.sub(r'\{[%{].*?[%}]\}', ' ', value)):
                        found.append('%s: %s' % (rel, value))
        self.assertEqual(found, [])
