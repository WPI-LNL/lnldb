"""Small rules of the shared scripts (``static/js/lnl.js``) that no other test reads. They were tried in a real browser;
these only notice when the line that keeps the rule goes."""
from pathlib import Path

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase


class QuickSearchKeysTests(SimpleTestCase):
    def test_up_from_the_box_goes_to_the_last_line(self):
        """Nothing is marked yet then (-1), and one less than that would skip "See all results"."""
        script = Path(finders.find('js/lnl.js')).read_text(encoding='utf8')
        self.assertIn('Math.max(active, 0) - 1', script)


class KeyboardTests(SimpleTestCase):
    script = Path(finders.find('js/lnl.js')).read_text(encoding='utf8')

    def test_tab_leaves_the_markdown_editor(self):
        """The editor's own Tab types a tab, and then nobody on a keyboard gets out to Save."""
        self.assertIn("{Tab: false, 'Shift-Tab': false}", self.script)
        self.assertIn("window.jQuery(function () { document.querySelectorAll('textarea.easymde-box').forEach(openEditor); });",
                      self.script)

    def test_cancel_goes_beside_a_red_button_when_it_is_the_only_one(self):
        self.assertIn('var last = buttons[buttons.length - 1] || all[all.length - 1];', self.script)


class PickerScriptTests(SimpleTestCase):
    script = Path(finders.find('js/lnl.js')).read_text(encoding='utf8')

    def test_picking_a_name_already_there_empties_the_box(self):
        """The library leaves the typed words then, and the server refuses words that were never picked."""
        self.assertRegex(self.script, r"'autocompleteselect', '\.lnl-picker-many input\[type=text\]', function \(\) \{ this\.value = '';")

    def test_a_refused_box_opens_its_list_again(self):
        self.assertRegex(self.script, r"'focus', '\.lnl-picker input\[type=text\]\[aria-invalid=true\]'")


class FormSentBackTests(SimpleTestCase):
    script = Path(finders.find('js/lnl.js')).read_text(encoding='utf8')

    def test_it_scrolls_to_the_first_error_and_leaves_the_focus(self):
        """Not on a page opened at a place in it, nor with an error or a red notice on screen already."""
        part = self.script[self.script.index('function showFirstError'):self.script.index("An email's preview --")]
        self.assertIn('if (window.location.hash) { return; }', part)
        self.assertIn('errors.length && !errors.concat(notices).some(onScreen)', part)
        self.assertIn("errors[0].scrollIntoView({block: 'center', behavior: 'instant'})", part)
        self.assertNotIn('.focus(', part)
        self.assertIn('showFirstError();', self.script[self.script.index('---- On load'):])
