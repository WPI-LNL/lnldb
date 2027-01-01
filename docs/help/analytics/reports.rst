==============================
Print or Download What LNL Did
==============================

The *Reports* tab of *Analytics* has the same figures as :doc:`the charts <charts>`, and more, as tables to print or to
open in a spreadsheet. They say what LNL did. For what was billed, paid, spent or owed, see :doc:`Finance's reports
</help/finance/reports>`.

.. caution::
    **Permission Required:** See analytics

    Officers have it. Anyone who can open finance's reports can also open *Term and year comparison* and *Work by client
    type*.

-----

The Reports
-----------

======================================  =====================  =======================================================
Report                                  Covers                 Use it for
======================================  =====================  =======================================================
Term and year comparison                terms, or five fiscal  This term against the same term a year before, or year
                                        years                  against year: events or service value by client type,
                                                               service, tier and add-on, and client, with the change.
Work by client type                     a fiscal year, or any  What our work for each side was worth, whoever paid, and
                                        dates                  the share that went to departments and outside clients,
                                                               of the work and of what was charged.
SGA-funded events by client             a fiscal year, or any  Everything about SGA-funded events on one page: how many,
                                        dates                  who for, what the work was worth, what was not charged,
                                                               hired gear and crew-hours.
SGA-funded vs. not, by year             any years in a row     How many events SGA funded and how many it did not, and
                                                               the service value of each, year by year, with each
                                                               one's share. It has the same menus as the tabs.
Event list                              a fiscal year, or any  The events behind a figure, each with its client, kind
                                        dates                  and service value. It has the same menus as the tabs.
Price list what-if                      a fiscal year, or any  What our events would come to on another price list. See
                                        dates                  below.
Clients by year                         any years in a row     Every client, with its events and what they were worth
                                                               each year, with its client type. *Show* keeps only the
                                                               ones with an event in the last year, or the new ones.
                                                               Type in *Find a client* to jump to one.
Sub-rentals and other charges           any years in a row     What sub-rentals cost, by sort of gear, and every
                                                               charge by what it was for.
Crew hours and reports                  any years in a row     Hours, people and crew chief reports, by year, department
                                                               and term, and projectionist training. Nobody is named.
Crew by person                          any years in a row     Everyone who worked, by name: hours, events, times as
                                                               crew chief, reports written and meetings attended. Only
                                                               for people allowed to see analytics by person.
Records to check                        any years in a row     Records that are probably wrong. Click one to open it and
                                                               put it right. See below.
======================================  =====================  =======================================================

You rarely open *Event list* from this list. Click a year or a term on a chart, or under *Figures*, and it opens on
the events that bar counted, narrowed the way the tab was. A row of *Work by client type* leads to
its events the same way. An event you can't see is counted and not named. Narrowed to one client, the list has only the
events you can see.

#. Click a report's name, or `View`.
#. Pick what it covers. A report of several years has *Years* in the bar under the tabs, as the tabs do, and opens on
   the years you had there. *Event list*, *Clients by year* and *SGA-funded vs. not, by year* have the tabs' other
   filters in the bar too. For *Work by client type*, *SGA-funded events by client*, *Event list* and *Price list
   what-if* you pick one fiscal year, or type two dates instead, then click `Show`.
#. A report that shows service value has a *Service value* menu. It opens *With rental fee*, which adds LNL's fee on
   an event's sub-rentals, as the charts do. Pick *Without rental fee* to leave it out. The headings say which you are
   looking at, on the page, in print and in the file.
#. Click a column's heading to sort its table by that column, and again to turn the order round. An arrow marks the
   column in use. A line that stands for events you can't see stays last.
#. Click `Print`, or `Download CSV` for a file a spreadsheet can open. Both are in the order on the page. To save a PDF, print and choose *Save as PDF*.


Try Other Prices
----------------

*Price list what-if* prices a year's events again on another price list, so you can see what a change in prices would do before
anyone is charged it.

