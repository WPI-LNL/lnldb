Analytics
=========

Charts that show officers how LNL is doing, a tab for each topic. *Overview* has how many events, when, who for and
what they used, and one term against another. *Timing* has when LNL is busy and how far ahead people ask. *Clients* has who comes back and where events are. *Money* has what the work was worth and what a typical event comes to. *Crew* has the
hours worked, who stays, and crew chiefs and their reports. The plan, its decisions and the charts still to come are in
``docs/plans/event-analytics.md``.

How it works
------------

- *Analytics* (``/db/analytics/``) is its own area in the top bar, opened with ``analytics.view_analytics`` ("See
  analytics"), which the Officer group has. The permission sits on a model with no table
  (``analytics.models.Analytics``), so the app keeps nothing in the database.
- The page reads events and their prices and nothing else. It never reads the Workday ledger. Every figure comes from
  the place the rest of the site takes it: prices and client types from ``finance/activity.py``, fiscal years from
  finance, terms from ``events/terms.py``, and which events are films from ``events.models``. Nothing imports
  ``analytics``.
- A tab is a module (``overview.py``, ``timing.py``, ``clients.py``, ``money.py``, ``crew.py``) with a ``TITLE``, a ``load``, its ``CHARTS``,
  ``tiles`` and ``NOTES``, and ``selects`` for the choices at its top (none, if it has none). ``analytics/charts.py`` has what they share.
  One view (``analytics.views.page``) and one template draw them all, from ``views.TABS``.
- A tab loads every show once with ``analytics.charts.load``, which calls
  ``finance.activity.load_work`` without their bills, hired gear or one-off charges, and hands the same list to every
  chart.
- It loads only the days a chart reads (``charts.stretches``): last fiscal year and this one, the older years asked
  for, and the two terms of the second chart where those are older still. Shows older than last fiscal year are loaded
  without their prices (their ``lines`` is ``None``) unless the first chart counts service value. Split by service, or on
  *Clients*, a show is loaded with what it booked and no prices (``Work.booked``). The Projection switch is a filter on the load. A chart's CSV loads the older years only for a chart marked
  ``all_years`` in ``CHARTS``, so mark a new chart that reads ``ask.years``.
- Tests, called-off events and events still to come are left out, as in finance's reports, except where a chart shows what
  is booked. An event later today is still to come.
- Every choice is in the address (``years``, ``projection``, ``count``, ``split``, ``per``, ``term``,
  ``against``, ``fee``, ``building``,
  ``funding`` and a tab's own), so a view of the
  page can be bookmarked or sent. A choice the address gets wrong falls back to what the page opens on.

The Overview tab
----------------

- **The header** has the rental fee choice and the Event Production and Projection switch, which opens on both. *Projection* keeps the films and *Event Production* everything else.
- **The rental fee choice** has LNL's fee on hired-in gear (``Work.rental_fee``) in service value, in the tile and the
  first chart, or leaves it out (``?fee=without``). The page opens with it. Finance's reports never have it, so leave it
  out to compare the two. Only an event that was charged the fee adds one: the original discount system
  (``uses_new_discounts`` off) never did. Split by service it is a group of its own, *Rental fee*. The gear's own cost
  is never counted. With the fee, service value is close to what gross profit would be if every client were charged: crew are
  volunteers, hired-in gear is passed on at cost and supplies are overhead. Only one-off charges and LNL's own gear
  rented out are missing from it. No cost is read or subtracted.
- **Three tiles:** events, service value and clients this fiscal year so far, each with the same dates of last year
  under it. *Clients* counts clients other than LNL itself, so LNL's own events and events with no client are in the
  first two tiles and not in the third.
- **Events by term.** *Years* is how many fiscal years it covers. It opens as events, by kind, per term. *Count* is events or service value, *Split by* is the
  kind of event, the client type (outside clients apart from departments) or the service, and *Per* is the term or the fiscal year. A term is whole and in the
  fiscal year its classes start in (``finance.activity.terms_in``), so it agrees with the *Event activity*
  report. *Still to come* adds the confirmed events that haven't started (*Booked*) as a paler part of the bar, whatever
  the split, and the ones not confirmed yet if they are asked for (``finance.activity.load_coming``). Nothing else on
  the page counts them. An event on a day no term is typed in for goes in a gray *No term* column.
- **One term against another.** Events held, added up week by week. It opens on this term and the same one a year
  before; ``?term=`` and ``?against=`` take any term that has begun, and ``against=none`` draws one line. Weeks run Monday to Sunday and the week classes
  start in is week 1 (``events.terms.week_of``). The days before it are one step, *Before classes*, and the days after
  the week classes end in are one step, *After classes*. A line for a term still running
  stops at today.
- **What people book.** The events that booked each service this fiscal year, beside the same dates of last year.
- **Who we work for.** The ten clients with the most events this fiscal year. LNL's own events are left out.
- **How these figures are worked out.** The notes at the foot of the page (``NOTES`` in the tab's module): what
  service value is, in the words the reports use (``charts.SERVICE_VALUE_NOTE``), and which events
  count.

The Timing tab
--------------

``/db/analytics/timing/``. It counts events and never reads a price, so every show is loaded without one.

- **Busy weeks.** A heatmap: a row for each term, a cell for each week of it. A week a term doesn't have, or hasn't come
  to, has no cell, and one with no events is the palest.
- **When events start.** A heatmap of weekday by hour, over the years chosen. An event with ``time_unknown`` is left out.
- **How far ahead people ask.** From ``submitted_on`` to the start, in the bands of ``timing.NOTICE``. An event put in
  after it started says nothing about notice, so it is gray and apart.
- **Days with events at once.** From each event's start to its end. One ending as another starts is not at once.

The Clients tab
---------------

``/db/analytics/clients/``.

- **New and returning clients.** A client is new in the fiscal year of its first event on file, as the one billed or as a
  client on it, in any year (``clients.first_years``). LNL's own events are left out.
- **Who comes back.** A heatmap of the fifteen clients with the most events, a cell for each year. It names clients, so
  it counts only events the reader may see and says how many it left out.
- **Where events are.** The ten busiest buildings this fiscal year, beside the same dates of last year.
- **What each building books.** A heatmap of the events in each building that used each service, over the years chosen.

The Money tab
-------------

``/db/analytics/money/``. Everything on it is service value, with the rental fee or without, from prices and never
bills, so every show is loaded with its prices.

- **The header** has *Years* as well, since both charts read it.
- **Three tiles:** what this fiscal year's work so far was worth, the part charged and the part not charged, each with
  the same dates of last year under it.
- **What the work was worth.** A bar for each fiscal year. An event that isn't SGA-funded is *Charged*, and one that is
  (``is_sga_funded``) is *SGA-funded, not charged*, because its client pays only for hired-in gear and one-off charges.
  Neither of those is in the bar, so the two parts always add up to the service value on the Overview tab. It is not
  ``Work.charged``, which has the hired-in gear in it.
- **The typical event.** For each client type or kind of event (*Split by*), over the years chosen, a bar for the middle
  half of its events and a mark at the median. An event with nothing priced is left out and counted under the chart. A
  group with fewer than five priced events (``money.FEWEST``) is in the table and has no bar.

- **Gear we hire in.** What it cost each year by equipment type, or every charge by what it was for. Credits are only in
  the table.
- **Buy or rent.** What hiring each type costs in an average whole year. With a purchase price typed in for a type, also
  what buying it would save a year (the share of the hiring it would replace, less its upkeep) and how many years it takes
  to pay off.

What charges are for
--------------------

A charge is anything on an event or a bill that isn't a service or an extra: a sub-rental (``events.Rental``), a one-off
charge (``EventArbitrary``), a charge on a multi-bill (``finance.MultiBillingCharge``, counted once, in the year of the
bill's first event) and a priced line of a pull list. LNL's fee on hired-in gear is worked out and never stored.

``analytics/charges.py`` says what each was for. Nothing is saved: the rules are read whenever a page needs them, so a change
to one shows at once. In order:

1. What a person said (``ChargeChoice``), with the parts of a mixed charge (``ChargeSplit``).
2. On an event whose kind is priced by its gear, LNL's own gear rented out.
3. The first ``ChargeRule`` that matches and names a kind, else the kind marked *Charges no rule places*.
4. For a kind that is gear, the equipment type: the first rule that decides alone, else the words that match, gathered.
   Several types make it *Mixed package*, unless the others go with the first.

``ChargeKind``, ``EquipmentType`` (with its purchase price, upkeep and how much of the hiring it would replace) and
``ChargeRule`` are lists edited in the admin, seeded by migration 0005 with words any club would use. A rule that names a
real event or client is added on the site and never committed.

Only gear has an equipment type or parts. *Let the rules decide* takes back what a person said, parts and all.

*Sort the charges* on the Money tab (``/db/analytics/charges/``, ``analytics/charge_views.py``) lists the ones nobody has placed
and the mixed ones first. It takes ``analytics.edit_analytics``, which the Officer group has. Parts that don't add up save
only with a reason. A copied event keeps what a person said about its charges (``events.copying.charge_copied``).

The Crew tab
------------

``/db/analytics/crew/``. It reads hours, check-ins, crew chiefs and reports (``analytics.crew.load``), never prices, and
names nobody. Hours count on an event whose kind has ``counts_for_activity`` on, called off or not. A row with more than
72 hours beyond its event's length (``crew.SETUP_AND_STRIKE``) is a typing mistake: it is in no figure, and the first
chart says how many were left out.

- **Crew-hours by term.** By department, or how many people worked (hours or a check-in). *General* is hours under no
  department.
- **How the work is shared.** People by how many hours they worked that year, and the share the busiest ten did.
- **Who stays.** A heatmap: of the people whose first hours on file were in each year, the share who worked again in each
  year after. It follows at least six years, whatever *Years* says.
- **New people.** Who worked, and who was crew chief, for the first time on file.
- **Events with a crew chief.** Events held, of kinds that need crew, with a crew chief and without.
- **Crew chief reports.** Written and missing, by ``events.reports.duties``, the rule the Hall of Shame reads.

The Reports tab
---------------

``/db/analytics/reports/``. Tables to print or download, beside the charts. **Finance's reports say what money moved or is
owed, from the books. These say what LNL did, from events.** A new report goes by that.

======================================  ==================  ==========================================================
Report                                  Covers              What it answers
======================================  ==================  ==========================================================
Event activity                          terms or years      What LNL did more or less of
Student organizations and departments   a fiscal year, or   What the work for each side was worth, and the external
                                        any dates           wear percentage
Clients                                 3, 5 or 10 years    Every client's events and their service value each year
Charges                                 3, 5 or 10 years    Hired-in gear by type, and other charges by what they were
                                                            for
Crew                                    3, 5 or 10 years    Hours, people and crew chief reports by year and term
To check                                3, 5 or 10 years    Records that are probably wrong, with a link to each
======================================  ==================  ==========================================================

Each is a function in ``analytics/reports.py`` that returns a finance ``Report``, and a row in ``REPORTS``.
``analytics/report_views.py`` works out what was asked for and draws the page or the CSV. The first two were finance's, so
``finance.view_subledger`` still opens them. The rest take ``analytics.view_analytics``. *Clients* and *To check* name only
events and clients the reader may see.

*Yearly workbook* is the same figures as an Excel file (``analytics/workbook.py``): a sheet each for events, charges,
services and clients, and two of formulas over them, *Summary* and *Buy or rent*. Changing a client's type or a price there
changes the summaries and nothing on the site. The type is picked from a list, because the
summaries look for its exact words. Anything a person typed is written as text, so it can't run as a formula. An
event the reader can't see keeps its row, without its name or client.

What the work was worth
~~~~~~~~~~~~~~~~~~~~~~~

*Student organizations and departments* and *Event activity* read the events app, not the ledger. From FY27 an
SGA-funded show is charged only for its rentals and one-off charges, so the ledger sees little or nothing of it, but it
is the same work, on the same gear. They price every approved show that has run, at its own prices (frozen
once it was quoted or billed, its price list's otherwise), whether or not anybody was billed. Canceled and test events,
and shows still to come, are left out. The Event Production / Projection switch does not apply; films count under the
Projection service.

**Service value** is what the events app would charge for LNL's own services and
extras, after its discounts and fees: ``Event2019.lnl_services_subtotal``, and
for a 2012 event its total less one-off charges. Hired-in gear, one-off
charges and LNL's own gear rented out are left out. Pricing one
show through the model costs a query for every service on it, so
:mod:`finance.activity` loads every price once and works the same figures out
in memory; ``finance.tests.test_activity`` checks it against the model for
every pricing path. A show's discounts and fees are shared out across the
services and extras they apply to, rounded so that each service, each
category and each show adds up to the cent.

**Who the work was for** is the client type the rest of the app uses
(``models.client_type_answer``): what the client's category counts as, or with
no category, Workday fund 810, on the event or else its client, is a student
organization, and any other fund is a department or an outside client billed at
full rates. A show with none of these cannot be placed. It is listed, but left out of the
percentage below.

**The external wear percentage** is the share of the value of LNL's work (and
so of the wear on its gear) that went to clients billed at full rates:

  departments and external / (student organizations + departments and external)

It is worked out for the whole period and for each service. When some shows
cannot be placed, the report says how far they could move it, both ways.

**Terms** are WPI's own, typed in on the Secretary tab and read from
:mod:`events.terms`, as the rest of the site reads them: each counts from its
first day of classes until the next begins, so a break goes with the term
before it, A counts from the day after E-Term 2 ends (orientation) and C from
January 1. *Event activity* shows every term whose classes start in the chosen
fiscal year or the year before, or the chosen year and the four before it.
Which terms a fiscal year holds is one function, ``finance.activity.terms_in``, which the charts ask too. Columns from before the first event on file are dropped. Events on days no term
is typed in for are counted under *No term*, so none goes missing. The last
column is the change from the same term a year earlier (``terms.year_before``),
and while a term is still running, only up to the same point in it, counted
from each term's first day of classes (``terms.same_point``), so a term half
over is compared with the same part of the one before even when the two began
on different days. With that term not typed in there is no change column. By
year, the change is from the same dates a year earlier. Each cell counts events or adds up their service value. Under
services it counts the events that used each one; under service tiers and
add-ons, how many were booked; and for hired-in gear, how many items were
hired, or what they cost.

What every tab can be narrowed to
---------------------------------

*Building* and *Funding* are at the top of every tab of charts, beside the Event Production and Projection switch. All three are
filters on the load (``charts.narrowing``), so they cut the events before any chart sees them and no chart knows about
them. A building has the name it has on file, and only one with an event in it is offered.

Milestones
----------

A ``Milestone`` is a day that explains a change in the figures, such as a new price list. Every chart of terms or years
draws a dashed line on it and names it in the words under the chart (``Answer.mark``). The list is edited in the admin and
starts empty. A chart gets them by giving its ``Answer`` the first and last day of each label (``spans``).

Rules every chart keeps
-----------------------

- A chart has at most six series. The smallest are added up as *Other*.
- Purple is for films and nothing else. What can't be placed (*Not classified*, *No term*, *Nothing booked*) is gray. *Nothing booked* is left out when value is counted, since it would always be zero.
- Groups that overlap are drawn as lines, never stacked: an event that books lighting and sound is under both, so a
  stack would add up to more events than there were. Service value by service does add up, so it is stacked.
- A figure for part of a term or a year says so (*B26 so far*). The tiles and *What people book* compare it with the
  same dates of last year. The first two charts show it beside whole terms, which is why it is labeled.
- No chart names an event. The totals count every event. The chart that names clients counts only the events the
  reader may see (``events.visibility.visible_to``) and says how many it left out.
- Under each chart, *Show figures* opens a table of the same numbers and a link to them as a CSV file. A chart on a
  canvas can't be read aloud or copied, so the table is how a screen reader or a spreadsheet gets them.

Adding a chart
--------------

A chart is one function and one row in its tab's ``CHARTS`` (such as ``analytics/overview.py``). It
needs no view, template or script.

1. Write a function in the tab's module that takes the loaded shows (``finance.activity.Work`` rows) and the
   ``Ask`` (today, the years, the choices, the term) and returns an ``Answer``: the labels, a ``Series`` for each line
   or set of bars, the unit (``COUNT`` or ``MONEY``), the shape (``STACKED``, ``LINES``, ``BARS``,
   ``RANGE`` or ``HEAT``) and ``covers``, the
   few words under the chart that say what it counts.
2. Add ``Chart('its-key', 'Its title', the_function)`` to ``CHARTS``. ``wide=True`` gives it the page's whole width.
3. Write one test for its sums in ``analytics/tests/``. ``test_tabs.py`` already checks every chart on an
   empty database, on invented events and for the number of queries.

A comparison or a breakdown for the first chart is a row in ``COUNTS``, ``SPLITS`` or ``PER`` in the same file. A split
that reads which services a show booked says ``booked=True``, so the shows older than last fiscal year are loaded with
those for it; a count in ``MONEY`` gets them without being told. A chart
that offers a choice of its own gives ``Chart`` a ``selects`` function, and reads the choice from the ``Ask``.

``static/js/analytics.js`` draws any answer with Chart.js, in the site's colors in both modes. A series names its
color as one of the site's tokens (``COLORS``, ``PURPLE``, ``GRAY``), never a written color. ``GRAY`` is
``--lnl-chart-quiet``, which is darker on a dark page so that last year's bars stay behind this year's. In a chart of
lines each series also has its own shape of point, in the drawing and in the legend, so no series is told apart by
color alone, and the points of a gray column (*No term*) stand apart in gray with no line running to them.

Each chart's card has the id ``chart-<key>``, and a chart's own form sends its choices to that id, so the page comes
back at the chart that was changed and not at its top.

A new tab is a module like the others, a row in ``views.TABS``, an address and a ``Tab`` in ``data/navigation.py``. The
tests in ``analytics/tests/test_tabs.py`` then check it. A choice of its own is a ``charts.Choice``. A ``HEAT`` chart is a
heatmap: a row for each label and a column for each series, shaded in the ``--lnl-heat-*`` tokens. It is made of stacked
bars, because the site's Chart.js (2.4) has no heatmap and a newer one can't share a page with it. A ``RANGE`` chart takes its first three series as the low end, the median and the high end. A
series that isn't ``drawn`` is only in the table and the CSV.

What the tabs share
-------------------
.. automodule:: analytics.charts
    :members:
    :undoc-members:

-----

The Overview tab's charts
-------------------------
.. automodule:: analytics.overview
    :members:
    :undoc-members:

-----

The Timing tab's charts
-----------------------
.. automodule:: analytics.timing
    :members:
    :undoc-members:

-----

The Clients tab's charts
------------------------
.. automodule:: analytics.clients
    :members:
    :undoc-members:

-----

The Money tab's charts
----------------------
.. automodule:: analytics.money
    :members:
    :undoc-members:

.. automodule:: analytics.charges
    :members:
    :undoc-members:

.. automodule:: analytics.charge_views
    :members:

-----

The Crew tab's charts
---------------------
.. automodule:: analytics.crew
    :members:
    :undoc-members:

-----

Reports
-------
.. automodule:: analytics.reports
    :members:
    :undoc-members:

.. automodule:: analytics.workbook
    :members:

.. automodule:: analytics.report_views
    :members:

-----

Views
-----
.. automodule:: analytics.views
    :members:
    :undoc-members:
