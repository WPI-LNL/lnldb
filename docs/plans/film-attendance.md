# Film attendance and cost per attendee

**Status:** planned 2026-12-29, nothing built. The maintainer answered the open questions the same day. Four small decisions are still proposed (A2, A5, A10, A11), and "Open" lists what is left.

## What was asked

How many people came to each film, and what each film cost for each person who came, so exec can see which films are worth running. This is the film attendance that `event-analytics.md` (C4), `analytics-review.md` (R3) and `maintainer-answers.md` left waiting.

## What is there today

- **No attendance for films.** Meetings have attendance and crew have check-in. A film night (`projection.Night`) holds only its event, its film showing and its MyWPI link. People check in on MyWPI (CampusGroups), and that count never reaches LNLDB.
- **An expense can name an event, and no film expense does.** `ParsedTransaction.linked_event` is on both sides of the ledger, and `finance.calculators.costs_of` adds up an event's costs for the event and group pages. In practice the Treasurer settles film costs to the *Films Expenses* spend category and leaves the event empty, so a film's cost can't be read from the books.
- **Film money comes out of a funding request, or possibly a budget** (maintainer, 2026-12-29). So a film cost's entry already names a request's line or a budget line, and SGA pays for it.
- **Rights are bought for a run, not a night.** A `FilmShowing` is one run of a film, with its nights. The cost belongs to the run.
- **Analytics may not read this.** It shows the ledger only as yearly totals worked out by finance (S3 of `analytics-before-snipe.md`).

## Decisions

