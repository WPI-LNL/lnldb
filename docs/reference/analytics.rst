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
:mod:`analytics.models`                 The charge lists, the rules, each line's classification and splits, the
                                        events left out, and the milestones on the charts
:mod:`analytics.classify`               What a charge line is: the rules read in order, and keeping stored rows in step
:mod:`analytics.facts`                  Every event in a span of years with its figures, and every charge line
:mod:`analytics.metrics`                One function per report, from the facts to a finance ``Report``
:mod:`analytics.demand`                 The Demand page's reports
:mod:`analytics.crew`                   The Crew page: hours, check-ins, crew chiefs, reports, trainings and PIT
                                        levels, loaded once for the years
:mod:`analytics.quality`                The "to check" list
:mod:`analytics.editing`                The pages where people classify, and leaving an event out
:mod:`analytics.forms`                  Their forms
``analytics/templatetags/``             The Analytics box on the event page
:mod:`analytics.spreadsheet`            The workbook
``tools/checks/check_analytics.py``     The check against figures someone already trusts
:mod:`analytics.signals`                Classifying a line when it is saved, and keeping a person's choices on a copy
``analytics/management/commands/``      ``classify_charges``, ``load_analytics_choices`` and ``export_event_analytics``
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

The pages, each with its CSV download, all under ``analytics.view_analytics``:

======================  ===========================================================================================
Page                    What it shows
======================  ===========================================================================================
Trends (``/``)          The headline year by year (events held and booked, called off, SGA-funded, full price,
                        pass-through, LNL work, charged, covered by SGA, average, and the same stretch of each
                        year, with the money as lines), client types, events by term, full price per event,
                        service mix, fall and spring, billing status and the top clients
Demand                  How far ahead events were asked for and the share at short notice, new and returning
                        clients, what became of requests, the last year's calendar, weekday by hour, the most
                        events running at once, buildings and what they book, films by term, and the survey
Crew                    Crew-hours and people who worked by term, how the work is shared, who stays, the pipeline
                        (first hours, first time as crew chief, trainings), crew chiefs and their reports, hours with a
                        check-in, and projection hours and PIT levels
People                  A view of the Crew tab: everyone who worked in the years, one row each, with hours, events,
                        times as crew chief, reports, meetings, trainings, first year, last day worked, and the last
                        year against the one before. Names link to profiles; the Secretary dashboard is linked for
                        those who can change membership
Rentals                 Hired-in gear by equipment type and year, every charge kind by year, vendors, buy or rent,
                        LNL's gear rented out, extras, and the biggest hired-in lines
Events                  Every event in the years, counted or not and why, filtered by client type, service,
                        billing status, stage and whether it counts
Charges                 Every charge line, with its kind, type, vendor, splits and who decided
======================  ===========================================================================================

