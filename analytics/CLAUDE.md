# Analytics

Event analytics: what LNL did, who for, what it was worth and what was hired in, read from events and finance's bulk prices. **`docs/reference/analytics.rst` is the source of truth**, and `docs/plans/event-analytics.md` is the plan it is built from. Any change to how analytics works updates the reference page.

## Rules that are easy to break

- **Never the ledger.** Analytics reads events, bills and finance's price sums (`finance/activity.py`), never Workday lines, entries, encumbrances or funding requests. Margin and what was received stay on finance's Events report.
- **One answer for each figure.** Prices come from `finance/activity.py`, client types from `finance.models.client_type_answer`, fiscal years and money from finance's helpers. Never write a second copy of a rule finance already has: two copies are two answers the day one changes.
- **Nothing imports analytics.** Events and finance stay unaware of it. Where events has to tell analytics something, it sends a signal (`events.copying.line_copied`), and `analytics/signals.py` listens.
- **A person's choice is never overwritten.** A classification saved on a page is `hand`, one accepted as it was is `reviewed`, a client type set on the client's page is `hand`, and so is one event's own type, set on the event's page. No rule, command, signal or load touches them.
- **Drawing a page never writes.** A line with no classification is classified in memory for the page. Rows are written by the signals, the commands, or a person saving a page.
- **Read a list's boxes and `purpose`, never its name.** Charge kinds, equipment types, client types and rules are edited in the admin.
- **No real names in the repository.** Client types, events left out and rules that name a real event or client are loaded by `load_analytics_choices` from a private file. Tests and docs use invented names.
- **Totals count every event; tables that name events filter them** with `events.visibility.visible_to`.
