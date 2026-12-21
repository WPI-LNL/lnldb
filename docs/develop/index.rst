===============
Getting Started
===============

This is the guide for working on the LNL Database (LNLDB), the club's internal website: events from request to
billing, crew, meetings, members, equipment and the club's books.

Source Code
===========

The LNLDB is open source. It runs on Python 3.12 and Django 5.2 LTS.

.. seealso::
    `LNLDB Repository on GitHub <https://github.com/WPI-LNL/lnldb>`_


Where to Start
==============

1. :doc:`architecture`: what each app holds, how a request becomes a page, and how permissions work. Read this first.
2. :doc:`contribute`: setting up, tests, dependencies, migrations and the rules for a change.
3. :doc:`front-end`: how pages look, the app shell, and light and dark mode.
4. :doc:`dev-data`: data to develop with.
5. :doc:`deploy`: what the server needs, a release, and the checks after one.
6. The reference page for the app you are changing (under Reference in the sidebar).

Questions go to `GitHub Discussions <https://github.com/WPI-LNL/lnldb/discussions>`_ or lnl-w@wpi.edu.


API
===

The LNLDB has a small public, read-only API that the club's website uses: officers, office hours, the weekly meetings,
upcoming events, website notices and the sitemap. No login is needed. See :doc:`../api/overview`.

.. seealso::
    `API Reference <https://lnl.wpi.edu/api/schema/swagger/>`_ (log in to the LNLDB first)
