# Analytics

Charts and reports for officers, a tab for each topic: *Overview* at `/db/analytics/` (how many events, when, who for and what they booked), *Timing* (when LNL is busy), *Clients* (who comes back and where), *Money* (what the work was worth, a typical event, hired-in gear), *Crew* (hours, who stays, chiefs and reports) and *Reports* (tables and a yearly workbook). Each tab of charts is a module; the top of `analytics/charts.py` says what one has to have, and the rest of it is what they share. `charges.py` says what each charge was for, `charge_views.py` is where a person sorts them, and `reports.py` and `workbook.py` are the Reports tab. The database holds only what people typed or chose to keep: milestones, the lists that sort charges, what somebody said a charge was for, what an hour of a volunteer's work is valued at (`HourValue`), and the reports somebody kept a copy of (`KeptReport`, which nothing reads to work a figure out).

**`docs/reference/analytics.rst` says how it works and how to add a chart, a tab or a report.** `docs/plans/event-analytics.md` has the decisions. Every phase in it is built, and no new tab, report or phase is until the maintainer asks for it. A small chart that helps the task at hand may be proposed and added.

## Rules

- **Never the ledger.** No Workday lines, entries, encumbrances or funding requests. No forecasting unless the maintainer asks.
- **`view_analytics` is enough to see billed amounts,** on purpose. Sorting charges takes `edit_analytics`. *Event activity* and *Student organizations and departments* open for `finance.view_subledger` too. A kept report opens for whoever kept it, and for people who may see hidden events and billing.
- **One answer for each figure.** Prices and client types come from `finance/activity.py`, fiscal years from finance, terms from `events/terms.py`, films from `events.models`. Never write a second copy of a rule finance or events already has. Where a rule exists, call it or link to its page.
- **Nothing imports analytics.** Analytics may import events and finance, projection's models for the training chart, and what the whole site shares (`data`). Where events has to tell analytics something, it sends a signal and analytics listens.
- **A figure's events are one link away.** A chart of years or terms links each to the *Events* report (unless it counts something else, and says `events=False`), and a report's row can (`reports.events_address`). That list is narrowed by the same choices as the tabs, by the same names in the address.
- **Drawing a page never writes,** and a person's choice is never overwritten by a rule or a load, unless someone runs `load_analytics_choices --replace`.
- **Read a list's boxes and `purpose`, never its name.** A name is only ever a label on a chart.
- **No real names in the repository.** Tests and docs use invented names and figures.
- **Totals count every event. Anything that names a client counts only what `events.visibility.visible_to` returns for the reader,** and says how many it left out. No chart names an event or a person.
- **A new chart is a function and a row in its tab's `CHARTS`** (`overview.py`, `timing.py`, `clients.py`, `money.py`, `crew.py`), never a view, a template or a script of its own. Its drawing, table and CSV all come from the `Answer` it returns. Mark it `all_years` if it reads `ask.years`.
- **Purple is for films only.** A series names its color as a token (`COLORS`, `PURPLE`, `GRAY`). What can't be placed is gray.
- **A report says what LNL did; finance's say what money moved.** One is a function and a row in `REPORTS` (`analytics/reports.py`). A report about bills or payments is finance's. Two here show bills beside the work: the *Billed* columns of *Student organizations and departments*, and the bills below zero in *To check*.
- **Groups that overlap are lines, never a stack.** A stack has to add up to the whole.
- **A menu sits with what it changes:** at the top of a tab when it changes every chart there, else on its chart. The page is drawn again as soon as one is picked, in place and without a reload (`go` in `analytics.js`), so a choice is still a name in the address and nothing else.
- **The page asks the database no more as events are added.** The tab's `load` reads everything once and every chart gets the same. *Crew* is the exception: each part is read once, when a chart first asks for it (`crew.py`). The tests loop over the tabs and reports to check it.