The controls are in the address, so a view can be bookmarked: ``from`` and ``to`` (fiscal years, default the last
three, this one included), ``cutoff`` (the day of each year the same stretch runs to, default today's),
``not_confirmed=1`` and ``lnl_own=0``, and the filters every page shares: ``kind`` (an event kind), ``building``,
``sga=yes`` or ``no``, and ``program`` (offered once there are programs). The filters are applied once, where the page
builds its facts (``Options.matches``), so every table, chart, CSV, To check and the workbook hold the same events; the
crew figures keep only rows about those events (``Options.keeps``); a multi-bill's own charges count when the bill's
earliest event matches. The page's title, its printout, its notes and the workbook's Read me say which filters are on.
A person's firsts (first hours, first time as crew chief) and who stays are about the person over every year on file,
so the filters don't change them. A year still running is labelled "so far". Every table is a finance ``Report``
drawn by ``finance/partials/_report_body.html``; a section can name a chart (``Section.chart``) that
``static/js/analytics.js`` draws above its table from ``metrics.chart_data``, and a row of an event with projection
carries the purple bar (``Row.projection``). A section can also carry a line to read first (``Section.note``), be folded
under its heading (``Section.folded``, opened again for printing) or have a find box over a long table
(``Section.find``, the site's ``data-lnl-find``); none of the three reaches the CSV.

**The change column** is the last year less the one before it, once the last year has ended. While it runs, a part year
less a whole one would mislead, so a table gives the change only on its same-stretch rows, headed *Change, same
stretch*, and a table with no such rows (Rentals') has no change column until the year ends. The headline tiles say the
same stretch under the year's figure for the same reason. Each same-stretch row sits under the figure it is a stretch
of.

On Trends, client types and service mix have a table a year: the latest year comes first, open, with the chart of every
year above it, and the earlier years are folded under their headings.

**Events by term** (``metrics.terms``) has a row for every term that overlaps the years and has started or has events
booked, by client type, with the same term a year earlier. The change is given only for a term that has ended and that
the years don't cut short (the summer term crosses the start of a fiscal year). **Full price per event**
(``metrics.price_spread``) gives the median and quartiles for each client type and each event kind, over every year
asked for.

**Charts.** ``metrics.chart_data`` gives one chart for each section that names one: bars or lines, labels, series, how
to write the figures and the milestones on it. ``static/js/analytics.js`` draws them all the same way. A **milestone**
(``analytics.Milestone``, edited in the admin and seeded with nothing) is drawn as a dashed line on every chart whose
columns are years or terms (``metrics.MARKED_CHARTS``), placed as far through its column as its day is, and the line
under the chart names it, so a reader without the chart has it too. A series' colour comes from what it is, never its
place (``metrics.chart``): ``'tone': 'none'`` is grey (not classified, entered after it started), ``'soft'`` is the
series before it, lighter (booked after held), ``'projection'`` is purple, and an ``ordered`` chart (how far ahead)
draws its series as steps of one blue. A share kept at the foot of a table of counts is a row with
``Row(kind=Column.PERCENT)``, which draws its figures as percentages in the table's figure columns.

Demand
~~~~~~

:mod:`analytics.demand` reads the same facts. **Lead time** is from the day a request was recorded
(``submitted_on``) to the event's start. An event recorded after it started has none and is counted as *entered
after*: events from the old system carry the day they were imported, so their lead time means nothing, and no date is
written in code to say so. Short notice is under 14 days. **A new client** is one whose first counted event on file,
as payer or as a client in any year, is in that year (``first_years``, two queries). **What became of requests**
counts every event of a kind that counts, called off or not, and splits the cancelled ones by who called them off
(``StatusChange.called_off_by``), which the status log asks only from when it was added. **The calendar** is the last
year asked for, a row a week, stopping at today or the last event booked while the year runs. **Most at once** runs
each event from its start to its end, leaving out events whose times aren't known. **Films** split events with
projection into movies shown (the kind whose ``purpose`` is ``movie``) and projection at other events. **The survey**
averages every rating answer on the year's events (``events.surveys.ratings``), Poor 0 to Excellent 4.

A grid is a **heat table** (``Section(heat=True)`` in finance's report pieces): each figure gets a class
``lnl-heat-1`` to ``lnl-heat-5`` by its share of the largest, the stripes are off, and ``Column(shaded=False)`` keeps a
column of totals out of the shading. The CSV is the same as any table's.

Crew
~~~~

:func:`analytics.crew.load` reads everything the Crew page needs for the years in a fixed number of queries
(``analytics.tests.test_crew`` holds it to that). **Hours count** on an event whose kind has ``counts_for_activity``,
called off or not, and **someone worked** in a term or year when they have hours or a check-in on such an event.
**An impossible row**, more hours than the event lasted plus three days (``SETUP_AND_STRIKE``, 72 hours), is left out
of every figure, the page warns how many, and To check lists each with a link to the event's hours. A day or two of
building before a show is ordinary, so the margin only catches what nobody could have worked, such as a year typed
into the hours box. **Who stays** follows each year's newcomers (first hours on file in that year) into later years.
**Who owes a report** is ``events.reports.duties``, the Hall of Shame's rule, for events in the years; the days to
write one run from the event's end to when the report was first saved. **Check-in** counts the hours whose person
checked in to that event, from the first year anyone did. **Projection** is hours in a category marked as
projection, and PIT levels passed (``projection.PitInstance``, still valid).

To check gained two items from it: *Hours longer than the event* (the impossible rows) and *Held events with no crew
chief*.

**People** (``crew.people``, ``load(people=True)`` adds three queries for names, meetings attended and trainings
received) names everyone who worked to whoever can see analytics, the maintainer's choice. It doesn't say who should
be activated or deactivated: that rule is the Secretary dashboard's (``accounts.views.secretary_dashboard``), and the
page links to it rather than keep a second copy. **Trends** shows crew-hours and people who worked for the last year in
its tiles (``crew.headline``, two queries), with the same stretch of the year before beneath while it runs.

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
(:func:`finance.models.client_type_answer`): a type set on the event or on
the client, else Workday fund 810, on the event or else its client, is a
student organization, and any other fund is a department or an outside client
billed at full rates.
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

Charge lines
------------

A **charge line** is anything on an event or a bill that is not a service or an extra:

- a rental (``events.Rental``);
- a one-off charge (``events.EventArbitrary``). Before August 2025 hired gear was typed here as "RENTAL ...", with LNL's
  fee on a line of its own;
- a charge on a multi-bill that belongs to none of its events (``finance.MultiBillingCharge``): gear hired for a whole
  run, a one-off, or a percentage of the events' total;
- the rental fee, which is worked out (``Event2019.rental_fee_total``) and never stored, so it is never classified by
  hand: its kind is the one marked ``rental-fee``.

Each stored line has one ``ChargeClassification``: its **kind** (``ChargeKind``: rented in, rental transport, LNL rental
fee, LNL gear rented out, fee or surcharge, discount or credit, content, other charge), for gear its **equipment type**
(``EquipmentType``), and optionally a **vendor** (``events.Vendor``; a rental's own vendor wins). A kind's
``pass_through`` box says the money was passed on at cost, so it isn't LNL's work; ``takes_equipment_type`` says a line
of that kind is gear. A line that is several sorts of gear at once is a **mixed package**, and its ``ChargeSplit`` rows
say how much was each. Splits that don't add up to the line save only with a reason (``split_note``).

The lists are edited in the admin. Code reads their boxes and their ``purpose``, never a name: the kinds marked
``rented-in`` (what buy or rent weighs), ``gear-out``, ``rental-fee`` and ``fallback``, and the equipment types marked
``mixed`` and ``fallback``.

**The rules** (``ClassificationRule``) decide a line's kind and type, read in two passes in order of priority (see
:mod:`analytics.classify`). A rule matches on the line's name or the event's name with a regular expression, and can be
narrowed to rentals, one-offs or multi-bill charges, an amount range, or an event kind (a gear-only kind, say). For the
equipment type, a rule ticked as *a word for a sort of gear* is gathered with the other words a line matches: one sort
found is the type, several a mixed package, unless every other one *goes with* the first (``EquipmentType.goes_with``:
lighting with its own power cable is lighting). Migration ``0004`` seeds the kinds, the types and the prototype's
rules, except the ones that name a real event or client.

**Who decided.** A rule's row is ``auto`` and records the rule. Saving a rental, one-off or multi-bill charge runs the
rules on it (``analytics.signals``), and ``manage.py classify_charges`` classifies every line with no row yet;
``--all`` runs the rules again on every ``auto`` row and ``--dry-run`` only says what would change. A row a person saved
is ``hand``, and one they accepted as it was is ``reviewed``: no rule, command or signal touches either again.
Deleting a line deletes its row. A copied event's lines keep a person's choices, splits and all
(``events.copying.line_copied``), so a weekly series is classified once.

Events left out
---------------

An event can be left out of the analysis with a reason (``EventExclusion``): a real event whose charges make its price
meaningless. A test, a joke or something LNL isn't doing is better given a kind that doesn't count in stats, which takes
it out of finance's figures too. A copy of an event is never left out.

Real choices, from a private file
---------------------------------

The repository is public, so no migration names a real client or event. ``manage.py load_analytics_choices <file>``
reads a JSON file kept outside git with the Treasurer's choices: client types by the client's exact name, events left
out by id and exact name together, and rules that name a real event or client. It skips and reports anything that
doesn't match, marks the client types it sets as *loaded* (so the Clients page can show which a person hasn't looked
at), never overwrites a type set by hand, and is safe to run twice. Its docstring shows the file's shape with invented
rows. :doc:`../develop/deploy` says when it is run.

Which events count, and their figures
-------------------------------------

:func:`analytics.facts.build_facts` loads every event that starts in a span of fiscal years, both event models, each in
one go with what it is priced from, so the number of queries doesn't grow with the number of events
(``analytics.tests.test_facts`` holds it to that). Each becomes an ``EventFact``:

=====================  ===========================================================================================
Figure                 Where it comes from
=====================  ===========================================================================================
Payer                  The multi-bill's *Bill to* when it went out on one, else ``finance.models.client_of``
Client type            ``finance.models.client_type_answer``: the group finance sums by, the finer type, and where
                       it came from
Full price             ``cost_total_pre_sga``, worked out in bulk by ``finance.activity.event_price_parts``
Charged                ``cost_total``, the same way. On an SGA-funded event LNL's own services come to $0
Covered by SGA         Full price less charged
Service value          Each service and extra after its share of discounts and fees (``finance.activity.Line.net``)
Pass-through           Charge lines of a kind marked ``pass_through``
LNL work               Full price less pass-through
Billing status         Paid, billed and unpaid, not billed, no bill needed, not billable (a kind with ``billable``
                       off), cancelled, or cancelled with its costs billed: from the latest bill or multi-bill
Stage                  Held (Happened, Reviewed, Closed, or Confirmed and over), booked (Confirmed, still to come),
                       not confirmed (Expected, Requested, Accepted), or called off
Half, day of the year  Fall is the fiscal year's first six months. The day of the year compares the same stretch
=====================  ===========================================================================================

An event **counts** when its kind has ``counts_in_stats``, it wasn't called off (``events.states.NOT_OFF``), and it has
no ``EventExclusion``. The pages count held and booked events, and events not confirmed yet only when asked. Prices
are added up, never bill amounts, so a bill typed wrong can't move a year. On the old discount system rentals aren't in
an event's price (a known oddity in the events reference); the full price follows the model, and the rentals still
count as hired-in spend.

:func:`analytics.facts.charge_lines` gives every charge line with its kind, type, vendor and splits: the stored
classification, or what the rules make of a line nobody has classified, worked out for the page and never saved. A
multi-bill's own charges count once, in the fiscal year of the bill's earliest event.

:mod:`analytics.metrics` turns these into reports, one function each, with no HTML in them: the pages, the CSV and the
spreadsheet all read them. An event someone can't see (``events.visibility.visible_to``) is counted in every total,
and a table that names events leaves it out and says how many it left out.

The pages where people classify
-------------------------------

All need ``analytics.edit_analytics`` (``analytics/editing.py``). They are one tab, *Classify*, with a view for each
page (``ANALYTICS_CLASSIFY`` in ``data/navigation.py``), so the reports' tabs stay few:

======================  ===========================================================================================
Page                    What it does
======================  ===========================================================================================
To check                What makes the figures less trustworthy (:mod:`analytics.quality`), each with where it is
                        fixed: what has something in it first, with a row of links to each, then what is only to
                        look over by eye (events counted as another type than their client, with the reason, and
                        the events admin's list of likely wrong kinds; neither adds to the count), then what is all
                        clear. Trends shows how many there are to people who
                        classify. The Classify tab opens here
Review lines            Charge lines to look at: decided by a rule and not looked at, mixed and not split, still
                        Other, or hired in with no vendor. Each row has one button: with its boxes as they were it
                        accepts the rule's answer (``reviewed``), and with any box changed it saves them (``hand``);
                        the server decides by comparing the boxes, and ``static/js/analytics_review.js`` only
                        changes the button's word to match. Or the line is split
Split                   Rows of equipment type and amount, with what is left to place worked out as you type
                        (``static/js/analytics_split.js``). Splits that don't add up save only with a reason
Clients                 Every client that paid for a counted event in the years, its type and where that came
                        from. Several types are saved at once; a loaded type can be marked right. Views: not
                        classified, loaded, and a type that disagrees with the fund. This writes the same
                        ``Organization.client_type`` the client's page does, so finance's figures move too
Rules                   Every rule in order; add, change, switch off. *Preview* shows the lines a rule would
                        change and saves nothing; saving runs the rules again on every line a rule decided
Equipment               Purchase price, yearly upkeep and the share of hiring a purchase would replace. Buy or
                        rent on Rentals says when no price is set yet, rather than leaving a column of ?
======================  ===========================================================================================

**Leaving an event out.** The event page has a small Analytics box for people who classify (the ``analytics_box``
template tag, so events' code never imports analytics). It says whether the event counts and why, its client type and
where that came from, and leaves it out with a reason or puts it back. A test, a joke or something LNL isn't doing is
better given a kind that doesn't count, and the box says so.

The workbook
------------

*Workbook* on Trends and Rentals (``analytics:workbook``), or ``manage.py export_event_analytics --from 25 --to 27
--out file.xlsx``, writes the whole analysis as an Excel workbook (:mod:`analytics.spreadsheet`). The data sheets
(Clients, Events, Charges, Services, Extras) hold values, one row per client, event, charge line (one per split),
service or extra. Trends and Rentals & ROI are formulas over them, using only ``SUMIFS``, ``COUNTIFS``, ``INDEX`` and
``MATCH``: an event's client type looks its client up on the Clients sheet, so changing a type there moves every
summary, and buy or rent's purchase price, upkeep and share are yellow cells to change. A Read me sheet has the
definitions. ``analytics.tests.test_spreadsheet`` checks every formula points at a range that exists and, where
LibreOffice is installed (``soffice`` on the path, ``LNL_SOFFICE``, or its usual Windows place), that the workbook
recalculates with no error cell.

Checking against trusted figures
--------------------------------

``tools/checks/check_analytics.py`` copies a database into ``runtime/checks/``, migrates the copy, loads a choices file
and classifies every line, then compares each fiscal year's headline figures with expected ones and prints each
difference. It was built to hold analytics to the spreadsheet the analysis started as; both files are kept out of git
because they hold real names and figures.

Modules
-------

.. automodule:: analytics.work
    :members:

.. automodule:: analytics.reports
    :members:

.. automodule:: analytics.models
    :members:

.. automodule:: analytics.classify
    :members:

.. automodule:: analytics.facts
    :members:

.. automodule:: analytics.metrics
    :members:

.. automodule:: analytics.demand
    :members:

.. automodule:: analytics.crew
    :members:

.. automodule:: analytics.quality
    :members:

.. automodule:: analytics.spreadsheet
    :members:

.. automodule:: analytics.editing
    :members:

.. automodule:: analytics.views
    :members:

.. automodule:: data.terms
    :members:
