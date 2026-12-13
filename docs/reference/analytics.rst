=========
Analytics
=========

Event analytics: what LNL did, who for, what it was worth and what was hired in, read from events and their prices. It
reads the events app and finance's bulk prices (:mod:`finance.activity`), never the Workday ledger, so someone can be
given the analysis without being given the books. Nothing in ``events`` or ``finance`` imports it. The plan it is built
from is ``docs/plans/event-analytics.md``.

Who can use it
--------------

Two site-wide permissions, held by a model with no table (``analytics.Access``): ``analytics.view_analytics`` to see the
pages, and ``analytics.edit_analytics`` to classify clients, charges and rental equipment. Migration ``0002`` gave both to
every group that could read finance's books (``finance.view_subledger``), because the two reports below were finance's
until this app was made; ``fixtures/groups.json`` gives them to Officers on a new install. The Analytics area of the top
bar is in ``data/navigation.py``.

Where the code is
-----------------

======================================  =================================================================================
Module                                  What it holds
======================================  =================================================================================
:mod:`analytics.work`                   Every show in a stretch of time, priced, with who it was for (``load_work``)
:mod:`analytics.reports`                The reports, as finance's ``Report`` objects, so finance's tables draw them and
                                        ``as_csv`` writes them out
:mod:`analytics.views`                  The pages: a fiscal year or dates, and the CSV
``site_tmpl/analytics/``                The pages' templates. The tables are ``finance/partials/_report_body.html``,
                                        shared with finance's reports
:mod:`data.terms`                       WPI's terms, which the term columns and Home read
======================================  =================================================================================

The reports
-----------

======================  ======================  ==========================================
Report                  Covers                  What it answers
======================  ======================  ==========================================
Student organizations   a fiscal year, or any   The value of LNL's work for each kind of
and departments         dates                   client at full rates, service by service,
                                                and the external wear percentage
Event activity          terms or years, up to   Who the work was for, which services,
                        the year chosen         tiers and add-ons, and which clients, term
                                                over term or year over year
======================  ======================  ==========================================

Both were finance's reports until the analytics app was made. ``/db/finance/reports/work-split/`` and
``/db/finance/reports/activity/`` redirect to them, keeping the query string.

What the work was worth
~~~~~~~~~~~~~~~~~~~~~~~


*Student organizations and departments* and *Event activity* read the events
app, not the ledger. From FY27 an SGA-funded show is charged only for its
rentals and one-off charges, so the ledger sees little or nothing of it, but
it is the same work, on the same gear. These two reports price every
approved show that has run, at its own prices (frozen once it was quoted or
billed, its price list's otherwise), whether or not anybody was billed.
Events called off, events of a kind that doesn't count in stats (a test or a
placeholder), and shows still to come are left out. The
Event Production / Projection switch does not apply; films count under the
Projection service.

**Service value** is what the events app would charge for LNL's own services and
extras, after its discounts and fees: ``Event2019.lnl_services_subtotal``, and
for a 2012 event its total less one-off charges. Hired-in gear and one-off
charges are left out, because neither is LNL's work or LNL's gear. Pricing one
show through the model costs a query for every service on it, so
:mod:`finance.activity` loads every price once and works the same figures out
in memory, and :mod:`analytics.work` loads every show in a stretch of time with
what it is priced from. ``analytics.tests.test_work`` checks each show's value
against the model for every pricing path, and ``finance.tests.test_activity``
what it is charged. A show's discounts and fees are shared out across the
services and extras they apply to, rounded so that each service, each
category and each show adds up to the cent.

**Who the work was for** is the client type the rest of the app uses
(:func:`finance.models.client_type_for`): a type set on the client, else
Workday fund 810, on the event or else its client, is a student organization,
and any other fund is a department or an outside client billed at full rates.
A show with nothing to go by cannot be placed. It is listed, but left out of
the percentage below.

**The external wear percentage** is the share of the value of LNL's work (and
so of the wear on its gear) that went to clients billed at full rates:

  departments and external / (student organizations + departments and external)

It is worked out for the whole period and for each service. When some shows
cannot be placed, the report says how far they could move it, both ways.

**Terms.** WPI's terms move by a few days each year, so each one starts on a
fixed day in the break before it: C on January 1, D on March 10, E (summer) on
May 20, A on August 15 (so new student orientation is A term), and B on
October 15. *Event activity* shows every term of the chosen fiscal year and the
year before, or the chosen year and the four before it. Columns from before the
first event on file are dropped. Its last column is the change from the same
dates a year earlier, so a term half over is compared with the same half of the
year before. Each cell counts events or adds up their service value. Under
services it counts the events that used each one; under service tiers and
add-ons, how many were booked; and for hired-in gear, how many items were
hired, or what they cost.

Modules
-------

.. automodule:: analytics.work
    :members:

.. automodule:: analytics.reports
    :members:

.. automodule:: analytics.views
    :members:

.. automodule:: data.terms
    :members:
