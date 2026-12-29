=========
LNLDB API
=========

The LNL API is a simple, public, read-only REST API that the club's website uses to read from the LNL Database
(LNLDB): officers, office hours, the weekly meetings, upcoming events, website notifications and the sitemap. No
authentication is needed. Office hours are those of the officers on exec now, for the term whose classes are on, or
between terms the next one. The weekly meetings are for the same term, unless ``?term=C27`` asks for another.

-----

Getting Started
---------------

The LNL API answers standard HTTP ``GET`` requests with JSON. Each endpoint is one address under ``/api/v1/``, with no
slash at its end: ``officers``, ``office-hours``, ``meetings``, ``events``, ``notifications`` and ``sitemap``. What
narrows an answer goes in the query string, as in ``/api/v1/office-hours?day=3``.

- ``200`` comes with a list of rows, even when there is only one. ``/api/v1/events`` gives at most 200, the first by
  id: narrow it by name, place or time for the rest.
- ``204`` means nothing was found, and has no body. ``/api/v1/officers`` answers ``404`` instead.
- ``400`` means a value could not be read, such as a time that isn't one or an id too big to be one.
  ``/api/v1/notifications`` also answers ``400`` with no ``page_id``, and ``404`` unless ``project_id`` is ``LNL``.
- Every answer carries an ``ETag`` and ``Cache-Control: no-cache``, so a browser asks each time and nothing it shows is
  old. A caller that sends the ``ETag`` back in ``If-None-Match``, which a browser does by itself, gets
  ``304 Not Modified`` with no body while a ``200`` or ``204`` answer is the same.

.. note::
    Browsers block requests from another site's pages (CORS) unless the server allows them. To call the API from
    JavaScript on a site other than lnl.wpi.edu, contact lnl-w@wpi.edu.

-----

API Reference
-------------

Each endpoint, what it can be asked for and what it answers. Only this page needs a login: any LNLDB account will do.

.. raw:: html

    <a class="btn btn-primary" href="https://lnl.wpi.edu/api/schema/swagger/">View Reference</a>
    <br><br>
