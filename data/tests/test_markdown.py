"""``data/markdown.py``: what people's Markdown may put on a page, and when it is shown as typed."""
import html5lib
from django.conf import settings
from django.contrib.staticfiles import finders
from django.template import Context, Template
from django.test import SimpleTestCase

from data.markdown import render

STYLES = ('default', 'notes', 'email')

NOTES = """# Agenda

We **must** *really* ~~never~~ `test` [the plan](https://lnl.wpi.edu/plan "Plan"), says @pat about @12.

- Lighting
    - Six fixtures
- Sound

| Item | Cost |
|:-----|-----:|
| Rope | 12 |

> Quoted

![Plot](/media/films/plot.png)

1. First
"""


def attributes(html):
    """Every attribute of every element in some HTML."""
    return {name for element in html5lib.parseFragment(html).iter() for name in element.attrib}


class MarkdownTests(SimpleTestCase):
    def test_formatting_is_kept(self):
        html = render(NOTES)
        for piece in ('<h4>Agenda</h4>', '<strong>must</strong>', '<em>really</em>', '<s>never</s>', '<code>test</code>',
                      '<a href="https://lnl.wpi.edu/plan" title="Plan">the plan</a>',
                      '<a href="/db/members/pat/detail/">@pat</a>', '<a href="/db/events/view/12/">@12</a>',
                      '<th style="text-align: left;">Item</th>', '<td style="text-align: right;">12</td>', '<blockquote>',
                      '<img src="/media/films/plot.png" alt="Plot" />', '<ol>'):
            self.assertIn(piece, html)
        self.assertIn('<ol start="3">', render('3. Third\n4. Fourth'))
        for fenced in ('```\nx = 1 < 2\n```', '```python\nx = 1 < 2\n```'):
            self.assertEqual('<pre><code>x = 1 &lt; 2\n</code></pre>', render(fenced).strip())
        self.assertInHTML('<ul><li>Lighting<ul><li>Six fixtures</li></ul></li><li>Sound</li></ul>', html)

    def test_only_our_own_attributes_are_kept(self):
        for typed in ('![x](y\\"class=big//)', '[![x](y" class=big z=")](x)', 'http://a\\"class=big'):
            for style in STYLES:
                self.assertLessEqual(attributes(render(typed, style)), {'src', 'alt', 'href', 'title'}, (typed, style))

    def test_links_go_only_to_pages_and_addresses(self):
        for style in STYLES:
            html = render('[a](javascript:b) ![c](data:text/plain,d) [e](tel:5550100)', style)
            self.assertNotIn('javascript:', html)
            self.assertNotIn('data:', html)
            self.assertIn('href="tel:5550100"', html)

    def test_a_list_can_have_check_boxes_and_typed_inputs_stay_text(self):
        page = render('- [x] Cables\n- [ ] Gaff')
        self.assertEqual(page.count('<input'), 2)
        self.assertEqual((page.count('type="checkbox"'), page.count('disabled'), page.count('checked')), (2, 2, 1))
        self.assertNotIn('<input', render('<input name="password">'))

    def test_a_picture_from_another_site_is_a_link(self):
        for style in STYLES:
            for src in ('https://a.example/b.png', '//a.example/b.png', '/\\\\a.example/b.png'):
                html = render('![Plot](%s)' % src, style)
                self.assertNotIn('<img', html)
                self.assertIn('>Plot</a>', html)
            html = render('[![Plot](https://a.example/b.png)](/db/)', style)
            self.assertIn('<a href="/db/">Plot</a>', html)
            for host in settings.ALLOWED_HOSTS[1:]:
                self.assertNotIn('<img', render('![Plot](https://%s/b.png)' % host, style))
            self.assertIn('<img', render('![Plot](https://%s/b.png)' % settings.ALLOWED_HOSTS[0], style))

    def test_only_a_picture_file_of_this_site_is_shown_as_a_picture(self):
        for style in STYLES:
            for src in ('/media/films/poster.png', '/assets/img/crew.JPG', 'https://%s/media/a.webp' % settings.ALLOWED_HOSTS[0],
                        '/media/films/caf%C3%A9.png'):
                self.assertIn('<img src="%s"' % src, render('![Poster](%s)' % src, style))
            for src in ('/db/events/', '/db/events/?projection=only', '/db/finance/?fy=2019&x=.png', '/made-up/page/', 'poster',
                        '/db/events/%3Fx=.png', '/db/events/%23.png', '/media/films/poster.png?x=1'):
                html = render('![Poster](%s)' % src, style)
                self.assertNotIn('<img', html)
                self.assertIn('>Poster</a>', html)

    def test_an_address_that_cannot_be_read_is_not_a_picture(self):
        for style in STYLES:
            for src in ('/%2F[x.png', '/%2F%5Bx.png', '%2F%2F%5Bx.png', '/%2F%E2%84%80.png'):
                html = render('![Poster](%s)' % src, style)
                self.assertNotIn('<img', html)
                self.assertIn('Poster', html)

    def test_typed_html_is_shown_as_text(self):
        for style in STYLES:
            self.assertIn('&lt;b&gt;hi&lt;/b&gt;', render('<b>hi</b>', style))

    def test_long_minutes_are_still_formatted(self):
        minutes = NOTES + '\n\nWe went over *every* item, and [the list](/db/) is up to date.' * 250
        self.assertGreater(len(minutes), 16000)
        self.assertIn('<h4>', render(minutes))
        self.assertIn('<h4>', render(NOTES + '\n\nWe went over every item, one after the other.' * 800))
        table = '\n\n| Item | Cost | Note |\n|------|-----:|------|\n' + '| Rope | 12 | For the grid over the stage |\n' * 300
        self.assertEqual(render(NOTES + table).count('<table>'), 2)

    def test_text_it_cannot_format_is_shown_as_typed(self):
        for typed in ('>' * 1500, '[' * 5000, '`' * 5000, '@a ' * 5000, 'word ' * 20000, '|.' * 7500, '~~' * 10000):
            html = render('<b> *hi*\n\n' + typed)
            self.assertIn('<p>&lt;b&gt; *hi*</p>', html)
            self.assertIn(typed.strip()[:3].replace('>', '&gt;'), html)
            self.assertNotIn('<blockquote>', html)

    def test_templates_use_it(self):
        html = Template('{% load markdown_deux_tags %}{{ text|markdown }}').render(Context({'text': '![x](y.png\\"class=big//)'}))
        self.assertEqual(attributes(html), {'src', 'alt'})
        self.assertEqual(render(None), '')


class EditorTests(SimpleTestCase):
    def test_the_preview_shows_typed_html_as_text(self):
        """``sanitize`` is an option of the marked inside EasyMDE. If this fails after an upgrade, the preview needs
        another way to clean what it draws (``EASYMDE_OPTIONS``)."""
        from easymde.widgets import EasyMDEEditor
        self.assertIs(settings.EASYMDE_OPTIONS['renderingConfig']['markedOptions']['sanitize'], True)
        self.assertIs(settings.EASYMDE_OPTIONS['previewImagesInEditor'], False)
        self.assertIn('sanitize', EasyMDEEditor().render('text', '', {}))
        with open(finders.find('easymde/easymde.min.js'), encoding='utf-8') as script:
            self.assertRegex(script.read(), r'options\.sanitize')