#. Open *Price list what-if* and pick the year of events, or type two dates.
#. Pick a *Price list*.
#. To try the same list with services and extras a little higher, type a number in *Percent on top*. ``3``
   adds 3%.

*Now* is what the events come to at the prices they have, and the next column is what they would come to. *Change for
clients* leaves out SGA-funded events and LNL's own, because nobody is charged for our work on those. Sub-rentals and one-off
charges aren't in any of it, since they cost the same on every list.

*Largest changes* lists the events that move the most. *Prices to look at* lists what the new list has no price for, or
has at $0 when it cost something before. Check those first: one missing price can hide a change.

**To try next year's prices:** in the admin, duplicate the price list, change the copy and leave *Used for new events*
unticked. Then pick the copy here. Nothing is charged by it until somebody ticks that box.

Only events on a price list can be priced again. Those from before FY26 were on none, and a line at the top says how many
were left out.


Keep a Copy
-----------

A report is worked out again every time it is opened, so its figures move when somebody fixes an event or a price. To
keep the figures you gave somebody:

#. Open the report and pick what it covers.
#. Click `Keep a copy`.

The copy is listed under *Kept copies* on the *Reports* tab, with what it covers, the day and who kept it. `View` opens
it with the figures as they were that day, and `CSV` downloads the same figures. At the top of the copy,
`See the report with today's figures` opens the report itself. `Delete` removes the copy for good and leaves the report
alone. You can delete the copies you kept, and an officer can delete any copy they can open.

.. note::
    You see your own copies. You see somebody else's only if you can see hidden events and events' billing, because
    theirs may show both. In the admin, under *Kept reports*, a copy can be given a note, which shows under its name
    here, or deleted.


What to Check
-------------

*Records to check* lists what makes the figures wrong. Only a person can put these right:

- **Over, and nobody confirmed them:** events that are over and were never confirmed. They are in none of the charts.
  Confirm or cancel them.
- **No client type:** events whose client can't be placed. Give the client a
  :doc:`category </help/events/client-categories>`.
- **Worth far more than a typical event:** more than 20 times the usual event of its kind. Often one quantity typed
  wrong, and one such event bends every chart of the years it is in. Open it and check what was booked.
- **Clients in no category:** their events go by the Workday fund, or can't be placed at all.
- **Held, and no hours in:** events that needed crew and have nobody's hours. Crew-hours are too low until they do.
- **Far more hours than the event lasted:** probably a typing mistake. The hours are left out until they are fixed.
- **Equipment types with no purchase price:** *Buy or rent* can't say when buying one would pay off.
- **A bill below zero:** shown only if you can see events' billing.


The Excel Workbook
------------------

*Excel workbook* is an Excel file with everything the charts and reports are worked out from. Click `Excel` and pick
how many years. Its sheets:

- *Events*: a row for each event held, with its client, client type, kind, building, room, term and date, every part of
  its price (service value, rental fee, one-off charges, sub-rentals, gear rented out), what was charged, not charged
  and billed, how far ahead it was put in, and its crew as counts: hours, people, crew chiefs and reports written.
- *Services*: each service and extra an event booked, with its value and its price before discounts and fees.
- *Charges*: every sub-rental and other charge, with what it was for.
- *Clients*: each client, with its first year on file and its events and service value each year.
- *Crew hours*: each department's hours and people on each event, and what the hours are worth.
- *Booked*: the confirmed events still to come.
- *Members*, *Training* and *Milestones*: the counts of members, the people in each training and the days marked on the
  charts.

Nobody is named in the file.

*Summary* and *Buy or rent* add up the other sheets, so they follow what you change:

- On *Clients*, pick another type for a client.
- On *Buy or rent*, change a yellow cell: the price to buy something, its yearly upkeep, or how much of the hiring it
  would replace.

Service value in the workbook always has the rental fee in it, and its headings say so. The fee is in a column of
its own on *Events* as well.

Nothing you change goes back to the site. *Read me* says how the figures are worked out.

An event you can't see on the site is in the workbook without its name or client, so the totals still hold.

`Last Modified: December 31, 2026`
