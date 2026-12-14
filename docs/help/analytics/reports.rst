==================
What LNL did
==================

The **Analytics** tab at the top of the page is about the work LNL did and who it was for, not the money in the books.
It reads events and their prices, never the Workday ledger. You need the *See event analytics* permission; officers who
can see the finance books have it.

======================================  ==================  ===========================================================
Report                                  Covers              Use it for
======================================  ==================  ===========================================================
Trends                                  fiscal years        How each year compares: events held and booked, what they
                                                            were worth at full price, what clients were charged and
                                                            what SGA covered, by client type, by term and by service,
                                                            what one event costs, fall against spring, billing status
                                                            and the top clients.
Demand                                  fiscal years        When requests come and how far ahead, which clients are
                                                            new, what became of requests, the busiest weeks, days,
                                                            hours and moments, which buildings book what, films by
                                                            term, and what clients said in the survey.
Crew                                    fiscal years        How much work the crew did each term and how many people
                                                            did it, how the work is shared, whether newcomers stay,
                                                            who is coming up, crew chiefs and their reports, check-in
                                                            and projection.
Rentals                                 fiscal years        What was hired in, by sort of gear and year, from whom,
                                                            and whether buying it would pay for itself. Also LNL's
                                                            own gear rented out and the extras booked.
Events                                  fiscal years        Every event, one a row, with its figures and whether it
                                                            counts. Filter by client type, service or status.
Charges                                 fiscal years        Every rental, one-off charge and multi-bill charge, with
                                                            what it was for and who decided that.
Student organizations and departments   a fiscal year, or   The value of LNL's work for each kind of client at full
                                        any dates           rates, whether billed or not, service by service: the
                                                            *external wear percentage*.
Event activity                          terms or years      What LNL is doing more or less of, term over term or year
                                                            over year: who for, which services and which clients.
======================================  ==================  ===========================================================

**What counts.** An event counts unless it was called off, its kind doesn't count in stats (tests and placeholders), or
it was left out of analytics. The pages count events held and booked; in the *Events* row, pick *And not confirmed
yet* to count requests too, and *Without LNL's own* to leave those out. *Students and departments* and *Event activity*
count only shows that have already run.

**Narrowing it down.** Every page has the same four boxes in the *Events* row: *kind of event* (movies only, say),
*building*, *SGA-funded* or not, and *program* once there are programs. They narrow every figure, chart, download and
the workbook to those events, and the title says *only ...* while one is on. Who stays and the pipeline's firsts are
about people over every year, so they don't change.

**The years.** Pick the first and last fiscal year. A year still running is marked "so far". On Trends, *Same stretch:
first ... days* compares every year up to that many days after July 1, so this year so far is set against the same
days of earlier years. It starts at today's.

**The change column** is the last year less the one before. While the last year is still running, it is given only on
the *same stretch* rows, because this year so far against all of last year would always look like a drop. The tiles at
the top say the same: under this year's figure, where it stood by today and where last year stood by the same day.

On Trends, *Client types* and *Service mix* show the latest year's table under a chart of every year. The earlier years'
tables are folded under their headings: click one to open it. Printing opens them all.

*Events by term* counts each term's events by client type, beside the same term a year earlier. A term still running,
still to come (its booked events only) or cut short by the years you picked has no change, so a part term is never set
against a whole one. *Full price per event* gives the median event and the middle half of events for each client type
and each kind of event, which a few big shows can't skew the way an average can.

**Demand.** *How far ahead* sorts events by the time between the request being recorded and the event. *Entered after
it started* means it was typed in afterwards, or came from the old system, so it has no lead time and isn't counted in
the short notice share. *What became of requests* counts every request, including the ones called off; who called one
off is only known for ones cancelled since the site started asking. The calendar is the last year you picked, a row a
week; grids like it shade each number by its size, darkest for the largest, and the number is always in the cell.
*Movies shown* are events of the movie kind; *projection at other events* is every other event with a projector.

