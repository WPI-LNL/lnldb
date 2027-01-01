=========
Front End
=========

Every page of the LNLDB runs on one set of front-end libraries, kept in the repository and served by the LNLDB itself.
Nothing is loaded from a CDN.


Libraries
=========

All of them live in ``static/vendor/``, one folder per library with its version in the name and its license beside it:

=============================  =====================================================================================
Folder                         What it is for
=============================  =====================================================================================
``bootstrap-5.3.9``            Layout, components and color modes. ``bootstrap.bundle.min.js`` includes Popper.
``bootstrap-icons-1.13.2``     Every icon: ``<i class="bi bi-NAME" aria-hidden="true"></i>``. Pages load it through
                               ``css/icons.css`` (see "Light on slow wifi").
``jquery-3.8.0``               The app's own scripts and django-ajax-selects are written for jQuery.
``jquery-ui-1.14.2``           The autocomplete boxes of django-ajax-selects (adding crew, picking an organization). Cut
                               down to Autocomplete and what it needs, 35 KB in place of 285: no date picker, dialog,
                               dragging or icon pictures.
``flatpickr-4.6.13``           The calendar and clock that open from every date and time box (``lnl.js``, "Dates and
                               times"), in the site's look.
``fullcalendar-6.1.22``        The calendars (``lnl-calendar.js``: the Calendar page, the public calendar and an
                               event's Schedule tab), loaded by those pages only; an event's details show in
                               Bootstrap's own tooltip.
=============================  =====================================================================================

``site_tmpl/partials/_vendor_assets.html`` loads all of them but FullCalendar, and every base template includes it:
``base.html`` (the members' app) and ``base_centered.html`` (the full-screen pages: the new member welcome and
wizard, maintenance, the error pages through ``base_error.html``, and the signed-out pages through
``base_account.html``). The full-screen pages include it ``with no_pickers=True``, which leaves out jQuery UI, flatpickr
and ``formset_rows.js``: they have no people picker, date box or table of lines, so don't put one on them without
taking that flag away. ``base.html`` passes the same flag for a visitor who is not signed in, and leaves out
``ajax_select`` with them: the public films page and events list have none of these either, and a visitor arrives with
nothing kept, so those files were over half of the download. A public page that gains a date box or a table of rows
has to load them again; ``data/tests/test_views.py`` fails until it does. Both take the site's own icon (the browser
tab's) from ``partials/_icons.html``.
``base_account.html`` is a card with LNL's mark, a title, a line under it and the form, for logging in, logging out, the
password reset steps and Microsoft SSO's signed-out and refused pages; give a new signed-out page its blocks rather than
a layout of its own. A page never loads its own copy of a library; ``data/tests/test_front_end.py`` fails if one does,
or if Bootstrap 3 or 4 markup comes back.

Nothing comes from the public website. Its files live under ``/assets/``, which production serves beside LNLDB from the
static site's own repository; a dev server doesn't, and LNLDB must not need it. Every icon, logo and style is in
``static/``, and the tests fail on a link to ``/assets/``.

With ``DEBUG`` on, Django shows its own debug pages for a 404 and a 500. To look at LNLDB's instead, open
``/__errors__/403/``, ``/__errors__/404/``, ``/__errors__/405/`` or ``/__errors__/500/``
(``data.views.error_preview``). Those addresses only exist while ``DEBUG`` is on. ``403_csrf.html`` has none: it is what
someone gets who sends a form they opened before signing in again in another tab.

The Markdown editor (django-easymde, ``EASYMDE_OPTIONS`` in the settings) would fetch Font Awesome from a CDN for its
toolbar. ``autoDownloadFontAwesome`` is off, and ``lnl-theme.css`` draws the toolbar's ``fa-*`` classes with Bootstrap
Icons instead. A new toolbar button needs a rule there, or it has no icon. Its *Preview* shows typed HTML as text
(``renderingConfig``), as the page does. Tab leaves the editor for the next box, and doesn't indent.
Spelling is the browser's own (``nativeSpellcheck``; EasyMDE's checker would fetch a dictionary from a CDN), and
``lnl.js`` turns a phone keyboard's corrections and capitals back on, which CodeMirror turns off for code. A box needs
nothing of its own for either: every ``EasyMDEEditor`` takes the settings.

**Markdown** goes on a page only through the ``|markdown`` filter (``{% load markdown_deux_tags %}``), and in an email
through ``letters.to_html``. Both call ``data.markdown.render``, which keeps the elements and attributes listed there and
nothing else, makes a picture from another site a link to it (and one of this site whose address is not a picture
file: ``/media/films/poster.png`` is shown, a page's address is a link), and shows a text too long or too tangled to format as it was typed. Never mark Markdown's HTML safe another way. A new extra in ``MARKDOWN_DEUX_STYLES`` that makes other HTML
needs its elements added to that list.

``500.html`` is the one exception: it is drawn while the site is failing, so it uses no variables, stands alone and
loads only static files: ``bootstrap.min.css``, ``lnl-theme.css`` and ``centered.css``. It uses the other error pages'
classes (``lnl-centered-box``: LNL's mark, the message centered, the status under it), and stays light in dark mode
because it runs no script.

Chart.js 2.4 (``static/js/Chart.bundle.min.js``) is loaded only by the pages with charts: the finance dashboard, the
survey dashboard and Analytics. All of them are drawn at once, with no opening animation (``lnlThemeCharts()``).


Light on slow wifi
==================

People open the LNLDB on a phone at a loading dock. What a page makes the browser fetch matters as much as what the
server does:

- **Scripts wait.** Every script tag has ``defer``, and a form's own scripts come from ``{{ form.media|deferred }}``
  (``{% crispy form %}`` does the same, through our copies of two of its templates in ``site_tmpl/bootstrap5/``).
  The page shows as soon as its styles are in, and the scripts run in the order they are named once it is read. The
  tests fail on a script without it. jQuery is the one exception; ``partials/_vendor_assets.html`` says why.
- **A page loads only what it uses.** A library one page needs (Chart.js, FullCalendar) goes in that page's ``extras``
  block, never in ``base.html``.
- **Icons are a small font.** ``tools/icon_font.py`` writes ``css/icons.css`` and ``fonts/icons.woff2`` with the icons
  our code names, 13 KB in place of 130. Any other icon still shows, from the whole font, which only a page with such
  an icon downloads. After using an icon for the first time, run
  ``uv run --no-project --with fonttools --with brotli python tools/icon_font.py``; the tests say when.
- **Files are kept.** ``collectstatic`` names each file after its contents (``data.storage.HashedStaticStorage``), so a
  browser never has to ask again for one it has. Always name a file with ``{% static %}`` (or finance's
  ``{% asset %}``), never by its address.
- **Pages are compressed** (``data.middleware.CompressTextMiddleware``).
- **A page is fetched as the pointer reaches its link.** ``base.html`` gives the browser a list of links it may fetch
  ahead (``<script type="speculationrules">``): the menus and tabs in the header, the way back, and a record's name in
  a list (an event, a client, a member, a meeting). On a poor connection the page is then there by the press. Chrome
  and Edge do it, and other browsers ignore the list. Only add a link that is safe to ask for unasked: never a download
  or a PDF, which would be made for nothing, and never a link whose address changes a choice the site remembers (the
  fiscal year, the partition), which would change it without a press. A page fetched ahead is a copy from before the
  press, and Chrome keeps one for minutes, so after anything is sent to be saved the browser is told to drop them
  (``data.middleware.DropFetchedAheadMiddleware``): a page that saves in place, such as the queue, is never followed
  by a tab still showing what was there before. A link a script fetches and draws itself takes ``target="_self"``,
  which the list leaves alone, so the browser does not fetch the page too (``analytics.js`` does this for the chart
  tabs).
- **Long tables are sent lean.** Wrap the rows of a long table in ``{% lean %}`` ... ``{% endlean %}`` (from
  ``finance_extras``): the template's indentation is dropped once, when the template is read, and it was three fifths
  of the ledger's page. Every report's rows are lean too (``partials/_report_tables.html``). Never wrap a ``<pre>``, a ``<textarea>`` or a script in it, where the spaces are part of the text.
- **A calendar comes with its first months.** The page holds what the feed would answer for the month it opens at and
  the one either side (``events.cal.opening``, drawn by ``partials/_calendar.html``), so its events are drawn with the
  page and not one request later.
- **A form is sent once.** After a press on Save, the same form ignores another for six seconds (``lnl.js``, "Sent
  once"), because on slow wifi a second press is the natural thing to do.

``docs/develop/deploy.rst``, "Compressing and keeping the styles and scripts", has the two settings Apache needs.


Design rules
============

``DESIGN.md`` at the top of the repository says what a page should look like and why: what each color means, the type
scale, and what not to do. Read it before changing a page. This document says which class, tag or partial draws each
piece.


Our own styles and scripts
==========================

``static/css/lnl-theme.css``
    Adjusts Bootstrap through its CSS variables rather than a Sass build. Its top holds the site's look: the color
    tokens (``--lnl-*``, once per mode, with Bootstrap's own variables pointed at them), the type scale
    (``--lnl-fs-label`` 11px, ``-caption`` 12, ``-body`` 13, ``-panel`` 14, ``-section`` 16, ``-title`` 20, ``-record``
    26 for an event's name and a full-screen page's title), buttons sized by where they sit (30px, or 24px in a table row, a list row, a card heading,
    an alert or a section head, so ``btn-sm`` and ``btn-lg`` change nothing; larger on a touch screen, see "On a touch screen"), flat
    alerts, dense tables with column names in small capitals, and quiet panels. Then LNL's navbar colors, the app
    shell, and small classes Bootstrap 5 no longer has:
    ``lnl-form-inline``, ``lnl-tick-tiles`` (a crispy field's ``wrapper_class``: its tick boxes as tiles
    to tap on a phone), ``lnl-has-error``, ``lnl-accordion``, ``lnl-icon-2x`` and ``lnl-icon-4x``.
    It also gives third-party widgets (jQuery UI, flatpickr, the Markdown editor, the calendar) their dark-mode colors.
    A box to type in or pick from has an edge of its own color, ``--lnl-field-border``, 3:1 against the page in both
    modes. A box a page draws itself takes it too; every other line is ``--lnl-border``.

``static/css/local_styles.css``, ``static/css/finance.css``, ``static/css/centered.css``
    Page styles for the app, for finance and for ``base_centered.html``. ``finance.css`` holds only what no other page
    has (the queue's rows, the burndown bars, the bulk bar); its panels, tiles, tables and tags are the shared ones.

``static/css/survey.css``
    The client's post-event survey, loaded only there (``CCSS`` is ``'survey'``).

``static/css/admin.css``
    The Django admin in the site's shapes. The admin loads neither Bootstrap nor ``lnl-theme.css``. Its colors are in
    ``site_tmpl/admin/base_site.html``, and its rem is 16px, where the site's is 14.

``static/css/icons.css``, ``static/css/print-layout.css``
    Generated, never edited by hand: the small icon font (``tools/icon_font.py``, "Light on slow wifi") and the printed
    layout (``tools/print_layout.py``, "Printing").

``static/js/analytics.js``
    Draws every chart on the Analytics tabs from its answer (:doc:`../reference/analytics`). The page loads Chart.js
    itself. A chart's box is ``lnl-chart``, the line under it ``lnl-chart-covers`` and its folded table ``lnl-figures``.
    ``lnl-chart-menus`` puts a tab's menus, and a report's, two to a line on a phone, and ``lnl-filter-line`` is the last line of the
    filters, with the partition switch. ``lnl-show-menu`` is a chart's *Show* menu, a list of boxes to tick. On the tabs of charts a menu, the partition switch
    and a tab of charts draw the new page in place, without a reload (:doc:`../reference/analytics`, "The menus"). The
    page names those tabs in ``data-lnl-chart-tabs``; any other tab (Reports) loads whole. Elsewhere a menu
    that loads the page again when it is picked from gets the focus back (``lnl.js``).
    Series take the ``--lnl-chart-*`` tokens and never ``--lnl-chart-5``, which reads as purple. ``--lnl-chart-quiet``
    is the gray for last year and for what can't be placed (``DESIGN.md``, "The two sides").

``static/js/lnl.js``
    What every page's script does, a part per heading: the color-mode switch and ``lnlThemeCharts()``, which gives
    Chart.js the mode's colors; printing; keeping the open tab in the URL; the find box; the search drop-down; the
    Columns menu; the Markdown editor; Cancel beside Save; phone numbers; pickers; dates and times; the confirmation
    dialog; a form sent once; a form's list of parts; a refused form's first error; an email preview's height; scrolling a
    row of tabs to the open one; fetching a document just made; tags' notes; tooltips and popovers. The sections below say what a page has to
    write to use each.

    It also holds the small helpers the page scripts share, set on ``window`` as soon as it runs: ``lnlMoney`` (a
    figure as the site writes it, ``$0`` for nothing and parentheses below zero, with options for an amount in cents,
    whole dollars and a fixed locale), ``lnlCents`` (an amount box's value in whole cents, without its sign),
    ``lnlClockTime`` (a time of day, "3:05 PM"), ``lnlCsrf`` (the form token, for a request sent from a script) and
    ``lnlShiftRange`` (a shift-click ticks the run of boxes in a list), beside ``lnlCssVar``. Use them rather than
    writing another copy. A script that uses them loads after ``lnl.js``, which every page's deferred scripts do. A
    form's own script (its media) may run before it, so it reads them only once the page has loaded.

Writing a script
    A new script is written in modern JavaScript: ``const`` and ``let``, not ``var``, and arrow functions. The older
    scripts use ``var`` and ``function``; one changes to the new style only when someone is working on it for another
    reason, never in a change of its own.


Color modes
============

Bootstrap 5.3 draws light or dark from the ``data-bs-theme`` attribute on ``<html>``. A short script at the top of
``_vendor_assets.html`` sets it before the page paints, from the reader's choice in ``localStorage`` (key
``lnl-theme``) or, failing that, their device. The switch is ``partials/_theme_switch.html``.

To keep a page working in both modes:

- Use Bootstrap's variables and utilities (``var(--bs-body-bg)``, ``text-body-secondary``, ``bg-body-tertiary``) instead
  of written colors such as ``#fff`` or ``#333``.
- Our own colors are the ``--lnl-*`` tokens at the top of ``lnl-theme.css``, defined once for each mode. If no token
  fits, add one there with a value for both modes. A color written anywhere else fails the tests.
- A canvas or plugin that can't read CSS can ask for a token with ``lnlCssVar('--lnl-...')``, and listen for the
  ``lnl:theme`` event, which ``lnl.js`` sends on ``document`` whenever the mode changes.


Keyboard focus
==============

``lnl-theme.css``, "Keyboard focus", draws it once for everything: a 2px line in ``--lnl-focus``, outside a control, or just
inside a tab or a row of a menu. A text box thickens its own edge. Don't write a focus rule on a page, and never
``outline: 0``.

What a script changes is said to a screen reader too: a find box's count, a calendar's new dates and redrawn charts are in
a live region (``role="status"`` or ``aria-live="polite"``), and a control that removes itself hands the focus to the next
one.


Printing
========

A printed page looks like the desktop page, in its colors:

- ``local_styles.css`` prints backgrounds and colors without the browser's "Background graphics" box, lays the page
  out about 985px wide and shrinks it to the paper (``zoom: .75``), so wide tables fit. The app's bars, page actions
  and buttons stay off the paper; ``d-print-none`` hides anything else.
- A Letter page is about 740px wide, under Bootstrap's md breakpoint, so Bootstrap alone would print the narrow layout.
  ``static/css/print-layout.css`` gives print Bootstrap's md and lg rules. It is generated: after upgrading Bootstrap,
  run ``python tools/print_layout.py``. A test fails while it is out of step.
- Our own stylesheets do the same by hand: a ``min-width`` rule for 768px or 992px is written ``@media print,
  (min-width: ...)``, and a ``max-width`` rule for narrower screens ``@media screen and (max-width: ...)``, so a printed
  table never stacks like a phone's. ``data/tests/test_front_end.py`` checks this.
- A page open in dark mode switches to light while it prints (``lnl.js``, on ``beforeprint``) and back afterwards.
- A table wider than the sheet is cut off at the sheet's edge, because a box that scrolls on screen cannot on paper. A
  column kept on one line on screen (the event list's dates) is let wrap in an ``@media print`` rule after it.


Dates, times and empty values
=============================

One way of writing each, everywhere but emails and client PDFs:

- A moment something happened (submitted, updated, a history row): ``{{ value }}`` gives ``Jun 9, 2019 · 1:00 PM``,
  from ``lnldb/formats/en/formats.py``. A date alone is ``Jun 9, 2019``. It has no day of the week, so never ``|when``.
- When something is on (events, meetings, schedules), with the day of the week: ``{{ value|when }}`` gives
  ``Sun, Jun 9, 2019 · 1:00 PM`` and ``{{ value|day }}`` gives ``Sun, Jun 9, 2019``. A span is
  ``{{ start|daterange:end }}``: ``Sun, Jun 9, 2019 · 1:00 PM – 2:00 PM``, both days in full when it runs overnight.
- In an email or a Slack message, the same without this year: ``{{ value|short_when }}`` gives ``Sun, Jun 9 · 1:00
  PM``, ``{{ value|short_day }}`` gives ``Sun, Jun 9``, and an event's span is ``event.datetime_short``. Another year
  is still written. Python code uses the functions of the same names, and ``format_range(start, end, short=True)``.
- The space before AM or PM is a non-breaking one in every format above, so a narrow cell never leaves "PM" alone on a
  line. A template that wants a time alone uses the named format (``|date:"TIME_FORMAT"``, ``{% now "DATETIME_FORMAT"
  %}``), never ``"g:i A"`` spelled out, and a test that reads a time writes the space as ``\u00a0``. These are in
  ``lnldb_tags``; Python code uses ``lnldb_tags.format_range``. Under a heading that already names the day, ``{{
  start|timerange:end }}`` gives the times alone, ``1:00 PM – 2:00 PM``, with the end's day when it is another.
- A person: ``{{ person }}``, which is ``User.__str__``: ``First "Nickname" Last``, the nickname left out when it only
  repeats their name, and ``[username]`` with no name. Lists sort by last name but print the name this way. Public
  pages, client documents, the authorized list WPI dispatch reads and names copied out to Workday use
  ``get_full_name`` (``First Last``), so a nickname stays in the club. Never build ``Last, First`` or ``first last``
  in a template.
- A person's name on a page a client can open: ``{% person_link person %}`` (``lnldb_tags``). It links to their
  profile only for someone the profile opens for, and prints the plain name otherwise. A page only officers reach
  can write the link itself.
- Nothing there: ``{{ value|or_dash }}`` gives the gray dash (``.lnl-na``).
  Only ``None`` and an empty string count; ``0`` is a value. Never print ``None``, ``N/A``, ``True`` or ``False``: a
  yes/no is ``|yesno:"Yes,No"``. For a list with nothing in it see "Nothing to list" below.
- Labels, headings, column names, tabs and buttons are in sentence case ("Internal notes", "Save changes"), keeping
  names and abbreviations as they are (LNL, PIT, SGA, Workday).


Forms
=====

Forms render through django-crispy-forms with the ``bootstrap5`` template pack (crispy-bootstrap5). Date and time fields
send the browser's own boxes (``<input type="date">`` and ``"time"``): ``helpers/widgets.py`` defines the widgets and
``data/apps.py`` makes them Django's defaults, so a new ``DateField`` or ``SplitDateTimeField`` needs nothing extra.

**Dates and times.** On a computer, the "Dates and times" part of ``lnl.js`` gives every date and time box on the page
flatpickr's calendar or clock, in place of the browser's popup, which no stylesheet can reach; ``lnl-theme.css`` dresses
it with the tokens in both modes. flatpickr hides the real box, which still holds the value the form sends, and shows
its own after it, written the site's way (*Thu, Aug 13, 2026*, *1:00 PM*) with a calendar or clock icon. A label for the
real box is moved to the shown one. Typing works: ``8/13/2026``, ``Aug 13``, ``2026-08-13``, ``7:30 pm``, ``0915``;
something that isn't a date keeps the one there was. A calendar's header is a plain title between two Bootstrap Icons
chevrons (the year can be typed over), its week starts on Monday as the Calendar tab's does, and it has *Clear* and
*Today* at its foot. Phones (a coarse pointer) and pages without JavaScript keep the browser's own boxes. Rows a table
adds after the page loads get it from
``formset:row-added``. A script that sets a date or time box's value must send ``change`` after it, or the shown box
keeps the old one; hiding, requiring or switching off the real box reaches the shown one by itself. A pair of dates
(first and last) puts ``data-not-before="<the first box's id>"`` on the last box: it can't be set before the first, and
while empty its calendar opens on the first one's month. A button with ``data-fill-dates="<first id> <last id> <first
date> <last date>"`` (ISO dates) fills both, as the bulk film form's term buttons do.

A box needed only for some choices takes ``data-shown-for``: ``"<radio name>:<value>"`` shows its field only while that
radio choice is picked, the same with a dropdown's name while the dropdown holds that value (``"kind:oneoff,rental"``
for either of two values, as a multi-bill's charge form does), ``"<tick box name>"`` only while that box is ticked, and
several, space-separated, only while all of them hold (``"showing:client gets_rights"``). The server still has to ignore or refuse it for the other choices,
as the bulk film form's name for its showings does. The field stays off the page until the script has looked and set
``data-settled``, so nothing jumps; a new script that hides fields sets it too.

**Dropdowns** are Django's own select, drawn by ``site_tmpl/django/forms/widgets/select.html``: the same markup as
Django's template, with each option written in it instead of in two more templates, so long dropdowns
draw faster. ``data/tests/test_form_templates.py`` compares it with Django's, so an upgrade that changes a select
says so. When a page repeats a form row by row, read each dropdown's choices once for the page:
``formset_table`` does it itself, and ``finance.forms.rows_and_blank`` does it for finance's own tables.

**Pickers** (django-ajax-selects' ``AutoCompleteSelectField`` and ``AutoCompleteSelectMultipleField``) look different
for one value and for several, so a person can tell which a field takes. A one-value picker (Requester, Payer) shows
the chosen name in the box, with an × to change it. A several-value picker (Clients) shows each name as a chip with its
own ×, above a box to add another. Nothing in a form says which: ``site_tmpl/ajax_select/`` replaces the library's two
widget templates (``lnl-picker-one`` and ``lnl-picker-many``, the chips before the box, and the box's words), the
"Pickers" part of ``lnl-theme.css`` draws them, and the "Pickers" part of ``lnl.js`` turns the library's trash can
into an × a keyboard can press and a screen reader names. Keep the ids in those templates as they are:
``ajax_select.js`` finds the text box, the hidden value and the list of chosen names by id. ``data.views.lookup`` answers
the box: nothing for an empty search, and otherwise whatever the lookup channel finds. The people pickers
(``accounts/lookups.py``) wait for two letters and answer with the first 30 people (``Users`` and ``Attendees`` put Active members first, the members' pickers go by last name), since one
letter matches most of the club; typing more of the name narrows it. The client pickers (``events/lookups.py``) do the
same, with the first 30 clients by name, for those with ``events.view_org``. A picker reads only ids from what a form sent
(``helpers.widgets.pickers_take_only_row_ids``, set for every picker when the site starts): anything else, which takes
a hand-altered post, counts as nothing picked. A name typed and never picked is an error that asks for a pick or an empty
box, and comes back in the box; pressing the box opens its list again. The box's words ("Type to
search", "Type to add one or more", "Add another") stand in for the library's "Enter text to search."; give a picker
its own ``help_text`` only when it says more than that, with ``show_help_text=False`` so crispy prints it once
(``data/tests/test_pickers.py`` fails on a picker without it). The
list of matches under the box is jQuery UI's menu, drawn in the "Third-party widgets" part of ``lnl-theme.css`` like
the site's other floating menus; a lookup's ``format_match`` can put the quieter part of a row (a person's groups, an
event's date) in ``<i>`` or ``text-muted``, and it is drawn in the secondary text color.


The app shell
=============

Every members' page has the same frame: a bar of **areas** (Home, Events, People, Meetings, Equipment, Projection,
Finance, Analytics), the open area's **tabs**, and, for a family of lists, a row of **views** (Upcoming, Needs a chief, Closed...).
All of it comes from one map, ``data/navigation.py``, read by the ``data.navigation.shell`` context processor and drawn
by ``site_tmpl/admin.nav.html``. To add a page to the menus, add it to the map; nothing in a template decides who sees
what.

* A link's ``perm`` must be the permission its page checks, so nobody is shown a link that refuses them.
* An area shows only if the user can open one of its tabs, and opens on the first one they can.
* The tab is found from the URL name (``names``, which may use ``*``) or else the longest matching ``paths`` prefix.
* A tab's own ``actions`` are drawn left of the area's (*Add client*, then *Add event*).
* A tab whose only view is the one the reader may see draws no row of views. Views that share a page, like the event list's statuses, are told apart by ``query``; switching view keeps the
  parameters the tab ``carry``-s (dates, projection) and drops sort and page. A list has no calendar of its own: the
  calendar is the Calendar tab's.

``data/tests/test_navigation.py`` checks that every page the old drop-down menus reached is still reachable.

``base.html`` puts the messages and the page in ``<main id="lnl-page">``, and starts every page with a link to it
(``lnl-skip``, "Skip to the page") that shows only when the keyboard reaches it, so nobody has to tab through the bars
on every page. Keep the page inside ``<main>``, and keep the link the first thing in ``<body>``.

Below 992px the areas, the search box, Color mode and the account menu fold behind the button at the bar's right. The
two menus there open from the folded menu's left edge, each as wide as its longest line and never wider than the
screen.

Page headers
------------

A record, a form or a list under a tab starts with the shared header: an optional way back, the title, one line of key
facts and the actions on the right. ``base_admin.html`` draws it, so a page never writes one.

A page that a tab or a view opens has no header on screen (``is-tab``): it starts right under the tabs, at the same
height on every tab of the site. The lit tab says its title, which is still read aloud and printed. Its buttons are in
the tab row, left of the area's, with a line between them (``lnl-tab-actions``). A page fills in the same blocks either way, and ``base_admin.html`` puts them where
they go (``{% page_buttons %}`` in ``lnldb_tags`` keeps the buttons until it knows). Home alone keeps a line, its
greeting.

The blocks, of which a page leaves out the ones it has nothing for:

======================  =============================================================================================
Block                   What goes in it
======================  =============================================================================================
``title``               The browser's title: ``page | record or area | Lens and Lights at WPI`` (the signed-out and error pages
                        end in *WPI Lens and Lights*).
``page_title``          The title, in the words of the button that opens the page (``DESIGN.md``, "Words on a page"). Left
                        out, it is the view's ``h2``. Always fill it in, on a tab's page too.
``page_back``           The way back to the page above: ``<a class="lnl-page-back" href="...">&larr; Clients</a>``.
                        An event's forms include ``partials/_back_to_event.html``.
``page_sub``            Facts about this record: its date · its place. Never what the page is for. What someone has to do or
                        know first is a short ``<p class="text-body-secondary">`` at the top of ``page``. A tab's page has none on screen. What a
                        printed list needs (its dates, its count) goes here in a ``<span class="d-none d-print-inline">``.
``page_actions``        The buttons that do something to this page, the main one first. A button for a tab or a list in
                        the menus is its ``actions`` in ``data/navigation.py`` instead, drawn before these. On a tab's
                        page they are all gray when the area has a button, which is the gold one (``DESIGN.md``,
                        "Layout"), and each has an icon, because where the tabs don't fit beside them the buttons keep
                        only their icons. More than two there go in one menu, as Balances' *Record* does.
``page_top``            What comes before the header: a warning.
``page_head_class``     A class for the header, for the rare page that needs one. ``is-greeting`` is Home's.
``area_bar``            What narrows the lists and reports of an area, joined to its tab row: finance's fiscal year and side, and the filters every analytics tab has. A
                        form or a record it doesn't narrow leaves it empty.
``page``                Everything under the header.
======================  =============================================================================================

A new page is this, plus an entry in ``data/navigation.py``::

    {% extends 'base_admin.html' %}
    {% load lnldb_tags %}

    {% block title %}Cables | Equipment | Lens and Lights at WPI{% endblock %}
    {% block page_title %}Cables{% endblock %}
    {% block page_actions %}<a class="btn btn-primary" href="..."><i class="bi bi-plus-lg" aria-hidden="true"></i> Add cable</a>{% endblock %}

    {% block page %}
        <div class="lnl-table-wrap">
            <table class="table table-hover lnl-table">...</table>
        </div>
    {% endblock %}

A finance page extends ``finance/base_finance.html`` instead and fills in the same blocks. Don't override ``content``:
that takes the header away, and the tests fail on it.

Shared pieces
-------------

Use these rather than a page's own version. A template never carries a ``<style>`` block or a ``style=""`` for
something a class can say; the exceptions are a table column's width and what a script shows or hides.

- **Panels:** Bootstrap's ``card``, ``card-header`` and ``card-body``, which the theme draws flat. Its title is an
  ``h2.card-title``, so a screen reader finds it. The header is a row, so a second thing in it goes to the right: a link, a button, or a quiet note of class ``lnl-card-note``.
- **Tables:** ``table`` (add ``table-hover lnl-table`` for a list of records, inside a ``lnl-table-wrap`` that scrolls
  sideways on a narrow screen). Column names go in a ``<thead>``, which draws them in small capitals on a quiet band; no
  cell borders. Every ``th`` has a ``scope``: ``col`` in a ``thead``, ``row`` at the start of a row. A column of figures has the class ``lnl-num`` on its heading and its cells, which sets it at the right.
  A long list of people or records that is read by scanning (members, clients, meetings, projectionists, *My events*)
  adds ``table-sm`` for tighter rows; every other table keeps the normal height. A
  table of labels and values (one ``th`` then ``td`` per row) is ``table lnl-facts-table``: quiet labels in a steady
  column.
- **Striped rows:** every second row of every ``table`` is lightly tinted, and so are the row lists (``lnl-rows``,
  ``lnl-tally``, ``list-group``), but a list of links (``lnl-links``) has only its lines. Stripes need no class, so don't add Bootstrap's ``table-striped``. The
  tint is ``--lnl-row-alt`` in ``lnl-theme.css``, and ``--lnl-row-hover`` is the row under the pointer. Both are
  see-through, so a row with a color of its own keeps it. Give a heading, total or divider row in a ``tbody``
  ``lnl-row-apart``, so it is not counted, and a second row about the same record ``lnl-row-detail``, so the two share
  a tint.
- **Stat tiles:** ``lnl-stats`` holding ``lnl-stat``\ s, each an ``lnl-stat-label``, an ``lnl-stat-value`` (add
  ``is-text`` when it holds words) and an optional ``lnl-stat-sub``. Inside a panel they draw themselves smaller.
- **Row lists:** a ``ul.lnl-rows`` of ``lnl-row``\ s, for things to act on rather than compare. Each has an optional
  ``lnl-row-when`` (``lnl-day`` over ``lnl-date``), an ``lnl-row-main`` holding the ``lnl-row-title`` link and a quiet
  ``lnl-row-meta`` line, and at the right an ``lnl-row-tag`` or ``lnl-row-actions``.
- **Nothing to list:** ``<p class="lnl-empty-state">``, a dashed box, when a whole page or list is empty, and
  ``<p class="lnl-empty">``, one quiet line, when a section is. Either stands in place of the table or the ``ul``, never
  inside it, and only says so (*No files yet.*).
- **Sections:** ``<section class="lnl-section">`` around each, which has the space between them, so no ``mt-4``, ``mb-4``
  or ``<hr>``. It starts with an ``lnl-section-head`` holding an ``h2.lnl-section-title`` and, at the right, a link or
  compact button. An explanation under the title is ``lnl-section-note``, the link to the rest at the right is
  ``lnl-section-more``, and a heading inside a section is an ``h3.lnl-subsection-title``.
- **Notices:** ``alert alert-warning``, ``alert-danger`` or ``alert-info`` with ``role="status"``, or ``role="alert"`` when
  it can't wait. Which color is in ``DESIGN.md``, "Notices". Django's messages are drawn the same way by ``base.html``,
  so a view never needs its own.
- **Home's role block:** ``section.lnl-role``, a box holding an officer position's own sections, headed with the
  position title as a small-capitals ``p.lnl-role-title``. Only Home uses it.
- **Tags:** ``lnl-tag`` (``-danger``, ``-warn``, ``-ok``, ``-info``) and the event status ``lnl-status``; same shape.
  A tag's note goes in its ``title`` and needs nothing else: ``lnl.js`` ("A tag's note") opens it as a tooltip under
  the pointer, on a tap and on the keyboard's focus, for a tag a script adds later too. The notes in one table share
  one Tab stop, as do those outside a table, and the arrow keys go from one to the next. A tag that is a link or a
  button, or is inside one, keeps its plain ``title``.
  The status takes its tone from ``events.progress.next_step``: ``-attention``, ``-waiting``, ``-done``, or ``-off`` for
  an event called off (canceled or declined), hollow and dashed with the slashed circle. A list that prints an event's
  status puts ``{{ event|off_mark }}`` before it (``{% load status_marks %}``). It adds the word *Canceled* too for a
  canceled event whose costs are billed, since that one's status says where its bill is. The calendars draw one called
  off as a dashed outline struck through (``.cal-status-canceled``, ``.cal-status-declined``).
- **Event Production and Projection:** blue and purple, with the same marks everywhere (``DESIGN.md``, "The two sides").
  The switch is a ``btn-group lnl-partition`` whose chosen button has ``active is-event`` or ``active is-projection``;
  the event list and the Calendar page include ``partials/_projection_filter.html``. A Projection row has the class
  ``lnl-row-projection``, on a ``tr``, an ``lnl-row`` or a block, which draws a thin purple bar at its left. A lone tag
  is ``lnl-tag lnl-tag-projection``. For a list of events, ``{% load projection_marks %}`` finds the films, which are
  projection, in one query, or none if the events came with their ``kind``::

      {% projection_rows events as films %}
      {% for event in events %}
          <tr class="{{ event|projection_class:films }}">
              <td>{{ event.event_name }}{{ event|projection_word:films }}</td>

  ``projection_word`` adds the word *Projection* for screen readers. Rows can also be crew chief records, hours,
  reports, dicts with an ``event``, or finance's billing items. A multi-bill is marked when every event on it is a film.
  Colors: ``--lnl-production``, ``--lnl-projection``
  (with ``-bg`` and ``-border``; Event Production's tints are the accent's, ``--lnl-accent-soft`` and ``-border``) and ``--lnl-on-partition`` for words on the solid color. A calendar event gets
  ``cal-projection`` from ``events/cal.py``.
- **Buttons:** gold (``btn-primary``, from the ``--lnl-main`` tokens) for the one main action of a group, ``btn-outline-primary`` (a soft blue, from the
  ``--lnl-edit`` tokens) for changing what is on the page, as on the event page, ``btn-outline-secondary`` for any other
  (the theme gives it a soft gray fill, from the ``--lnl-button-*`` tokens, so it isn't an empty outline),
  ``btn-link`` for quiet ones, ``btn-link text-danger`` for removing, ``btn-outline-danger`` (a red tint) for a step
  that turns something down (*Decline*, *I can't make it*), on the page that finishes it too, and solid ``btn-danger``
  only on the last step of canceling an event, deleting or removing. In a crispy layout those are ``DeclineSubmit`` and
  ``DangerSubmit``, and a second, gray way to save is ``SecondarySubmit`` (``data.forms``), because crispy's ``Submit``
  adds ``btn-primary`` to whatever class it is given. No green or amber buttons. Size comes from where a button sits, so no ``btn-sm`` or ``btn-lg``.
- **A form's foot:** ``FormActions`` in a crispy layout, and ``<div class="lnl-form-actions">`` in one written by hand:
  the main button, then Cancel (``btn btn-outline-secondary``), then a quiet Delete. Never ``text-end`` or a float. Its
  gaps come with it.
- **Tables of lines:** a formset is drawn with ``{% formset_table formset add_label="Add a rental" name="Name"
  cost="Cost" %}`` (``lnldb_tags``), which names the fields to draw and their headings. Each row ends in an X that
  removes it, and a button under the table adds one; never draw a ``DELETE`` box to tick. Django still needs that box
  ticked, so it is in the row, hidden, and the X drives it. A saved row stays on screen, struck through, until the form
  is saved, and its X becomes an undo. A row that was never saved goes at once. A table whose rows need their own markup
  (finance's) includes ``partials/_row_remove.html`` and ``partials/_row_add.html`` itself. ``static/js/formset_rows.js``
  runs both, and sends ``formset:row-added`` with the new row in ``event.detail.row``. A saved line drawn as
  a list item rather than a table row (the services page) takes the same X: ``data-saved`` on the item, its box in
  ``lnl-row-flag``. An X anywhere else is class
  ``lnl-x``. Each control is drawn by ``lnldb_tags.line_cell`` in Bootstrap's look for its kind, at a table row's
  size, named by its column for screen readers and red when it has an error; a yes or no is a switch, and several boxes
  to tick fold into one line that says what is ticked (*3 of 7*, or a field's own ``none_text`` and ``all_text``) and
  opens a Bootstrap dropdown of them (``lnl-choices``), drawn like the Columns menu. Its Popper strategy is ``fixed``, so
  the menu escapes the table's scrolling box and never resizes the table. A file already kept is a link above the box
  for a new one, with a *Remove* tick when the field may be empty (``lnl-file-kept``), never Django's "Currently: ...
  Clear ... Change:", which prints where the file is stored. Every form draws it that way, through
  ``lnldb_tags.file_box``: a table of lines here, and a crispy form through ``site_tmpl/bootstrap5/layout/field_file.html``,
  which stands in for crispy's own. The link is named as the file was uploaded: the row's ``file_name`` when the model
  keeps one beside a random stored name, else the stored name without its folders. The
  table (``lnl-lines``) has no stripes, since its boxes already mark each row. On a phone, and on a touch
  screen under 992px wide, each row stacks: every box under its column's name (the cell's ``data-label``), the X at the row's top right. A formset of saved lines uses
  ``data.forms.LinesInlineFormSet`` or ``LinesModelFormSet`` (or mixes in ``SavedLinesFirst``), so it opens with its
  saved lines and no blank ones, or one blank line when nothing is saved. A page of them has Cancel beside Save.
- **List filters:** a ``form.lnl-filters`` straight after the page header, each filter an ``lnl-filter`` holding a
  ``label`` and its box (a date range is one filter: ``From`` box ``to`` box). Labels are small capitals and there is no
  box around them. A choice of two or three is a ``btn-group`` of ``btn-outline-secondary`` links named by an
  ``lnl-filter-label``, the chosen one ``active`` with ``aria-current="true"``. Straight after the header, the header's line moves under the filters, so they are part of it;
  anywhere else they are a plain row.
- **An event's schedule:** ``events.views.event_page.schedule_by_day`` gives the event page its parts day by day (the list a
  phone and a printout show) and the blocks, days and hours of its hour-by-hour grid, which
  ``static/js/event-schedule.js`` draws with FullCalendar in the Schedule tab the first time it is shown. It fetches
  FullCalendar and ``lnl-calendar.js`` then too (their addresses are in the grid's ``data-lnl-scripts``), so the event
  page's other tabs and a phone, which shows the list, never download them. Times go to FullCalendar as local times
  with no zone, as the calendar feeds send them.
- **Asking first:** ``data-confirm="Delete this note?"`` on a button, a link or a form opens the one confirmation dialog
  (``lnl.js``), never the browser's ``confirm()``, which ``data/tests/test_front_end.py`` refuses. Its button names the
  action, from ``data-confirm-button`` or the words on what was pressed (*Remove* for a row's ×), and is red with
  ``data-confirm-danger`` (a removal); Cancel has the focus. ``data-confirm-post`` on a link to a plain delete page
  sends the POST once confirmed; without JavaScript the link opens that page, which stays. A delete page that says more
  than the question (a bill's ISD warning, a training session's count of people) stays the only step.
- **Count pills:** ``lnl-count`` beside a heading or a tab's name.
- **A record's tabs:** ``nav nav-tabs lnl-scroll-tabs``, then the ``tab-content`` straight after it, which gives every
  tab the same space at its top and between its sections. Start each tab with an ``lnl-section-head``, its Edit button
  at the right, unless the tab is only panels of facts. Never float a button: it lands on the tab line.
- **Groups in a table:** a row ``lnl-row-apart lnl-row-group`` with one ``th`` across it names the rows under it.
- **Labels and values in a panel:** an ``lnl-facts-table`` straight inside the ``card``, with no ``card-body``.
- **Calendars:** every calendar drawn from a feed is one piece, ``static/js/lnl-calendar.js``. Its page puts
  ``partials/_calendar_show.html`` (the Show filter, the one control: a chip per kind, and the Events chip's menu, one
  list of tick boxes: with ``has_stages=True`` the stages in their colors, then occurrences and *Only ones that need a
  chief*, ``partition=True`` for the switch and ``events_note`` for what the chip says it is narrowed to; each ``Chip``
  says its ``place``) in a
  ``div.lnl-filters`` straight after the header;
  ``{% include 'partials/_calendar.html' with feed=... %}`` where the calendar goes, which loads FullCalendar and draws
  the box and, when the view passes ``calendar_key`` (``events.cal.color_key``), the key under it (the members'
  calendar passes none: its Events menu is the key); and, for a *Subscribe* button, a ``#calInfoModal`` dialog in the
  modals block, which only the Calendar page has (it gives the feed's address). The view gives the page
  ``calendar_show`` from ``events.cal.chips(request, which)``, where ``which`` names an entry of ``events.cal.CALENDARS``
  (the kinds that calendar offers and the ones on at first), and its feed reads ``cal.shown(request, which)``: a new
  calendar adds an entry there, and passes ``opening`` (``cal.opening(request, which)``) so the page comes with its first
  months. The script asks the feed for whole months with every chip's kind in ``?show=`` and keeps
  them, so the Show filter, the side and the views never wait on the server; a feed must send every kind asked for and
  the marks the script narrows by (``kind``, and ``projection``, ``stage`` and ``needsChief`` on events and parts). A
  calendar that isn't drawn from a feed (the Schedule tab) builds on ``lnlCalendar.options``, so every calendar has the
  same week, button words and clock. ``data/tests/test_front_end.py``
  fails on a calendar built any other way, and on a page with a calendar and no Show filter. Each entry is drawn as
  its kind: a ``cal-kind-*`` class from the feed, the status colors as ``--cal-color`` (``lnl-theme.css``), and the
  kind's icon in ``ICONS`` in ``lnl-calendar.js``, which also puts it in the Show chip's sample. A new kind is an entry
  in ``cal.KINDS``, a ``cal_kind`` on what goes on the calendar, a class, and an icon if it isn't an event.

``data/tests/test_front_end.py`` fails on what a scan can catch:

- ``PageHeaderTests``: a page that overrides ``content``, writes its own header, has a second ``h1``, or has the same
  words under its title for every record.
- ``ColorTests``: a color written in a template, a script or a page's stylesheet, or in ``lnl-theme.css`` anywhere but
  as a token.
- ``DesignRuleTests``: a size class (``btn-sm``, ``form-control-sm``), a green or amber button, a Bootstrap badge instead
  of a tag, Projection's purple written anywhere but ``lnl-theme.css``, a Projection row filled with color,
  ``table-striped``, ``text-muted`` and other Bootstrap names for what the theme has, a margin or an ``<hr>`` between
  sections, a stacked table's cell with no ``data-label`` or ``data-col``, a ``th`` with no ``scope`` (finance's are let
  off), a ``<style>`` block or a ``style=""`` in a page template, a font size in points or pixels, and a literal
  ``None``, ``True``, ``False`` or ``N/A`` in a table cell.
- ``FormRuleTests``: labels at the left of a form's boxes, a form in tabs, the browser's ``confirm()``, a button that
  only says *Submit*, *New* or *Create* where it should say *Add*, Cancel before the main button, a table of lines that
  opens with blank rows, and a person's name built by hand.
- ``CalendarRuleTests``: a calendar not drawn by ``lnl-calendar.js``, or a page with one and no Show filter.
- ``RemovingARowTests``: a ``DELETE`` box drawn outside the shared X.
- ``LinkRuleTests``: a link to a new tab without ``rel="noopener"``.
- ``SpellingTests``: British spelling in a template, or in the words Python and the scripts show.
- ``FrontEndTests``: Bootstrap 3 or 4 markup, a library loaded from a CDN, a link to ``/assets/``, a static file that
  doesn't exist, a script without ``defer``, an icon missing from the small font, a print layout out of step with
  Bootstrap, and a stylesheet comment that isn't closed.
- ``FilterButtonTests``: a filter form whose button says *Apply*.
- ``TemplateCommentTests``: a ``{# #}`` comment that runs onto a second line.
- ``ShellTests`` (it opens pages): the skip link or the one ``<main>`` going missing, and ``lnl-theme.css`` losing a
  rule that a phone, a thumb, a printout or a dark page depends on.

A scan can't see everything. It won't notice a new list of events with no Projection bar, or a shadow on a panel.

Lists that can be long carry a find box: ``<input data-lnl-find="#table-id">`` hides the rows that don't match as you
type (``static/js/lnl.js``), and ``data-lnl-find-none="#id"`` names the hidden *No matches.* line to show when none do.
Without JavaScript every row stays on screen. A list in pages asks the server instead, so
it looks through every page: ``partials/_find_form.html`` sends ``?q=``, and the view narrows its rows by it
(``data.search.text_matches``).

The event list
--------------

``/db/events/`` is the one event list. ``?status=`` picks the list (``upcoming``, ``needs-chief``, ``expected``,
``requested``, ``accepted``, ``confirmed``, ``open``, ``pending-review``, ``closed``, ``gear-out``, ``called-off``,
``all``, ``never-settled``; each is defined in ``events/lists.py``), ``?from=`` and
``?to=`` narrow the dates, ``?view=calendar`` opens the Calendar page with that list, ``?projection=`` picks a side
(``show`` for All, ``hide`` for Event Production, ``only`` for Projection), and ``?sort=`` sorts. The old addresses
(``/db/events/incoming/2026-01-01/`` and the rest) redirect to the matching view. Build a link with
``events.lists.events_url(status, **filters)``. With no dates chosen, *Expected*, *Requested*, *Accepted* and
*Confirmed* go back a year, *Needs a chief* starts today, and every other list shows all it holds.

The table sorts by clicking a column name (again to reverse). Its Columns menu (``data-lnl-columns`` in
``static/js/lnl.js``) hides columns per list, remembered in the browser; a view lists the columns that start hidden in
``context['hidden_cols']``. A heading that holds more than its name (the ledger's sort arrow) gives the name in
``data-col-name``, and each line of the menu carries its column in ``data-lnl-column``, so a page can leave one out
(the ledger hides Payee on a phone, in the table and in the menu). A page includes
``partials/_columns_early.html`` straight after the menu and before the table: it hides the columns as the table is
drawn, where ``lnl.js`` can only do it once the whole page is in, which on slow wifi made the table jump.

Tables on a phone
-----------------

A table wider than the phone scrolls inside its ``lnl-table-wrap`` (or ``table-responsive``), and the page stays still.
For a list of events or the like, add ``lnl-stack-table``: below 768px wide each row becomes a stack of labeled lines,
so nothing scrolls sideways. Every cell then says what it is:

- ``data-label="Location"`` draws that name in front of the value.
- ``data-col="event_name"`` is the row's title and has no label. In an event list its link is bold on every screen;
  ``data-col="title"`` is the same title line for any other list and leaves the desktop look alone.
  It comes first on the card even when the row opens with a ``data-label="Date"`` cell.
- ``data-col="note"`` is a line of prose under the title, with no label.
- ``data-col="actions"`` holds the row's buttons, on a line of their own; they wrap onto as many lines as they need.
  Add ``lnl-stack-side-actions`` to the table to keep them at the row's right instead, one above the other, for a short
  list worked from a phone (the lockbox's key rings).
- ``data-col="tick"`` is a row's tick box, which sits at the card's top right beside the title. A table whose
  "tick every" box is in its heading row needs a second one above the table for phones (``d-md-none``), since the
  heading row is hidden: Billing's Paid and No bill needed tabs have one.
- ``data-col="spacer"`` is a cell that only fills a column on a desktop, and is left out when stacked.
- ``lnl-clamp-phone`` on a cell shows three lines of a long value (a multi-bill's events) when stacked.

Bulk add films' second step has a card of its own on a phone (``lnl-weeks``): the week's Saturday, the film's box and the
seven days in one line, each tick box under its day's name.

Stacked, amounts and buttons start at the left like every other value. Most lists use it: events, films, card access,
trainings, radios, and finance's billing, balances and reports. A grid, like the projectionists by PIT, reads better
scrolled. Give it ``lnl-pin-first``, so its names stay on screen while it scrolls. A table that scrolls keeps its first
column (or the one after a column of tick boxes) at least 9rem wide on a phone, and the boxes of a formset laid out as a
table 7.5rem, so nothing is squeezed to a word per line.

On a touch screen
-----------------

The last part of ``lnl-theme.css``, "Touch screens", applies wherever the pointer is a finger (``pointer: coarse``: a
phone or a tablet, whatever its width). A page needs to do nothing for it as long as it uses the shared pieces:

- A button on its own is 44px tall, and one in the tab row, a table or list row, a card heading, an alert or a section
  head 38px. The top bar's
  menu button and the way home beside it are 44px, and an area action that is only its icon is as wide as it is tall.
- Boxes to type in are 44px tall and their text 16px, because an iPhone zooms the page in on anything smaller.
- Tick boxes, switches, tabs, menu lines, the names a picker finds and the calendar's chips grow the same way. The words of a tick box tick it.
  A tick with no words on screen, in the corner of a stacked table's card (``td[data-col="tick"]``), is 38px itself.
  Every page number in a pager is as wide as it is tall, and a row of tabs that scrolls hides its bar.
- A link keeps its look and answers further out, in a notice (``alert``) too. ``padding`` above and below an inline
  link moves nothing around it. One that stands alone (the only link in its cell, a row's or a heading's title, a card's
  note, the footer) is 38px, and a table row that holds one is as tall. One among words, or one of several in a cell, is
  34px, or it would answer for the line above it.
- A plain list whose lines are only links (files, people) takes ``lnl-tap-list``, which spreads them out here and does
  nothing for a mouse.

A mouse keeps the dense sizes. To make a new control easy to tap, add it to the list for its kind there rather than
making it larger on the page. A box with no label of its own on screen (a date and time pair, a table's column) still
needs a name for a screen reader; ``lnl.js`` gives a date or time box its column's or field's name.

The rest of the phone layout
----------------------------

Below 576px wide (Bootstrap's ``sm``) the shell and the shared pieces change only where a phone needs it; a desktop
screen is untouched.

- An area's actions in the tab row (the same on every tab) keep only their icons, with the name for screen readers and as a tooltip, so the tabs
  stay readable. Give every area action an ``icon`` in ``data/navigation.py``.
- On a touch screen a tab or view row hides its scrollbar and fades at its right edge, and ``lnl.js`` scrolls it to the
  open tab, clear of the fade. A record's tabs (``lnl-scroll-tabs``), search's kinds of result (``lnl-scopes``) and
  finance's billing stages scroll on one line the same way.
- A page header's actions start at the left, under the title. A card header wraps, so a long title keeps its line.
- The event lists fold their filters behind a Filters button below 768px, which says how many are set ("Filters · 2",
  ``filters_on`` from ``events.views.list``). The form sits in a Bootstrap collapse with
  ``lnl-filters-fold`` and ``d-md-block``, so from 768px up it is the usual open bar joined to the header.
- The open menu lines up on the brand's left edge, with search, color mode and the account menu below a rule.
- Finance's queue puts a line's amount and tags first and its payee and memo on a line of their own, and every box takes
  the full width.

Form pages
----------

A page that is only a form needs no template of its own. The view renders ``form_crispy.html`` with the ``form`` and its
title as ``msg``, facts for under the title as ``sub``, what to do as ``intro`` (a paragraph above the form), and
``helper`` when the layout isn't the form's own (a formset). No form is in tabs: a form in parts
lays them out with ``data.forms.Section('Title', 'field', ...)`` in its crispy layout, and ``form_crispy.html`` then
lists them at the left (``lnldb_tags.form_sections``, ``partials/_form_nav.html``), as the client form does. The
Confirm step and a 2012 event's edit form, which add an event's services after the form, extend
``form_crispy_tabs.html``, which does the same and names its button in ``form_save``. Tabs are for reading a record
(the event page), the list at the left for editing one.

``lnl-form-page`` around a page that is one form keeps it to 64rem, so it stays readable. ``form_crispy.html`` and
``mycrispy.html`` have it already. A section's heading straight before one stops at the same width, so its buttons end
where the table does; with anything between them, put ``lnl-form-page`` around the whole section. A form with its parts listed at the left takes ``lnl-form-with-nav`` instead, and a
table of lines takes the full width.

A form sent back includes ``partials/_form_refused.html`` at its top, the red summary; the comment in it says what to pass.
For a form in parts, ``lnldb_tags.what_to_fix(form_sections(form))`` gives the view the parts with something wrong and how
many boxes to fix.
A crispy field turns red and shows its error by itself. One drawn by hand needs ``lnl-has-error`` on the box's parent, and its errors in an
``invalid-feedback d-block`` whose ``id`` is ``{{ field.auto_id }}_error``, which is where Django points a screen reader.

A refused form that opens with nothing wrong on screen scrolls to its first error by itself (``lnl.js``, "A form sent
back"), without moving the focus. A red notice (``alert-danger``) on screen is enough to keep the page at its top. An
error in a closed tab or fold is passed over, so open that part when the form comes back.

A long form is one page in sections instead (``lnl-form-section``, an ``h2.lnl-section-title`` each), as on the meeting
form (``meeting_form.html``) and the event form (``event_form.html``). Both use two pieces any long form can:

- ``lnl-form-with-nav`` around a ``nav.lnl-form-nav`` and the form: from 992px up, the list of sections stays at the
  left, each link a ``data-section`` naming its section's id, with an ``lnl-tag-danger`` saying how many boxes need
  fixing. ``partials/_form_nav.html`` draws it, and ``lnl.js`` ("Forms in parts") marks the one on screen with
  ``aria-current``.
- ``details.lnl-fold``, a section folded under one line (``lnl-fold-sum``) with *Change* and *Hide*
  (``lnl-fold-show``, ``lnl-fold-hide``). Give it ``open`` when something in it has an error.

``lnl-form-actions lnl-form-actions-sticky`` keeps Save and Cancel at the foot of the screen, under a line. Every form in
parts has it.

A box for a phone number takes ``data-lnl-phone``: ``lnl.js`` tidies a US number to "(508) 555-0100" when the person
leaves the box, and leaves anything else, such as an extension, as typed. People and clients do the same when they
are saved (``data/phones.py``), so a number typed in the admin or with no JavaScript is tidied too.

Leaving a form
--------------

Every form page offers a way out without saving: ``partials/_form_cancel.html`` draws a Cancel link, and ``lnl.js``
moves it beside the form's Save button (a Delete that posts elsewhere with ``formaction`` stays last). It goes to the
``back_url`` the view puts in the context, else the page of the record being edited, else the list the open tab shows
(``lnldb_tags.form_back``). ``back_tab`` in the context ("crew") makes it that tab of the record's page. The shared form pages above include it already. ``form_crispy.html`` also puts the same
place above the title as its way back (``form_back_link``), named by the view's ``back_label``, else the record, else
the tab, else a list in the tab's row of views (Keys). A view whose way back is none of these, such as one record of a
list, gives a ``back_label``. A delete page (``form_delete_cbv.html``) asks its question as the title ("Delete this
meeting?") and has a red Delete with Cancel beside it; for a record with no page of its own the view gives it ``back_url``
and ``back_label``.

Pages of a long list
--------------------

Every paginated list ends with the same pager: ``{% load lnldb_tags %}{% pager page %}`` with a Django ``Page``. It draws
previous and next, the first and last pages, the pages around this one, and a "Go to page __ of N" box, and keeps the
rest of the querystring (search, sort, filters) on every link (``site_tmpl/partials/_pager.html``). It draws nothing
for a list that fits on one page. A page with more than one such list gives each pager its own ``param``, and ``at`` with
the id of its section, as *My events* does.

Search
------

``data/search.py`` is the search engine; ``data.views.search`` draws the results page (``/db/search?q=&in=``) and
``data.views.search_quick`` answers the top bar's drop-down as JSON, both for those with
``data.search``. Each kind of record (pages, events, people,
clients, meetings, CC reports) is a ``Kind`` with its own permission check, the words it is found by, its long text and
its filters. Names and titles are matched word by word in memory with RapidFuzz, allowing one typo from four letters and
two from seven (numbers and short words must be exact). Reading and splitting every name is most of a search's time,
so each kind's names are kept in the process for 30 seconds for the person searching (``kept_rows``), and the top bar's
next searches while they type only score them. A save or delete in the same process empties the store; a change made
by another process or by ``update`` shows up in the names when they are next read. The results about to be shown are read from the database each time
(``Kind.load``), through the kind's ``visible(user)``, so a new kind with records only some people may see gives its
``objects(pks, user)`` the same rule. Only the first ten different words typed count, and only the
part of an email address before its @. Long text is matched exactly by the database, and a record is found when each word
is in its names or its text: each kind lists it in ``text_fields(user)`` as ``(lookup, label, tab)``, and leaves out what
that person's page would hide (closed minutes need ``meetings.view_mtg_closed``, an event's internal notes and reason
for canceling need ``events.event_view_sensitive``, a client's notes need ``events.view_org_notes``, CC reports need
``events.view_event_reports``). A record found in its long text shows a short excerpt with the words marked, says which
part it was found in, and links to that tab (``#closed``, ``#reports``). To make more text searchable, add it to the
kind's ``text_fields`` with the same permission its page checks. Close matches are shown only for a kind where no
name or title matched exactly. The "Go to" pages come from ``data.navigation.destinations``, the same map and permissions as the menus; add
other words people use for a page to ``data.navigation.SYNONYMS``.


Upgrading a library
===================

1. Download the release and put it in a new folder under ``static/vendor/``, named with the new version, with its
   license file.
2. Change the paths in ``site_tmpl/partials/_vendor_assets.html`` (and, for Bootstrap, in ``500.html``; for
   FullCalendar, in ``partials/_calendar.html`` and ``partials/_event_tab_schedule.html``, the grid's
   ``data-lnl-scripts``), and any version named in ``data/tests/test_front_end.py`` and
   ``data/tests/test_schedule.py``.
3. Read the library's migration notes. For Bootstrap, check ``lnl-theme.css`` against any renamed CSS variables and run
   ``python tools/print_layout.py``. For Bootstrap Icons, run ``tools/icon_font.py`` as in "Light on slow wifi". For
   jQuery UI, tick only Autocomplete in its download builder, which adds what Autocomplete needs.
4. Run the full test suite, then open the pages that use the library in both color modes.
5. Delete the old folder.

**Before upgrading jQuery**, download the matching jQuery Migrate and load it in ``_vendor_assets.html`` straight after
jQuery. It logs a ``JQMIGRATE`` warning in the browser console whenever code uses a jQuery feature that the new version
removes or deprecates. Open the pages, fix what it reports, then take it out again. (The move to Bootstrap 5 did this
for jQuery 3.8: no page logs a warning.)
