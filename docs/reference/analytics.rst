Analytics
=========

Charts and reports that show officers how LNL is doing. There is a tab of charts for each topic. *Overview* has how many
events, when, who for and what they booked, and one term against another. *Timing* has when LNL is busy and how far
ahead people ask. *Clients* has who comes back, where events are, and SGA-funded events beside the rest. *Services* has
what the work was made of, what is booked, fees and discounts, and each service's price on the newest price lists.
*Money* has what the work was worth, what a typical event comes to, what sub-rentals cost and, for people who can see the books,
what came in. *Crew* has the hours worked, who stays, and crew chiefs and their reports. *Explore* has one count, split
one way over time and two ways in a table, all picked by the reader. *Reports* has tables to print or download. The plans and their decisions are in ``docs/plans/event-analytics.md`` and
``docs/plans/analytics-before-snipe.md``.

How it works
------------

- *Analytics* (``/db/analytics/``) is its own area in the top bar, opened with ``analytics.view_analytics`` ("See
  analytics"). Saying what charges were for takes ``analytics.edit_analytics`` as well. The Officer group has both. They sit on
  a model with no table (``analytics.models.Analytics``).
- It reads events, their prices and charges, and the crew's hours, check-ins and reports. Of the Workday ledger it shows
  only yearly totals, on the *Money* tab, to people with ``finance.view_subledger``. **What goes here and what goes in
  finance is decided by who it is for:** finance has what the Treasurer needs to do the books, and statements made from
  them, and analytics has what exec uses to decide.
- Every figure comes from the place the rest of the site takes it: prices and client types from
  ``finance/activity.py``, fiscal years from finance, terms from ``events/terms.py``, and which events are films from
  ``events.models``. No app's code imports ``analytics`` (one test in ``events`` does).
- Nothing worked out is saved to be read back. The database holds only what people typed or chose to keep: milestones,
  the lists that sort charges, what somebody said a charge was for, what an hour of a volunteer's work is valued at,
  and the reports somebody kept a copy of.
- A tab is a module (``overview.py``, ``timing.py``, ``clients.py``, ``services.py``, ``money.py``, ``crew.py``, ``explore.py``) with a
  ``TITLE``, ``selects``, a ``load``, its ``CHARTS``, ``tiles`` and ``NOTES``. ``analytics/charts.py`` says what each
  is, and has what the tabs share. One view (``analytics.views.page``) and one template draw them all, from
  ``views.TABS``.
- A tab loads what it reads once and hands it to every chart. For the tabs that read events that is
  ``analytics.charts.load``, which calls ``finance.activity.load_work`` without their bills or one-off charges. *Money*
  also loads the charges (``charges.for_page``). *Services* and *Money* read theirs when a chart first asks, so the file of
  a chart that counts no event loads none. *Crew* has a load of its own (``crew.Crew``), which reads each of
  its parts when a chart first asks for it, so one chart's file reads only what that chart draws.
- Only the days a chart reads are loaded (``charts.stretches``): last fiscal year and this one, the older years asked
  for, and the two terms of *One term against another* where those are older still.
- Prices are most of what a load costs, so a tab loads them only where a chart reads them: *Money* and *Services* for
  every event, *Overview* for last fiscal year and this one, and *Explore* for every event while it counts money and
  for none while it doesn't. *Timing* and *Clients* load none. An event loaded without them has ``lines`` of ``None``.
  ``Work.booked`` still says what it booked where the tab asked for that.
- One-off charges, hired gear and pull lists are several queries more, and no tab loads them (``costs=False``) but
  *Explore* while it counts full price, charged or not charged (``Counting.costs``). A figure that reads
  them on an event loaded without them fails loudly, and never reads as $0.
- A chart's CSV loads the older years only for a chart marked ``all_years`` in ``CHARTS``, so mark a new chart that
  reads ``ask.years``.
- Tests, called-off events and events still to come are left out, as in the reports, except where a chart shows what is
  booked. An event later today is still to come.
- Every choice is in the address, so a view of a page can be bookmarked or sent. A choice the address gets wrong falls
  back to what the page opens on.

The menus
---------

There are four ways to a chart for somebody who doesn't know which tab has it, all in ``analytics/finds.py``. The
site's search finds every chart and report by its name: ``finds.destinations`` is in
``data.navigation.MORE_DESTINATIONS``, added by the app's ``ready``, since nothing may import analytics. *Where to find*
on Overview is ``finds.GUIDE``, questions that each lead to a chart. A tab of more than two charts lists them under its
tiles, each a link to its card. Explore has ``finds.PRESETS`` under its menus, ready-made questions that set them. A
page that is narrowed says so in the bar (*Applied*): each choice is a tag with a cross that lets it go, and *Clear
all* lets them all go. The menu that picks what a chart counts is called *Count* on every chart.

A menu sits with what it changes, and no two menus set the same thing. The ones every tab has (*Years*, *Terms*, *Building*,
*Funding*, the partition switch and *More filters*) are in the bar joined to the tab row, the ``area_bar`` block
finance's fiscal year and side are in (``_bar.html``, filled by ``views.bar``). They follow the reader from tab to tab.
One a tab chose for itself (its ``selects``: *Service value* on *Money*, Explore's menus) is at the top of the page
under the bar, and any other is on its chart and changes only that chart. A report's page and the list of charges have
the same bar with the parts they take: the years on a report of several, and the rest on one narrowed as the tabs are.
A report of one fiscal year has no bar, and its own menu for the year. ``analytics.js`` draws the bar again with the
page. The page is drawn again as soon as one is picked. Each is a ``charts.Choice``, except the ones made from what is on file (the
building, the kind of event, the service, the client, the first and last year of a page and the terms), which are a
``charts.Select`` made where they are read.

A menu, the *Partition* switch and a tab draw the page in place (``go`` in ``analytics.js``): the script fetches the
page the choice leads to, puts its content where this page's is and draws its charts. The page never goes blank. After
a menu or the switch it stays where the reader had scrolled to and what they had opened (*Figures*, *More
filters*) stays open; another tab opens at its top. The address changes as a reload would have left it, so Back, a
bookmark and a link sent to somebody work the same. A page the pointer rests on a tab or the switch for is fetched
before the press. Without the script, or when the fetch fails, the form or the
link loads the page the usual way, so a chart's menu still sends ``#chart-<key>`` in its address. Anything new on these
pages that a script has to set up when the page loads needs setting up again in ``go``.

A page is asked for once. The browser also fetches the links in the header as the pointer reaches them (the speculation
rules in ``base.html``), which a tab drawn in place would never use, so the script gives those tabs
``target="_self"``: the rules leave a link with a target alone. A page fetched ahead that is no longer wanted is
dropped (``AbortController``), nothing is fetched ahead while a page that was asked for is still coming, and a page
that hasn't come after twenty seconds is let go and its link followed the usual way.

Only the tabs of charts are drawn in place. The page names them (``data-lnl-chart-tabs``, from ``TABS`` in
``views.py``), and any other tab, *Reports* among them, is the browser's to load, because it has a stylesheet and a
layout of its own. The keyboard keeps its place: a menu and the *Partition* switch still have the focus once the page
is drawn, and a screen reader is told the name of a tab that opened (the ``role="status"`` line the script adds). A
second choice made before the first is drawn is put on top of it (``onto``), so neither is lost on a slow line.

In the bar of every tab, after *Years*, are *Terms* (any of A to D and the two E-Terms, in every year:
``charts.terms_select``, ``?terms=A,B,C,D``. An event on a day no term is typed in for is left out while any is ticked,
and a chart of terms has no column for one left out), *Building*, *Funding* (SGA-funded events, or the rest) and the *Partition*
switch, which opens on everything. *Projection* keeps the films and *Event Production* everything else. Under *More filters* are
*Client type*, *Kind of event* and *Service*. Once a service category is picked, *Service or add-on* offers its services
and extras, and keeps the events that booked the one picked (``?item=service-12``, a kind and an id;
``finance.activity.Work.items``). Under its *Add-ons* heading an extra is its name, a retired one says so, and two that
still read the same each say their price (``views._extra_names``). One of another category is the category alone, without a warning. *Client* is the
site's client picker (``events.lookups.OrgLookup``) for whoever holds ``events.view_org``; anybody else narrows to one
client when a link asks for it (``?client=``), as before. All of them are
filters on the load (``charts.narrowing``), so they cut the events before any chart sees them. *Building*, *Client type*,
*Kind of event* and *Service* each take several (``charts.several``): a menu of boxes to tick, which keeps the events
that fit any of the ones ticked and goes in the address joined by commas (``?type=student_org,department``). *Service
or add-on* is offered with one category ticked. A building has the name
it has on file, and only one with an event in it is offered. The two charts of *Crew* that follow people through every
event, and *Projectionist training*, aren't narrowed, and say so.

Narrowed to one client, a tab and the *Event list* report count only the events the reader may see
(``charts.only_visible``): every chart, tile, CSV and charge, and when the client was new. Every figure there is that
client's, so a total of every event would say whose the hidden ones are. The foot of the page says so whether or not
any were left out, and never how many. Somebody with ``view_hidden_event`` gets every event.

Who an event counts as being for, what it booked and who its client is are things only code can say
(``finance.activity.Work``). For those, ``narrowing`` reads the events once without their prices
(``finance.activity.load_any``) and keeps the ids that pass. It reads none older than the page does (``since``, the first
day its caller reads), so three years cost a fraction of what ten do, and nothing unless one of them is picked. Whatever
on a page reads the earliest days asks first, or the events are read a second time.

*Years* is one filter of two menus, the first fiscal year a page covers and the last, each any year with an event on
file (``charts.period_selects``, ``_years.html``). A page opens on the last three. The first year is ``?since=2021``.
An address without it covers three years, or as many as an older link says (``?years=5``), so a link that names no year
keeps up as the years go by. The last is ``?upto=2026``, which ends the page at an earlier fiscal year. ``charts.asked``
then takes that year's last day for today (``Ask.today``, with ``Ask.past`` set), so every chart, tile, report and the
workbook read the year as it stood, whole, beside the whole year before. Nothing is "still to come" in a year that is
over. A first year after the last is let go without a word, and the page covers the three years up to the last. A
report of several years and *Charges* have the filter too, and a report's link to *Records to check* or *Charges* keeps both
years.

Every year on file can be asked for at once. That reads every event, so the page takes some seconds. One year alone
works too: a chart that needs a whole year (*Buy or rent*) says it has none while the only year shown is still on. A
table of colored cells with more than ten columns takes the whole width of the page (``views.MANY_COLUMNS``). By term, a
year from before the terms were typed in has all its events in the gray *No term* column, so *Per* fiscal year reads
better that far back. A chart of more than 36 columns (``charts.MANY_COLUMNS``), such as ten years by month, is drawn
taller and names only every few of them (``analytics.js``).

*Service value* is at the top of *Money*, at the top of *Explore* while service value is what it counts, and on the one
chart of *Services* that reads it. It adds LNL's fee on sub-rentals (``Work.rental_fee``) to service value or leaves it
out (``?fee=without``). The page opens with it. The choice follows the reader, and *Overview*'s tile counts by it with
no menu for it there, so that tab names it in ``SETTINGS`` and the bar says when it is off, as a tag that lets it go.
**Service value has the fee in it wherever it is shown, unless the reader asks for it without, and whatever shows it
says which.** A chart, a tile and a report take the figure and its name from ``charts.counting_for(ask, 'value')``
(*Service value with rental fee* or *Service value without rental fee*), so a heading, a CSV and a kept copy say it too.
A report that shows service value has the menu on its page (``valued`` in ``reports.by_year`` and ``reports.dated``),
loads the hired gear only while the fee is in (``charts.hired_for_fee``), and hands the choice on in a row's link to its
events (``charts.fee_kept``), so the list adds up to the row. A table by service has the fee as a line of its own,
since it belongs to no service. *Price list what-if* and the workbook always have it in, and say so. *Records to
check* compares events without it. The fee pays for the wear on the cable, power and other gear of LNL's own that
hired gear runs on, and covers late changes to a quote (the maintainer, 2026-12-31), so the department and outside
share counts it. Only an event that was charged the
fee adds one: the original discount system (``uses_new_discounts`` off) never did. The gear's own cost is never counted.
With the fee, service value is close to what gross profit would be if every client were charged: crew are volunteers,
sub-rentals are passed on at cost and supplies are overhead. Only one-off charges and LNL's own gear rented out are
missing from it.

What is on a chart, and percents
--------------------------------

Every chart's card has the same two controls, where they make sense, and no chart does anything to get them.
``charts.viewed`` changes the ``Answer`` a chart returned, so its drawing, table and CSV change together.

- **Show** (``?hide-<chart>=`` or, when fewer are left on than off, ``?only-<chart>=``, names joined by ``|``) takes
  parts off. They are the series of a stack or of lines and the rows of bars and ranges, or the groups an ``Answer``
  names in ``parts``. A chart that names only its biggest groups asks ``ask.shows`` or ``charts.picked`` first, so with
  one taken off the next biggest is named, and the rest are still added up as *Other*. A color stays with its group. A
  chart of fewer than three parts has no menu. When the names left on are all of another choice, such as the services
  of the category picked before, everything shows.
- **As** (``?as-<chart>=percent``) turns the figures into percents of a whole. A stack's whole is what its bar still
  shows. Any other chart has the switch only if its ``Answer`` says what the ``whole`` is, and that doesn't change with
  what is taken off: overlapping groups, such as services, are each a percent of the events held.

The menu stays open while things are ticked (``show`` and ``reopen`` in ``analytics.js``), and pressing a name in the
legend unticks it there.

The Overview tab
----------------

- **Three tiles:** events, service value and clients this fiscal year so far, each with the same dates of last year
  under it. *Clients* counts clients other than LNL itself, so LNL's own events and events with no client are in the
  first two tiles and not in the third.
- **Events by term.** Events held, by kind of event, per term, fiscal year or month (*Per*). It counts and splits
  nothing else (``overview.COUNT`` and ``SPLIT``): a link under it opens *Explore* on the same years and columns, where
  the same chart counts and splits any way. What follows about counts and splits is Explore's.

  *Count* there is events, service value, full price, charged, not charged or crew-hours. *Split by* is the kind of
  event, the client type (outside clients apart from departments), the service, the building, SGA-funded or not, or the
  client category.

  *Full price*, *Charged* and *Not charged* are ``Work.full_price``, ``Work.charged`` and the difference, the figures
  and the words of the *SGA-funded events by client* report, from prices and never bills. An event that isn't SGA-funded counts as
  charged its full price, LNL's own too. *Crew-hours* are the hours typed in (``crew.hours_on``), a floor until every
  event has its hours in, and the line under the chart says so.

  *Client category* is the category finance's rule went by (``Work.category``, from ``client_type_answer``): the one
  set on the event, or else its payer's. Analytics never reads a client's category itself. An event placed by the
  *LNL's own* box or by a Workday fund has none, and is in a gray *No category*. A building has the name on file.

  By month there is a column for each month of the fiscal years asked for, up to this one, and for a later month only
  when something is booked in it. Every chart with a *Per* menu has the choice.

  Service value by service has the rental fee as a group of its own. Any other figure isn't made of services, so by
  service an event's whole figure is under each service it booked, and the groups are lines.

  A term is whole and in the fiscal year its
  classes start in (``finance.activity.terms_in``), so it agrees with the *Term and year comparison* report. On Overview, *Still
  to come* adds the confirmed events that haven't started (*Booked*) as a paler part of the bar, and the ones not
  confirmed yet if they are asked for (``finance.activity.load_coming``). Nothing else on the page counts them. An event
  on a day no term is typed in for goes in a gray *No term* column, and the note under the chart counts the ones booked
  for after this fiscal year, which are in no column.
- **One term against another.** Events held, added up week by week. It opens on this term and the same one a year
  before; ``?term=`` and ``?against=`` take any term that has begun, and ``against=none`` draws one line. The term is
  a row of buttons and the year a menu (``overview._term_selects``, a ``charts.Switch`` and two ``Select``). A button
  keeps how many years apart the two terms are. Weeks run
  Monday to Sunday and the week classes start in is week 1 (``events.terms.week_of``). The days before it are one step,
  *Before classes*, and the days after the week classes end in are one step, *After classes*. A line for a term still
  running stops at today.
- **SGA-funded and not.** The events held in each fiscal year shown, the SGA-funded ones apart from the rest
  (``overview.by_funding``), counted as events or, with *Count*, as service value (``funding-count``; the older years
  are loaded with their prices only then). It is kept here because the question is asked often, and is always by fiscal year, whatever
  *Per* says on the first chart. An event is SGA-funded when the box on it says so. LNL's own events
  (``ClientType.INTERNAL``) are a gray group of their own on top, since nobody asked for those and there are enough of
  them to turn the answer round. They are only told apart once finance's rule can tell: the *LNL's own* box on the
  event, or a client category that counts as LNL itself, which the line at the top of the page asks for when no client
  has one. Explore's *SGA-funded or not* has the two groups alone.
- **What people book.** The events that booked each service this fiscal year, beside the same dates of last year.
- **Who we work for.** The ten clients with the most events this fiscal year. LNL's own events are left out.

The Timing tab
--------------

``/db/analytics/timing/``. It counts events and never reads a price. The tiles are events, the share put in less than
two weeks ahead, and the most running at once.

- **Busy weeks.** A heatmap: a row for each term with an event in it, a cell for each week of it. *Count* makes it the
  crew's hours on those events, which are read only then. A week a term doesn't
  have, or hasn't come to, has no cell, and one with no events is the palest. An event on a day no term is typed in for
  isn't here.
- **When events start.** A heatmap of weekday by hour, over the years chosen. An event with ``time_unknown`` is left
  out.
- **How far ahead people ask.** From ``submitted_on`` to the start, in the bands of ``timing.NOTICE``, each a stronger
  shade of one color than the one before (``charts.SHADES``). An event put in after it started says nothing about
  notice, so it is gray and apart.
- **Days with events at once.** The days with two running at once, and with three or more, from each event's start to
  its end, on every day they run together. One ending as another starts is not at once.

The Clients tab
---------------

``/db/analytics/clients/``. The tiles are clients, new clients and buildings. *New clients* is a link to the Clients
report showing only those (``?which=new``), so the figure's clients are one press away.

- **New and returning clients.** A client is new in the fiscal year of its first event on file, as the one billed or as
  a client on it, in any year (``clients.first_years``). LNL's own events are left out.
- **Who comes back.** A heatmap of the fifteen clients with the most events, a cell for each year. It names clients, so
  it counts only events the reader may see and says how many it left out.
- **Where events are.** The ten busiest buildings this fiscal year, beside the same dates of last year.
- **What each building books.** A heatmap of the events in the ten busiest buildings that used each service, over the
  years chosen.
- **SGA-funded beside the rest.** By term, year or month, one of four things (*Count*) for the events SGA funds and for the
  others. *Declined* and *Canceled* are a percent of every event put in that would have started by now, whatever became
  of it (``clients._put_in`` asks for those itself, since the rest of the page loads only events held). *Days of notice*
  is the middle event's (``timing.days_ahead``), and *Crew-hours an event* is the average of the events with hours in
  (``crew.hours_on``). How many events are behind each figure is in the table. It has no links to *Event list*, which lists
  only events held.

The Services tab
----------------

``/db/analytics/services/``. Every figure but the last chart's is read from the events, at the prices
``finance/activity.py`` works out. The tiles are services booked, extras booked, what discounts took off and what fees
added.

- **What the value is made of.** A bar for each fiscal year: the services by category, every extra as one part, and the
  rental fee when service value has it. The parts add up to the service value on *Money*.
- **Fees and discounts.** A heatmap with a row for each discount and then each fee, and a column for each year: how many
  events it was on, or what it took off or added (*Count*). The figures are the amounts the price was made with
  (``Work.adjustments``), so one that covered nothing on an event isn't counted there. The 15% for lighting and sound
  together, from before price lists had discounts, is a rule in code and has a row of its own.
- **Services booked.** A heatmap: a row for each service of one category, the most booked first (``TOP_BOOKED`` of
  them), and a column for each term, year or month, with the events that booked it. An event that booked several counts
  under each, so they are neither stacked nor a line each. *Count* makes it the category's extras, and its title
  *Extras booked*. A row leads to its events (``views._booked``).
- **Prices across lists.** The price of each service of a category on the six newest price lists. It reads the price
  lists and no event, so the menus at the top don't change it.

The Money tab
-------------

``/db/analytics/money/``. The tiles and the first two charts are service value, with the rental fee or without, from
prices and never bills. The next two are the charges that aren't in it. The last five are what came in and what
was spent, and only someone with ``finance.view_subledger`` has them.

- **Four tiles:** what this fiscal year's work so far was worth, the part charged, the part not charged and LNL's own
  events, each with the same dates of last year under it.
- **What the work was worth.** A bar for each fiscal year, in three parts (``money._part``). An SGA-funded event
  (``is_sga_funded``), LNL's own too, is *SGA-funded, not charged*, because its client pays only for sub-rentals and
  one-off charges. Any other event that counts as LNL's own is *LNL's own events*, which nobody pays for, and the rest
  are *Charged for services*. Sub-rentals and one-off charges aren't in the bar, so the three parts always add up to
  the service value on the Overview tab. It is not ``Work.charged``, which has sub-rentals in it and is what Explore
  and the *SGA-funded events by client* report call *Charged*, so the two have different names.
- **The typical event.** For each client type, kind of event or fiscal year (*Split by*), over the years chosen, a bar
  for the middle half of its events and a mark at the median. An event with nothing priced is left out and counted under
  the chart. A group with fewer than five priced events (``money.FEWEST``) is in the table and has no bar. *Count*
  makes it the crew-hours an event took, with the events that have no hours in left out and counted.
- **Sub-rentals.** What it cost each year by equipment type, or every charge by what it was for, with LNL's rental
  fee beside them. Credits are only in the table.
- **Buy or rent.** What hiring each type costs in an average year, over the whole fiscal years chosen. With a purchase
  price typed in for a type, the price stands beside it, and the table has what buying would save a year (the share of
  the hiring it would replace, less its upkeep) and how many years it takes to pay off. The note under it says what hiring
  has no type: charges nobody has split or placed.

The five charts of the ledger are in ``analytics/payments.py``, the only module here that reads the ledger. Every figure
is one of finance's own functions' (``finance/calculators.py``), in the fiscal year the money reached Workday, which is
often not the event's. A year from before the books start has no figure. They are marked with a ``permission``
(``charts.Chart``), so for anybody else the page has no such chart and its CSV is a 404. The tab links to finance's
dashboard, and *Revenue by source* there links back.

- **Income by source.** Event billing and each kind of other income, less what SGA took back (``revenue_by_source``).
  Income isn't an event's, so of the menus at the top only the *Partition* switch narrows it, by the side each entry is
  on. The line under it says so when the page is narrowed.
- **Payments by client type** (``client_type_breakdown``), in finance's four groups, so outside clients are with the
  departments.
- **Payments by service** (``service_mix``). A payment is shared across the services its event booked, by what each cost.
- **Payments by client** (``revenue_by_client``). A heatmap of the fifteen clients who paid the most, by who the bill was
  to. It counts only events the reader may see, and says how many it left out.
- **Spending against target** (``spend_by_category``). Each category's spending in the one fiscal year that is on, beside
  the target typed in for it (``finance.models.SpendingTarget``, in the admin). A category with no target has no gray bar,
  and a year with none shows only the spending. A target is the whole club's, so it isn't drawn when the page is narrowed
  to one side, and the line under the chart says so.

*Payments by client type*, *by service* and *by client* are what was paid for events, sub-rentals and one-off charges
included, narrowed by every menu as the rest of the tab is. They are read once, when a chart first asks
(``payments.Payments``).

What charges are for
--------------------

A charge is anything on an event or a bill that isn't a service or an extra: a sub-rental (``events.Rental``), a one-off
charge (``EventArbitrary``), a charge on a multi-bill (``finance.MultiBillingCharge``, counted once, in the year of the
bill's first event) and a priced line of a pull list on an event priced by its gear. LNL's fee on sub-rentals is
worked out and never stored.

``analytics/charges.py`` says what each was for. The rules are read whenever a page needs them, so a change to one shows
at once. In order:

1. What a person said (``ChargeChoice``), with the parts of a mixed charge (``ChargeSplit``).
2. On an event whose kind is priced by its gear, LNL's own gear rented out, unless it is a sub-rental or below zero.
3. The first ``ChargeRule`` that matches and names a kind, else the kind whose purpose is *Charges no rule places*.
4. For a kind that is gear, the equipment type: the first rule that decides alone, else the words that match, gathered.
   Several types make it the mixed type, unless the others go with the first. With none it is the type no rule places.

``ChargeKind``, ``EquipmentType`` (with its purchase price, upkeep and how much of the hiring it would replace) and
``ChargeRule`` are lists edited in the admin, from ``analytics/reference.json``, with words any club would use. A rule that names
a real event or client is added on the site and never committed. Only gear has an equipment type or parts. The list of
rules shows a pattern that is only words with ``|`` between them as words with commas. A rule's own page has the pattern.

*What charges were for* on the Money tab (``/db/analytics/charges/``, ``analytics/charge_views.py``) opens on the ones no
rule placed and the mixed ones, the largest first. *Show* has every charge a person can say something about, or the ones
somebody set: a pull list's lines and LNL's fee on a multi-bill's gear aren't on the page. An event the reader can't see
is listed without its name. The page takes ``analytics.edit_analytics`` and ``analytics.view_analytics``. Parts that don't add up save
only with a reason, and the parts saved take the place of any there were. *Let the rules decide* takes back what a
person said, parts and all. A split charge whose price changes later is back on the list. A copied event keeps what a
person said about its charges (``events.copying.charge_copied``). If somebody else changed the same box since the page was
opened, the first save says what it is now and the next one goes through (``data/since_opened.py``).

The Crew tab
------------

``/db/analytics/crew/``. It reads hours, check-ins, crew chiefs and reports (``analytics.crew.load``), never prices, and
names nobody. Hours count on an event whose kind has ``counts_for_activity`` on, called off or not. A row with more than
72 hours beyond its event's length (``crew.SETUP_AND_STRIKE``) is a typing mistake: it is in no figure, the first chart
says how many were left out, and the *Records to check* report lists them. The tiles are crew-hours, people who worked and
reports missing.

*What the hours are worth*, a choice on the first chart and a table of the *Crew hours and reports* report, is each row's hours at the
hourly value in effect on its day (``analytics.models.HourValue``, a list in the admin of a day and a dollar figure;
``Crew.worth``). A value holds until the next one, and hours from before the first take the first. With the list empty
the chart says so and the report has no such table. No figure for an hour is written in the code.

*Projectionist training* counts ``projection.models.PitInstance`` rows that still stand (``valid``) by the fiscal year
they were passed in and their level, in the levels' own order. The *Crew hours and reports* report has them as a table. It is the
one thing analytics reads from projection. The menus at the top don't narrow it, since a level isn't an event's.

*Members* is how many people the Active, Associate and Alumni groups had in each term, fiscal year or month. Nothing else keeps
who was in a group in the past, so analytics keeps the counts itself (``analytics.models.MemberCount``: a day, a group by
its role, and a number). The ``count-members`` job adds a day's rows each Monday, for every membership role, and a term
shows the last count in it. The term that is on shows today's, counted as the page is drawn
(``MemberCount.now``: ``with_role`` and ``still_here``, so a deactivated account counts nowhere). A term from before the
job started has no figure until somebody types one in the admin, under *Member counts*, from the club's own records.
The groups overlap, so they are lines.

*Trainings* reads ``members.models.Trainee``, the people recorded in training sessions, by the session's type and
fiscal year. *Count* is the people trained (with the people a session in the table), the sessions held, or the
trainings revoked, which go by the year they were revoked. One restored since is no longer revoked, and one revoked in
the admin with no date can't be placed, so neither is counted. Workshops are gone from the site: a training session is
what there is to count.

- **Crew-hours by term.** By department, or how many people worked (hours or a check-in). *General* is hours under no
  department. *Per* is the term, the fiscal year or the month.
- **How the work is shared.** People by how many hours they worked that year, and the share the busiest ten did.
- **Who stays.** A heatmap: of the people whose first hours on file were in each year, the share who worked again in
  each year after. It follows at least six years, whatever the first year in *Years* says.
- **New people.** Who worked, and who was crew chief, for the first time on file.
- **Members.** Active, Associate and Alumni at the last count in each term, fiscal year or month, and today. Its *Per* is its
  own (``?members-per=``), apart from the one on *Crew-hours*, so each changes only its chart. It starts at the first
  count kept and says so, and with only one count it is a bar for each group.
- **Trainings.** People trained, sessions held or trainings revoked each fiscal year, by type.
- **Events with a crew chief.** Events held, of kinds that need crew, with a crew chief and without.
- **Events with hours in.** The same events, with anybody's hours in and with none: how far the crew-hours can be
  trusted.
- **Crew chief reports.** Written and missing, by ``events.reports.duties``, the rule the Hall of Shame reads.

The Explore tab
---------------

``/db/analytics/explore/``, ``analytics/explore.py``. For the question nobody built a chart for. The menus at the top
pick the *Count* (every row of ``charts.COUNTS``), *Split by* and *And by* (every row of ``charts.SPLITS``, or nothing)
and *Per*. A new row in either list shows here. *Service value* joins them while service value is what is counted.

- **Over time.** The count in each term, fiscal year or month, split the first way. It opens as the first Overview
  chart (``charts.over_columns``) without the events still to come, and that chart links here.
- **Two ways.** A table over the years chosen: the first split down the side, the second across. The biggest twelve
  and eight groups are named and the rest are *Other*. Service value is shared out among an event's services, so its
  cells add up to the whole. Any other count is whole under each group, and the line under the table says when an event
  is under more than one. With no second split it says to pick one.

The load reads only what the count and the splits picked need (``explore.load``): prices for money, one-off charges and
hired gear for the counts that say ``costs``, hours for crew-hours, and what was booked or the building for a split that
reads them. The tiles are the count this fiscal year beside the same days of last year, and the events behind it.

The Reports tab
---------------

``/db/analytics/reports/``. Tables to print or download, beside the charts. **Finance's reports say what money moved or
is owed, from the books. These say what LNL did, from events.** A new report goes by that, and by who needs it.

======================================  =====================  =======================================================
Report                                  Covers                 What it answers
======================================  =====================  =======================================================
Term and year comparison                terms or years, up to  A term or a year against the one before, by client
                                        a fiscal year          type, service and client
Work by client type                     a fiscal year, or any  What the work for each side was worth, and the department
                                        dates                  and outside share
SGA-funded events by client             a fiscal year, or any  SGA-funded events by client: value, what was not charged,
                                        dates                  hired gear and crew-hours
SGA-funded vs. not, by year             any years in a row     Events and service value each year, SGA-funded and not,
                                                               with each one's share. Narrowed as the tabs are
Event list                              a fiscal year, or any  The events behind a figure, narrowed as the tabs are
                                        dates
Price list what-if                      a fiscal year, or any  What events would come to on another price list, with a
                                        dates                  percent on top
Clients by year                         any years in a row     Every client's events and their service value each year
Sub-rentals and other charges           any years in a row     Sub-rentals by type, and every charge by what it was
                                                               for
Crew hours and reports                  any years in a row     Hours, people and crew chief reports by year and term
Crew by person                          any years in a row     Everyone who worked, by name. Asks for
                                                               ``analytics.view_people`` as well
Records to check                        any years in a row     Records that are probably wrong, with a link to each
======================================  =====================  =======================================================

Each is a function in ``analytics/reports.py`` that returns a finance ``Report``, and a row in ``REPORTS``.
``analytics/report_views.py`` works out what was asked for and draws the page or the CSV. ``analytics.view_analytics``
opens all of them. The first two were finance's, so ``finance.view_subledger`` opens those two as well.

*Crew by person* is the one place analytics names a person: a row for everyone with hours or a check-in in the years, with their
hours, events, times as crew chief, crew chief reports written (drafts left out), meetings attended, first year, the day
they last worked and the hours of the last two years. Each heading says what it counts, with how in its title and in a
note at the foot. Somebody whose account is off still has a row. Its ``Listed`` row
names ``permission='analytics.view_people'`` ("See analytics by person", held by Officer), which
``report_views._may_open`` asks for on top of ``view_analytics`` at every door: the list, the page, the CSV, keeping a
copy, a kept copy, and the kept copies in the admin (``KeptReportAdmin``). It is in no chart, tab or workbook. A row
links to the person only for a reader who holds ``accounts.view_user``.

No report names an event the reader can't see, or its client. In *Term and year comparison*, *Work by client type*,
*SGA-funded events by client*, *Event list* and *Clients by year*, what those events come to is on one line without a
name, so the totals still hold. *Event list* narrowed to one client has no such line and leaves them out of its total.

*SGA-funded events by client* (``reports.sga_report``) is every SGA-funded event of a period (``Work.is_sga_funded``, the box on the
event) by client. *Charged* is ``Work.charged``, *Not charged* the full price less that, and crew-hours the hours typed
in, less the rows the Crew tab leaves out (``crew.hours_on``).

*Price list what-if* (``analytics/what_if.py``) prices the events of a period again on a price list that is picked, with a percent
on every service's and extra's price if one is typed. ``finance.activity.OtherList`` does the pricing: it puts the
list's prices and rates where an event keeps its frozen ones, and hands the event to the code that prices every other
one, so the two prices can differ only by the list. The typed percent never moves the rental fee, which is a percent of
what the gear cost: only the rate on the list does. A test prices events on their own list and expects no change, and
another picks the list on them and expects what the events app then charges. An event keeps what it booked, its
discounts and its fees. What the list has no price for keeps the price it had, and is listed under *Prices to look at*
with anything that costs something on only one of the two. Events on no price list (all from before FY26) are counted in
a warning and left out. What is compared is service value and the rental fee, because sub-rentals and one-off charges
cost the same on any list. *Change for clients* leaves out SGA-funded events and LNL's own, which pay nothing for the
work. *Largest changes* names only events the reader may see. To try next year's prices, duplicate the price list in the
admin and change the copy: a list nobody has ticked for new events prices nothing but this.

**A table sorts by the heading clicked,** and again the other way, as finance's ledger does: ``report_views.report``
calls the report's ``sorted_by`` (``finance/reports.py``) with ``?sort=`` and ``?dir=`` before it draws the page or
writes the file, so the download is in the order the page was. A kept copy is in the order the report was built in.

**A kept copy** (``analytics.models.KeptReport``, on the base finance's copies share, ``finance.kept.KeptCopy``) is a
report's CSV as it was when somebody clicked `Keep a copy` (``report_views.keep``, a POST to ``keep/`` under the
report's address, with the same choices), with who and when. What it covers says the dates, the price list
and the menus it was narrowed by, since nothing in the figures does. Nothing reads one to work anything out. A report
shows more to a reader who may see hidden events or events' billing, and a copy is what its keeper saw, so it is opened by its
keeper or by somebody with both permissions (``KeptReport.may_read``), and deleted by its keeper or by a reader with
``delete_keptreport`` (``may_delete``). It keeps the tables, not the headline figures or the warnings. Its page is drawn
from that CSV (``finance.kept.tables``) and says that it is saved and when, with a link to the report as it is today. In
the admin a copy is given a note, which the list shows under its title, or deleted. Nothing else about it can be
changed, its figures show there only to somebody who may read it on the site, and the admin's list can't be narrowed by
them.

*Event list* is the list behind a figure (``reports.events_report``). With *Clients by year* and *SGA-funded vs. not, by
year*, it is a report marked ``narrowed`` in
``REPORTS``: it takes the menus of a tab, by the same names in the address (``views.narrowed``), so it counts the events
a chart did. A chart whose labels are years or terms (an ``Answer`` with ``spans``) links each to it: the label in the
table under the chart, and the bar itself (``views._event_links``, and ``opens`` in ``analytics.js``). A chart whose
labels are buildings, services, kinds of event, client types or clients (``views.GROUPS``, by ``Answer.first``) links
each to that group's events in the days the chart covers, narrowed as the page is and to the group
(``views._group_links``). A label that is no one group (*Other*, *No place given*) has no link, and neither has a name two buildings or two
service categories share, nor any service on a page already narrowed to a service, whose bar counts the events that
booked both. A chart the menus
don't narrow, or one that counts no events, says ``events=False`` in its row of ``CHARTS`` and has no links. A row of *Who the work was for* links
there too, and so does a client's row of *SGA-funded events by client* (``reports.events_address``). To link another figure to its
events, call ``events_address`` with the period and any of the choices a tab takes.

*SGA-funded vs. not, by year* (``funding_report``) is Overview's chart *SGA-funded and not* as a table: a row for each fiscal year shown,
once for events and once for service value, with the SGA-funded figure, the rest, each one's share of the two together
and the total. LNL's own events (``ClientType.INTERNAL``) are a column of their own when there are any, and in neither
share. Service value follows the *Service value* menu, as the chart does, so the two agree. The tiles are this fiscal year so far. It is narrowed as the tabs are, a row leads to its year's events narrowed
the same way, and the chart links to it (``Chart.more``, which names a tab or ``report:`` and a report).

*Records to check* lists events that are over and that nobody confirmed, events held whose client nothing classifies, events
held worth more than 20 times the typical priced event of their kind (``reports.FAR_MORE``, the median over the years
shown, for a kind with at least five priced), clients in no category, events held that needed crew and have nobody's hours in, rows of hours far longer than the event,
equipment types with no purchase price, and, for whoever may see events' billing, bills below zero. Each is put right by
a person, where its link leads. It also warns, as every tab, *Work by client type* and *Event list* do, while no client is in a
category that counts as LNL's own (``charts.own_client_warning``).

A tile that counts something a report lists is a link to that list, narrowed as the page is (``charts.tile``'s
``leads`` and ``views._tile_links``): *Events* to the *Event list* report for this fiscal year so far, *Clients* to the *Clients by
year* report with *Show* on *With an event in the last year* (``?which=year``), which keeps the clients with an event in the
last year shown and their earlier years beside it, and *New clients* to the same report with *Show* on *New in the last
year*. The *Clients by year* report takes the
menus that narrow a tab, as *Event list* does, so its rows are the ones the tile counted. Any other tile says where it leads in its ``leads`` too: ``report:`` and a report's name opens that report on the
years the page covers, or on this fiscal year for a report of one, and only for a reader who may open it (*People who
worked* asks for ``analytics.view_people``); ``#`` and a chart's key goes to the chart on the same tab that says more
(*Buildings*, *Most at once*). A tile of service value leads to this fiscal year's events, the ones it adds up. The list counts
service value as the page does, with the rental fee or without (``charts.fee_kept``), so it comes to the tile's figure.

A heatmap's cells are the same size on every chart. ``analytics.js`` (``fit``) makes its box as tall as its rows need
and no wider than its columns do, so the stylesheet's chart heights are for the other shapes.

A choice in the address that isn't one (a mistyped or outdated link) shows what the page opens on. A tab says so at the
top (``charts.not_choices``), as does *Event list* for the menus it shares with the tabs. The other reports say so only of
dates they can't read. The menus in the bar under the tabs, and *Service value*, follow to the next tab, in the address
(``Area.carry`` in ``data/navigation.py``). The list of reports hands them on to the report it opens, and a report's
link back to the list and the charges' link back to *Money* keep them (``views.carried``).

*Excel workbook* is the same figures as an Excel file (``analytics/workbook.py``), for whoever has
``analytics.view_analytics``. **It is meant to hold everything the tabs and reports are worked out from** (the
maintainer, 2026-12-31): a figure added to a tab gets its column or sheet there in the same change. It has a sheet each
for events, charges, services and clients, *Crew hours* (a row for each department on each event: people, hours and
what the hours are worth), *Booked* (the confirmed events still to come, which no summary counts), *Members*,
*Training* and *Milestones* (what the Crew tab counts that isn't an event's), *Summary* and *Buy or rent*, which are
formulas over them, and *Read me*. An event's row has every part of its full price (service value with the rental fee
and without, the fee, one-off charges, sub-rentals at cost, LNL gear rented out), what was charged, not charged and
billed, its side of the partition, kind, building, room, term, month, weekday, start time, length, the day it was put
in and its days of notice, the services it booked, and its crew as counts (hours, people who worked, crew chiefs,
reports written). Nobody is named on any sheet. A client's row has its first fiscal year on file and its events and
service value each year, as *Clients by year* has them. A service's row says whether it is a service or an extra and
its price before discounts and fees, and a charge's its day and what kind of charge it is. Not in it: events declined
or canceled, the price lists, and what came in from the books. Changing a client's type or a price there changes the summaries and nothing on
the site. The type is picked from a list, because the summaries look for its exact words. Anything a person typed is
written as text, so it can't run as a formula. An event the reader can't see keeps its row, without its name or client,
and a multi-bill's charge says *Multi-bill* and names no event. An event's crew-hours are the Crew tab's
(``crew.hours_on``: no impossible row, and only kinds that count toward activation) and its days of notice Timing's
(``timing.days_ahead``), so the file agrees with both.

What the work was worth
~~~~~~~~~~~~~~~~~~~~~~~

*Work by client type* and *Term and year comparison* read the events app, not the ledger. From FY27 an
SGA-funded show is charged only for its rentals and one-off charges, so the ledger sees little or nothing of it, but it
is the same work, on the same gear. They price every approved show that has run, at its own prices (frozen once it was
quoted or billed, its price list's otherwise), whether or not anybody was billed. Canceled and test events, and shows
still to come, are left out. The Event Production / Projection switch does not apply; films count under the Projection
service.

**Service value** is what the events app would charge for LNL's own services and extras, after its discounts and fees:
``Event2019.lnl_services_subtotal``, and for a 2012 event its total less one-off charges. Sub-rentals, one-off charges
and LNL's own gear rented out are left out. Pricing one show through the model costs a query for every service on it, so
:mod:`finance.activity` loads every price once and works the same figures out in memory; ``finance.tests.test_activity``
checks it against the model for every pricing path. A show's discounts and fees are shared out across the services and
extras they apply to, rounded so that each service, each category and each show adds up to the cent.

**Who the work was for** is the client type the rest of the app uses (``finance.models.client_type_answer``). An event
ticked LNL's own is LNL's own. Else it is what the category set on the event, or its client's, counts as. With no
category that says, a Workday fund marked as student organizations' (810 to start), on the event or else its client, is
a student organization, and any other fund is a department or an outside client billed at full rates. A show with none
of these cannot be placed. It is listed, but left out of the percentage below.

**The department and outside share** is the share of the value of LNL's work (and so of the wear on its gear) that
went to clients billed at full rates:

  departments and outside clients / (student organizations + departments and outside clients)

*Their share of what was charged* is the same sum over what each event's prices charge its client (``Work.charged``),
less its sub-rentals, which are passed on at cost and have a column of their own. The line under it gives the
share with that gear left in, which is what adding up everything on the bills gives. An SGA-funded show is charged only
its one-off charges and that gear, so this share is the larger of the two, and it is the one a count of income gives.
It is the one LNL quotes, so its tile comes first (the maintainer, 2026-12-28).
*Billed* is the latest bill, hired gear and all, and is not compared with either. Outside clients have a row apart from
departments once there are any.

It is worked out for the whole period and for each service. When some shows cannot be placed, the report says how far
they could move it, both ways.

**Terms** are WPI's own, typed in on the Secretary tab and read from :mod:`events.terms`, as the rest of the site reads
them: each counts from its first day of classes until the next begins, so a break goes with the term before it, A counts
from the day after E-Term 2 ends (orientation) and C from January 1. *Term and year comparison* shows every term whose classes
start in the chosen fiscal year or the year before, or the chosen year and the four before it. Which terms a fiscal year
holds is one function, ``finance.activity.terms_in``, which the charts ask too. Columns from before the first event on
file are dropped. Events on days no term is typed in for are counted under *No term*, so none goes missing.

The last column is the change from the same term a year earlier (``terms.year_before``), and while a term is still
running, only up to the same point in it, counted from each term's first day of classes (``terms.same_point``), so a
term half over is compared with the same part of the one before even when the two began on different days. With that
term not typed in there is no change column. By year, the change is from the same dates a year earlier. Each cell counts
events or adds up their service value. Under services it counts the events that used each one; under service tiers and
add-ons, how many were booked; and for sub-rentals, how many items were rented, or what they cost.

Milestones
----------

A ``Milestone`` is a day that explains a change in the figures, such as a new price list. Every chart of terms or years
draws a dashed line on it and names it in the words under the chart (``Answer.mark``). The list is edited in the admin
and starts empty. A chart gets them by giving its ``Answer`` the first and last day of each label (``spans``).

Choices that name real clients
------------------------------

``manage.py load_analytics_choices <file>`` loads what can't go in the repository, from a private file: a category for
each client named in it, and charge rules that go by a real name. A client that already has a category is left alone
unless ``--replace`` is given, and a rule whose pattern is there already is left as it is. ``--dry-run`` says what would
change and saves nothing. A file with a mistake in it saves nothing either, and the command says what is wrong. The top
of the command says what the file looks like.

Rules every chart keeps
-----------------------

- A chart has at most six series, except a heatmap. The smallest are added up as one, such as *Other*.
- Purple is for films and nothing else. What can't be placed (*Not classified*, *No term*, *Nothing booked*) is gray.
  *Nothing booked* is left out when value is counted, since it would always be zero.
- Groups that overlap are drawn as lines, never stacked: an event that books lighting and sound is under both, so a
  stack would add up to more events than there were. Service value by service does add up, so it is stacked.
- A figure for part of a term or a year says so (*B26 so far*). The tiles and the bars beside last year compare it with
  the same dates of last year. A chart of terms or years shows it beside whole ones, which is why it is labeled.
- No chart names an event or a person. Only the *Crew by person* report names people, behind a permission of its own. The totals count every event, but on a page narrowed to one client. A chart
  that names clients counts only the events the reader may see (``events.visibility.visible_to``) and says how many it
  left out.
- Under each chart, *Figures* opens a table of the same numbers and a link to them as a CSV file. A chart on a
  canvas can't be read aloud or copied, so the table is how a screen reader or a spreadsheet gets them.

Adding a chart
--------------

A chart is one function and one row in its tab's ``CHARTS`` (such as ``analytics/overview.py``). It needs no view,
template or script.

1. Write a function in the tab's module that takes what the tab's ``load`` returned and the ``Ask`` (today, the years,
   the choices, the term), and returns an ``Answer``: the labels, a ``Series`` for each line or set of bars, what the
   labels are (``first``), the unit (``COUNT`` or ``MONEY``), the shape (``STACKED``, ``LINES``, ``BARS``, ``RANGE`` or
   ``HEAT``) and ``covers``, the few words under the chart that say what it counts. A chart of terms or years gives its
   ``spans`` too, for the milestones.
2. Add ``Chart('its-key', 'Its title', the_function)`` to ``CHARTS``. ``wide=True`` gives it the page's whole width.
   The others stand two to a row, and the last of an odd run of them takes its whole row (``views._fill_rows``).
   ``all_years=True`` says it reads ``ask.years``.
3. Write one test for its sums in ``analytics/tests/``. ``test_tabs.py`` already checks every chart with no events, on
   invented events and for the number of queries.

A chart that offers a choice of its own makes a ``Choice``, gives ``Chart`` a function for ``selects`` that returns
``CHOICE.select(ask)`` in a list, and reads what was picked with ``CHOICE.of(ask)``. *Show* and *As* come by themselves
("What is on a chart, and percents"). Give the ``Answer`` its ``parts`` if it names only the biggest of its groups, and
its ``whole`` if it isn't a stack and its figures are part of something.

Another thing for Explore to count is a row in ``COUNTS`` (``charts.py``), and another way to split it a row in
``SPLITS`` (``charts.py``). A row says what it reads, and the tab's ``load`` loads that and nothing else. A split that
reads which services a show booked says ``booked=True``, so the shows older than last fiscal year are loaded with those
for it, one that reads something of the event's says what in ``related``, and one that names client categories says
``categories``. A count in ``MONEY`` gets their prices without being told, one that reads one-off charges or hired gear
says ``costs``, and one that is crew-hours says ``hours``. A count made of an event's services says ``in_services``: only
that can be shared out by service and stacked. Another *Per* is a branch in ``charts.columns``.

``static/js/analytics.js`` draws any answer with Chart.js, in the site's colors in both modes, and at once: a chart that
grows for a second makes every choice feel slow. A series names its color
as one of the site's tokens (``COLORS``, ``PURPLE``, ``GRAY``), never a written color. ``GRAY`` is
``--lnl-chart-quiet``, which is darker on a dark page so that last year's bars stay behind this year's. In a chart of
lines each series also has its own shape of point, in the drawing and in the legend, so no series is told apart by color
alone, and the points of a gray column (*No term*) stand apart in gray with no line running to them. The figures on an
axis keep room between them: up the side one at most every 36 pixels (``FIGURES_STEP``), and along the bottom at least
10 pixels from one to the next (``FIGURES_GAP``), so a short chart has fewer lines across it and not crowded ones.

A ``HEAT`` chart is a heatmap: a row for each label and a column for each series, shaded in the ``--lnl-heat-*`` tokens.
It is made of stacked bars, because the site's Chart.js (2.4) has no heatmap and a newer one can't share a page with it.
A ``RANGE`` chart takes its first three series as the low end, the median and the high end. A series that isn't
``drawn`` is only in the table and the CSV.

Each chart's card has the id ``chart-<key>``, and a chart's own form sends its choices to that id, so the page comes
back at the chart that was changed and not at its top.

Adding a tab
------------

1. Write a module like the others, with the six names listed at the top of ``analytics/charts.py``.
2. Add it to ``views.TABS`` under its key.
3. Add an address to ``analytics/urls.py``, named after the key.
4. Add a ``Tab`` to the *Analytics* area in ``data/navigation.py``.

``analytics/tests/test_tabs.py`` then checks it.

Adding a report
---------------

1. Write a function in ``analytics/reports.py`` that returns a ``Report``. One that covers the last few fiscal years
   takes the ``Ask`` and goes in ``by_year``, and its page has *Years* in the bar. One of a fiscal year or any
   dates takes the period and the ``Ask`` and goes in ``dated``, which adds the menu of years and reads the dates. Give
   ``dated`` a second function for any ``menus`` that have to stay as they are when the year changes (*Price list what-if* has
   two). Any other takes the ``Ask`` and returns an ``Opened``: the report, its menus and what was wrong with the dates
   asked for, if anything.
2. Add a ``Listed`` row to ``REPORTS``: its title, what it answers, what it covers and the function. ``permission`` is
   one more the reader has to hold, for a report not everybody with ``view_analytics`` should read.

``analytics/tests/test_reports.py`` then checks that it is listed, opens, downloads, asks for the permission and makes
no more queries as events are added.

Models
------
.. automodule:: analytics.models
    :members:

-----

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

The Services tab's charts
-------------------------
.. automodule:: analytics.services
    :members:
    :undoc-members:

-----

The Price list what-if report
-----------------------------
.. automodule:: analytics.what_if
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

The Explore tab
---------------
.. automodule:: analytics.explore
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
