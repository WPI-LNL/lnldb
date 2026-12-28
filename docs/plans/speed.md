# Speed

Status: **done.** Built 2026-12-24 on branch `speed` and merged into `claudes-plan`. Reviewed by the maintainer 2026-12-28.

## What was asked

Go over the whole site in depth and make it feel fast, on a poor connection too, without changing what anything does. The calendar was named as slow.

## How it was measured

Three ways, each on a copy of the database, never the real one. The figures below are from a developer's machine, so read them against each other and not as what production does.

- **On the server.** One page of every view the menus and their links reach (129 views), asked for twice, with the time, the queries and the size of each, and any query that writes.
- **In a plain Chrome**, with no debug toolbar: when the first byte, the first paint and the finished page came, on a fast line and on a poor one (400 ms each way, 400 kbit/s), on a second visit.
- **In the browser built into the editor**, on the dev server, which is how the pages are usually looked at while working.

## What was found

1. **The server is not what is slow.** Every page answers in under 0.4 s and all but about twenty in under 0.1 s. The slowest are long lists and the finance dashboard.
2. **In a plain Chrome a page paints in 60 to 270 ms** on a fast line. On a poor line nearly all of the wait is the line itself: the first byte at 400 ms, the paint about 100 to 150 ms later.
3. **The calendar made two trips.** The page came, then its script asked the feed for the events, so they showed one request later: about 0.5 s later on a poor line.
4. **The Year view takes about half a second in Chrome.** FullCalendar lays out a year of events in most of that time by itself. Our code added a layout for each academic break it drew, which turned out to cost little there.
5. **Most of what feels slow while developing is the dev setup, not the site:**
   - The debug toolbar makes a page take two to three times as long on the server.
   - Templates were read and parsed again for every request with `DEBUG` on, which was a third of an event page's time.
   - The dev server listens on `127.0.0.1` only, and Windows tries IPv6 first for `localhost`, so each new connection waits about 0.2 s.
   - The editor's built-in browser runs page scripts that change the page a lot about four times slower than Chrome does (the Year view took 1.5 s there and about 0.5 s in Chrome).
6. **No page writes when it is only opened**, other than two finance pages that remember the fiscal year and side in the session from their address.

## Decisions

- **S1. The calendar's first months come with its page.** `events.cal.opening` gives what the feed would answer for the month the page opens at and the one either side, and the script takes them as if it had asked. It checks they were asked for the same choices it would ask for, and asks the feed as before for anything else. The feed's own code moved into two functions the feed and the page both call, so they cannot disagree.
- **S2. Pages are fetched as the pointer reaches their link**, by the browser's own speculation rules in `base.html`. Only links that are safe to ask for unasked: the menus and tabs, the way back, and a record's name in a list. Not a download, and not a link that changes a remembered choice. A script that did the same for other browsers was decided against: it needs the page kept in the browser's cache for a while, and a page kept there can be shown stale after a save.
- **S3. Parsed templates are kept with `DEBUG` on too.** `runserver` lets go of them when a template is saved.
- **S4. A day's width is measured once for a whole drawing of the calendar**, not once for each break.
- **S5. Long lists were left as they are.** The largest pages are lists of hundreds or thousands of plain rows (a person's own events, people not sorted yet). Each row is small and the page is compressed. Cutting them into pages would change what the page does.
- **S6. The finance dashboard was left as it is.** It asks 116 queries and takes about 0.2 s. Some are asked twice, but they work out money, and the gain is small.

## Figures

In a plain Chrome, the old code and the new timed one after the other:

| | Before | After |
|---|---|---|
| Calendar, events drawn, poor line | about 1,080 ms | about 680 ms |
| Calendar, events drawn, fast line | about 140 ms | the same |
| Requests before the calendar's events show | 2 | 1 |
| A tab the pointer rested on, first paint, poor line (Chrome, Edge) | about 500 ms | about 30 ms |
| A tab the pointer rested on, first byte, fast line (Chrome, Edge) | 23 ms | 5 ms |
| The Year view | about 0.55 s | the same |
| Any other page | 60 to 280 ms to paint | the same |
| An event page on a dev server (on the server) | about 150 ms | about 100 ms |

So what changed is a poor connection and a dev server. On a fast line the pages were already quick, and they are as quick now.

- **S7. The debug toolbar is off unless asked for** (the maintainer's choice, 2026-12-24): it loads only with `DEBUG_TOOLBAR=1` in the environment.
- **S8. A dev server on Windows is started with `--ipv6`** (the maintainer's choice, for their own machine): `localhost` then connects at once. This is in the developer's own launch settings, not in the repository.

## Open

- Production itself was not measured, and won't be: the maintainer doesn't need it (2026-12-28). `docs/develop/deploy.rst` still has the two Apache settings (compressing, and keeping the styles and scripts) that matter most there.

## Progress

- 2026-12-24: measured, and S1 to S4 built. Checked in a plain Chrome: the calendar asks the feed only for the months either side of what it came with, and a tab the pointer rested on opens from the copy already fetched. The editor's built-in browser does not fetch ahead, so that part can only be seen in Chrome or Edge.
- 2026-12-24: S7 and S8, after asking the maintainer. The whole suite passes but for the three tests that always fail on Windows.
- 2026-12-24: a fault S1 brought, found and fixed in the fourth deep review. The months a page comes with hold their neighbors' entries too, so a phone's calendar list drew a break that was already over on the 1st of the month: the list moves a break that began before its first day to that day, and now leaves one that ended before it where it was (`asStretch` in `static/js/lnl-calendar.js`, with a test in `data/tests/test_front_end.py`).
- 2026-12-25: a fault S2 brought, found and fixed in the fourth deep review's speed sweep. Chrome keeps a page it fetched ahead and shows it at the press, so a tab the pointer had rested on, opened after a save made in place (settling a line in the queue), showed the page from before the save. Every answer to a save now tells the browser to drop what it fetched ahead (`data.middleware.DropFetchedAheadMiddleware`); checked in Chrome that the tab is then asked for again. The same sweep went over every link the rules match on 95 pages: none writes, sets a cookie or is a download.
- 2026-12-25: two things said above are no longer so, after the same sweep. Finding 6: the two finance pages write the year and the side to the session only when the choice changes (`finance.filters.get_filter_state`), so no page writes when it is only opened. S6: the dashboard was gone over after all, with every finance page, report and CSV compared before and after: it asks about 95 queries where it asked 116, because a statement's unpaid bills are found only by the pages that show them. S5 stands, but finance's long lists (the ledger, the Events tab, the Billing page and every report's rows) are sent without the template's indentation, which was three fifths to three quarters of each. Also from the sweep: a page of the queue looks up what its lines could be about once (38 queries where it asked 62), and a long list of events loads its clients, hired gear and bills as plain lists (the Events tab for every year took 2.6 s on the server and takes 2.0 s). `docs/reference/finance.rst` has how, under "A page of the queue is drawn and looked up at once" and "Plain lists for a long list of events".