**Crew.** Hours count on events whose kind counts toward member activation. Someone *worked* when they have hours or
checked in. An hours row with more hours than its event lasted plus three days is almost certainly typed wrong, so it
is left out and the page says how many; *To check* lists each with a link to the event's hours, where you can correct
it. *Who stays* follows the people who worked for the first time in a year into the years after. *Reports owed* are
the ones the Hall of Shame counts. **People**, under the Crew tab, lists everyone who worked in the years you picked,
most hours first, with their events, times as crew chief, reports, meetings and trainings; click a name for their
profile. Who to activate is still decided on the Secretary dashboard, linked from the page.

**Milestones.** A dashed line on a chart of years or terms marks a day that explains a jump or a drop, such as a new
price list. The line under the chart names each one. Add them in the Django admin, under *Analytics*, *Milestones*: a
day, a few words for the chart, and notes.

**Prices, not bills.** Every figure is what the events app prices an event at, frozen once it was quoted or billed. A
bill typed wrong doesn't change a year. *Full price* is before the SGA-funded rule; *charged* is what the client is
charged; the difference is what SGA covers. *Pass-through* is money passed on at cost: hired gear, its transport and
film rights.

**Hidden events** count in every total. A table that names events leaves out the ones you can't see, and says how
many.

*Event activity* has its own choices on the page: whether to compare terms or years, and whether to count events or add
up what the work was worth. *Student organizations and departments* covers the fiscal year you pick, or any dates in the
**From** and **To** boxes.

Who the work was for
--------------------

Every report that splits by client goes by the client's **type**. A client with a type set on its page (student
organization, department, external, LNL's own, or can't be placed) is counted as that. Otherwise the Workday fund on
the event, or on the client, decides: 810 is a student organization, any other fund a department. A client with neither
is *Not classified*. To place it, open the client's page and pick a type under *Client type*. That changes these
reports and finance's at once.

One event can count differently from its client, such as a department's show paid from the student fund. On the
event's page, in the *Billing* panel, *Counts as* says what the event counts as and why; *Change* under it sets a type
for that event alone, with a reason. Leave it at *As its client* for everything else.

Print or download
-----------------

Each report has **Download CSV** and **Print** at the top. The download has the same rows as the page.

**Workbook**, on Trends and Rentals, downloads the whole analysis for the years you picked as one Excel file. The
*Events*, *Charges*, *Services*, *Extras* and *Clients* sheets are the data; *Trends* and *Rentals & ROI* are formulas
over them. Change a client's type on the *Clients* sheet, or a purchase price, upkeep or share in a yellow cell, and the
summaries follow. Changes in the file don't go back to lnldb: to keep one, make it on the site. *Read me* explains each
figure.

Classifying (officers who classify for analytics)
-------------------------------------------------

All of this is under the **Classify** tab, one view for each job. **Events** and **Charges** have a find box over the
table, and so do *Review lines* and *Clients*.

- **To check** lists what makes the figures less trustworthy, each with a button to where it is fixed. What is all
  clear is listed once at the bottom.
- **Review lines** lists the charge lines worth a look. *Accept* says the rules got a line right. Change its kind, sort
  of gear or vendor first and the same button says *Save* and keeps your choice. Either way the rules never change that
  line again.
- **Split** a mixed package (one line for several sorts of gear) into amounts for each sort. What is left to place
  updates as you type. If the amounts don't come to the line's total, say why and it saves anyway.
- **Clients** shows each client's type and where it came from. Pick a type and *Save types*, which stays at the foot of
  the screen; several at once is fine.
  A type loaded from the old spreadsheet says so until you tick *This is right* or change it. The type changes the
  finance reports too.
- **Rules** decide what a new line is. *Preview* shows what a new or changed rule would change before you save it.
- **Equipment** holds what buying each sort of gear would cost, for *Buy or rent* on the Rentals page.
- **Leaving an event out**: on the event's page, the *Analytics* box. Give a reason. For a test or a joke, change the
  event's kind instead, so it leaves finance's figures too.

