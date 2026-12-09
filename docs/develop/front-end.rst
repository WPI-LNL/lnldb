=========
Front End
=========

Every page of the LNLDB runs on one set of front-end libraries, kept in the repository and served by the LNLDB itself.
Nothing is loaded from a CDN.


Libraries
=========

All of them live in ``static/vendor/``, one folder per library with its version in the name and its licence beside it:

=============================  =====================================================================================
Folder                         What it is for
=============================  =====================================================================================
``bootstrap-5.3.9``            Layout, components and colour modes. ``bootstrap.bundle.min.js`` includes Popper.
``bootstrap-icons-1.13.2``     Every icon: ``<i class="bi bi-NAME" aria-hidden="true"></i>``.
``jquery-3.8.0``               The app's own scripts and django-ajax-selects are written for jQuery.
``jquery-ui-1.14.2``           The autocomplete boxes of django-ajax-selects (adding crew, picking an organization).
=============================  =====================================================================================

``site_tmpl/partials/_vendor_assets.html`` loads them, in that order, and every base template includes it:
``base.html`` (the members' app), ``base_static.html`` and ``base_error.html`` (the public pages) and
``base_centered.html`` (the full-screen onboarding, account and support screens). A page never loads its own copy of a
library; ``data/tests/test_front_end.py`` fails if one does, or if Bootstrap 3 or 4 markup comes back.

``500.html`` is the one exception: Django renders it with no context while the site is failing, so it stands alone and
loads only ``bootstrap.min.css``.

Chart.js 2.4 (``static/js/Chart.bundle.min.js``) is loaded by ``base.html`` for the finance dashboard.


Our own styles and scripts
==========================

``static/css/lnl-theme.css``
    Adjusts Bootstrap through its CSS variables rather than a Sass build. It keeps the app's 14px text, LNL's navbar
    colours, and small classes Bootstrap 5 no longer has: ``lnl-form-inline``, ``lnl-check``, ``lnl-has-error``,
    ``lnl-accordion`` and ``lnl-icon-2x`` to ``lnl-icon-7x``. It also gives third-party widgets (jQuery UI, the Markdown
    editor, the calendar) their dark-mode colours.

``static/css/local_styles.css``, ``static/css/finance.css``, ``static/css/centered.css``
    Page styles for the app, for finance and for ``base_centered.html``.

``static/js/lnl.js``
    The colour-mode switch, keeping the open tab in the URL, tooltips and popovers, and ``lnlThemeCharts()``, which
    gives Chart.js the mode's colours.


Colour modes
============

Bootstrap 5.3 draws light or dark from the ``data-bs-theme`` attribute on ``<html>``. A short script at the top of
``_vendor_assets.html`` sets it before the page paints, from the reader's choice in ``localStorage`` (key
``lnl-theme``) or, failing that, their device. The switch is ``partials/_theme_switch.html``.

To keep a page working in both modes:

- Use Bootstrap's variables and utilities (``var(--bs-body-bg)``, ``text-body-secondary``, ``bg-body-tertiary``) instead
  of written colours such as ``#fff`` or ``#333``.
- Finance's colours are ``--fin-*`` variables at the top of ``finance.css``, defined once for each mode.
- A canvas or plugin that can't read CSS can listen for the ``lnl:theme`` event, which ``lnl.js`` sends on ``document``
  whenever the mode changes.
- The public pages pass ``public=True`` to ``_vendor_assets.html`` and always stay light.


Forms
=====

Forms render through django-crispy-forms with the ``bootstrap5`` template pack (crispy-bootstrap5). Date and time fields
are the browser's own pickers: ``helpers/widgets.py`` defines the widgets and ``data/apps.py`` makes them Django's
defaults, so a new ``DateField`` or ``SplitDateTimeField`` needs nothing extra.


Upgrading a library
===================

1. Download the release and put it in a new folder under ``static/vendor/``, named with the new version, with its
   licence file.
2. Change the paths in ``site_tmpl/partials/_vendor_assets.html`` (and, for Bootstrap, in ``500.html`` and
   ``site_tmpl/mdm/app_list.html``), and the version named in ``data/tests/test_front_end.py``.
3. Read the library's migration notes. For Bootstrap, check ``lnl-theme.css`` against any renamed CSS variables.
4. Run the full test suite, then open the pages that use the library in both colour modes.
5. Delete the old folder.

**Before upgrading jQuery**, download the matching jQuery Migrate and load it in ``_vendor_assets.html`` straight after
jQuery. It logs a ``JQMIGRATE`` warning in the browser console whenever code uses a jQuery feature that the new version
removes or deprecates. Open the pages, fix what it reports, then take it out again. (The move to Bootstrap 5 did this
for jQuery 3.8: no page logs a warning.)
