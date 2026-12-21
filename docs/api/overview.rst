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

The LNL API answers standard HTTP ``GET`` requests with JSON.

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
