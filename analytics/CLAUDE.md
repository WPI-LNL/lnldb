# Analytics

Charts for officers, a tab for each topic: *Overview* at `/db/analytics/` (how many events, when, who for and what they booked), *Timing* (when LNL is busy), *Clients* (who comes back and where), *Money* (what the work was worth and a typical event) and *Crew* (hours, who stays, chiefs and reports). Each is a module; `analytics/charts.py` has what they share. It reads events and their prices and keeps nothing in the database.

**`docs/reference/analytics.rst` says how it works and how to add a chart.** `docs/plans/event-analytics.md` has the decisions and the phases still to come. No later phase is built until the maintainer asks for it.

## Rules

- **Never the ledger.** No Workday lines, entries, encumbrances or funding requests. No forecasting.
- **One answer for each figure.** Prices and client types come from `finance/activity.py`, fiscal years from finance, terms from `events/terms.py`, films from `events.models`. Never write a second copy of a rule finance or events already has. Where a rule exists, call it or link to its page.
- **Nothing imports analytics.** Analytics may import events and finance. Where events has to tell analytics something, it sends a signal and analytics listens.
- **Drawing a page never writes,** and a person's choice is never overwritten by a rule, a command or a load.
- **Read a list's boxes and `purpose`, never its name.** A name is only ever a label on a chart.
- **No real names in the repository.** Tests and docs use invented names and figures.
- **Totals count every event. Anything that names a client counts only what `events.visibility.visible_to` returns for the reader,** and says how many it left out. No chart names an event.
- **A new chart is a function and a row in its tab's `CHARTS`** (`overview.py`, `timing.py`, `clients.py`, `money.py`, `crew.py`), never a view, a template or a script of its own. Its drawing, table and CSV all come from the `Answer` it returns.
- **Purple is for films only.** A series names its color as a token (`COLORS`, `PURPLE`, `GRAY`). What can't be placed is gray.
- **A report says what LNL did; finance's say what money moved.** One is a function and a row in `REPORTS` (`analytics/reports.py`). Anything read from the ledger, a bill or a payment is finance's.
- **Groups that overlap are lines, never a stack.** A stack has to add up to the whole.
- **A menu sits with what it changes:** at the top of a tab when it changes every chart there, else on its chart. The page is drawn again as soon as one is picked.
- **The page asks the database no more as events are added.** Load once with `charts.load` and pass the same list to every chart. The tests loop over `CHARTS` to check it.