| # | Decision | Who and when |
|---|---|---|
| A1 | **Attendance is one typed number on a night:** `Night.attendance`, a whole number that may be empty. Empty means nobody has counted, 0 means nobody came. It is typed from MyWPI's check-in count. No upload, no CampusGroups API. Nothing is added to the events models (C4 of `event-analytics.md` holds). | Maintainer, 2026-12-29 |
| A2 | **Attendance is never public.** `/films/` doesn't show it. A test holds that. | Proposed |
| A3 | **Two kinds of people type it:** whoever may change a film showing (`projection.change_filmshowing`), on the film showing's page, one box beside each night that has started; and the night's crew chief, from that night's event page. Both save through `film_showings.py`, as every change to a night is. Who the chiefs are is `events/crew.py`'s to say. The event page only links to projection's own small form, so `events` still never imports `projection` (F3 of `films.md`). | Maintainer, 2026-12-29 |
| A4 | **A film's costs are linked to the film showing itself:** `ParsedTransaction.linked_film_showing`, to `projection.FilmShowing`, `PROTECT`. It is expense routing: revenue never carries it, and a refund takes it from its purchase. An entry names an event or a film showing, never both. Chosen over linking to any one night, which would have needed no new column but would have put a run's rights on one night's event. | Maintainer, 2026-12-29 |
| A5 | **What a film showing cost is the entries linked to it, plus the entries linked to any of its nights' events** (a console hired for one night). One function in `finance/calculators.py` works it out, by the rules `costs_of` uses: what is paid and what is encumbered. Nobody else adds entries up. | Proposed |
| A6 | **A film cost is charged to its funding request line or budget line as any other spending is, and also names its film showing.** The two say different things: the line is who pays, the film showing is what it was for. Nothing about funding requests, budgets or their report forms changes. Since SGA pays, the cost never waits in *Event costs awaiting payment*: costs on SGA-paid funds don't wait today. The rare film cost on a fund that carries forward doesn't wait either, since nobody is billed for a film showing. | Maintainer, 2026-12-29 (the last sentence is proposed) |
| A7 | **Analytics may show a film showing's total cost,** beside the yearly totals it may already show: worked out by finance's function, never a line or an entry, and only to someone with `finance.view_subledger`. Attendance is not the ledger, so anyone with `analytics.view_analytics` sees it. Widens S3. | Maintainer, 2026-12-29 |
| A8 | **Cost per attendee is the film showing's cost over the people at all of its nights.** It is `?` while any night that was held has no count, since part of a count would make the film look dearer than it was. A film showing with no night held yet shows a gray dash. | Maintainer, 2026-12-29 |
| A12 | **The cost is everything the film cost to show, whoever paid:** SGA, LNL's own money or a client. One figure. No column for SGA's part, and nothing a client paid is taken off. | Maintainer, 2026-12-29 |
| A13 | **The number typed is the best count of who came:** MyWPI's check-in count, raised by hand when more were counted in the room. The help page says so. | Maintainer, 2026-12-29 |
| A9 | **This fiscal year is filled in by hand, and no earlier one:** this year's films get film showings, their counts typed from MyWPI, and this year's *Films Expenses* entries linked. Earlier years stay as they are. Nothing links an entry by itself (`finance/CLAUDE.md`, "Pre-fill aggressively, never decide"). | Maintainer, 2026-12-29 |
| A10 | **The settle form may suggest the film showing,** when a film showing's title is in the line's memo, or in the name of the funding request line the memo names, and one of its nights is near the line's date. It fills the box with its caption and never saves. No supplier names in code. | Proposed |
| A11 | **Costs that belong to no one film stay unlinked** (popcorn for a term, a box of posters' tubes). The analytics page says how much of the year's *Films Expenses* is linked to a film, so nobody reads the per-film figures as the whole cost of running films. | Proposed |

## How it fits together

```
MyWPI count --typed--> Night.attendance ---------------------+
                                                             +--> analytics: Films tab
Workday line --settled--> entry.linked_film_showing --+      |    (cost per attendee)
                          entry.linked_event (a night)+--> finance.calculators
                                                           (one film showing's cost)
```

- `projection` gains one field. It still imports nothing from finance but the one function its page calls, as the event page calls `costs_of`.
- `finance` gains one column that points at `projection.FilmShowing` by name. Its migration depends on projection's. This is new: finance has depended only on events until now, so `docs/develop/architecture.rst` says so.
- `analytics` gains a tab that reads attendance from projection and the cost from finance's function.

## Phases

One phase at a time, then stop for review.

### Phase 1: attendance

- `Night.attendance` and its migration (new file, checked with `check-migration`).
- The box on the film showing's page (A3), with `data/since_opened.py` and `KEEP_OTHERS = True`, since two people can have the page open. The page shows each night's count and the run's total. The Films list shows the total.
- The crew chief's way in (A3): a night's event page shows the count and, to its chiefs, a link to a one-box form in projection. Tests: a chief of another night is refused, and so is a crew member who isn't chief.
- A test that `/films/` never shows it (A2).
- `projection/devdata.py` gives the sample night a count. `docs/reference/projection.rst` and the help page for films say how to type it.
- No cost anywhere yet. This phase is useful alone: attendance by film.

### Phase 2: the link

- `linked_film_showing` on `ParsedTransaction` (A4): the column, the constraint that an entry names an event or a film showing and not both, the same rule in `clean`, `EXPENSE_FIELDS` and `REFUND_INHERITED`.
- Every form that has *Linked event* gets *Linked film showing* beside it: settle, edit, split, encumbrance and the PO queue (`finance/forms/`, `finance/purchase_orders/`). The ledger gets it as a column, a filter and in its download; the entry's page and the admin show it.
- `finance.calculators`: the function of A5.
- The film showing's page gets a *Costs* panel, drawn and shown to the same people as the event page's.
- A film showing with costs can't be deleted (`PROTECT`): the delete page says why and doesn't crash.
- The books file (`finance/books/format.py`): a column for it. To settle while building: how the file names a film showing, since it carries events and not film showings today. Its own small file is the likely answer.
- Balances, funding requests, budgets and the two report forms are not touched (A6). Tests say an entry can name a funding request line and a film showing together, and that a film showing's cost counts against its fund at once.
- `finance/devdata.py` links one invented film cost. `docs/reference/finance.rst`, the Treasurer's guide and `architecture.rst` are updated. `tests/test_odd_data.py` gets a film showing with no nights and one with costs and no count.
- Both migrations are checked on MySQL and back.

### Phase 3: the Films tab in analytics

- A *Films* tab (`analytics.view_analytics`): one row for each film showing of the year picked, with its nights, attendance, and, for someone with `finance.view_subledger`, cost and cost per attendee (A8). A Projection page, so its rows carry the purple bar.
- Tiles: people this year, films shown, average a night, and for the books' readers the year's cost per attendee and how much of *Films Expenses* is linked (A11, from finance's yearly total).
- One chart to start: attendance by film, in order of date. More when asked.
- The list asks the database no more as it grows (`assertQueriesHold`).
- The rule changes in the same commit (A7): the root `CLAUDE.md`, `analytics/CLAUDE.md`, `finance/CLAUDE.md`, `DESIGN.md` if a piece is new, S3 in `analytics-before-snipe.md`, R3 in `analytics-review.md` and `docs/reference/analytics.rst`.

### Phase 4: the suggestion

- A10, in `finance/suggestions/`, with its tests. Built before the back-fill, since it saves most of the typing there.

### Phase 5: this year, by hand

After the deploy, since production has no film showings until then. No code.

1. The Head Projectionist makes a film showing for each of this fiscal year's films (*New film showing* from an event already attaches its nights).
2. They type each night's count from MyWPI.
3. The Treasurer filters the ledger to this year's *Films Expenses* and links each entry to its film showing, or leaves it unlinked if it was for no one film.
4. Check: the Films tab's *linked* figure accounts for the year, and no film that was held shows `?`.

## Left out

- Reading CampusGroups, by file or by API (A1). Come back to it only if typing the number becomes a chore.
- Attendance for events that aren't films.
- What a film brought in, and who paid for it (A12). A film with a client is still billed through its events, and the tab shows cost only.
- Cost for each night. Rights don't split by night.
- Any year before this one (A9).
- Any forecast of attendance or cost.

## Open

- **The proposed rows** (A2, A5, A10, A11 and the last sentence of A6) are built as written unless the maintainer says otherwise before their phase.
- **How the books file names a film showing,** settled while building Phase 2.

## Progress

- 2026-12-29: planned. Nothing built.
- 2026-12-29: the maintainer answered the open questions: film money comes out of a funding request or a budget (A6), the cost is one figure whoever paid (A12), the count is the best count of who came (A13), a night's crew chief may type it too (A3), and cost per attendee waits for every held night's count (A8).
