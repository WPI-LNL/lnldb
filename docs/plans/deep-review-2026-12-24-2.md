# Deep review, fourth pass (2026-12-24)

Status: **under way.** Asked for by the maintainer once the speed pass was merged: the whole site, every app, as deep as it goes. The three passes before it (`deep-review.md`, `deep-review-2026-12-21-2.md`, `deep-review-2026-12-24.md`) and the two bug sweeps are merged, so this one does not report what they fixed or left alone on purpose, and spends its time on what they did not reach.

On `claudes-plan` itself, at the maintainer's request, and not on a branch of its own. It starts from 98a5104a. `claudes-plan` was ahead of GitHub and not behind it, so the local branch is the base.

Security findings are in `deep-review-2026-12-24-2-private.md`, which git does not track.

## How it is run

Eight readers, one for each part of the code, in every sweep. Each reads everything in its part, proves what it finds, fixes it with a test, and hands back what it could not decide.

| Part | What it holds |
|---|---|
| Events, the rules | `events` models, workflow, visibility, prices, crew, groups, copying, calendars' entries, jobs |
| Events, the pages | `events/views`, forms, the event templates and scripts |
| Finance, the books | `finance` models, calculators, balances, activity, importing, the queue |
| Finance, the pages | `finance/views`, reports, budgets, forecasts and their templates |
| Analytics and what goes out | `analytics`, `api`, `pdfs`, `emails` |
| People | `accounts`, `members`, `access`, `devices`, `slack` |
| Meetings and projection | `meetings`, `projection`, `inventory` |
| What every page shares | `data`, `helpers`, `lnldb`, the base templates, the stylesheets and scripts, `tools` |

## Progress

- Baseline (98a5104a): 4,285 tests, with only the three that always fail on Windows (two need WeasyPrint, one is about path separators). `flake8 --select F,E722` clean. `makemigrations --check` clean.
- Sweep 1, UI: done. 4,365 tests, the same three failing. The docs build with their one known warning. No migration.
- Sweep 2, speed: done. 4,494 tests, the same three failing. `flake8` clean, the docs build with their one known warning. No migration. Nothing ran on MySQL (no server on the review machine).
- Sweep 3, structure: done. 4,658 tests, the same three failing. `flake8` clean, the docs build with their one known warning. No migration.
- Sweep 4, documentation: done. 4,665 tests, the same three failing. `flake8` clean, the docs build with their one known warning and no broken source link (262 before). No migration.
- Sweep 5, security: done. 4,743 tests, the same three failing and one skipped (it checks a file's mode, which Windows doesn't have). `flake8` clean, the docs build with their one known warning. No migration. The findings are in the private file beside this one, which is never committed.

## Summary

To come.

## Before merging

To come.

## Questions

The list so far, in the order found. It is numbered and put in order of importance when the review ends.

- **Fiscal year and partition pickers on pages they don't narrow.** Finance's filter bar says "Showing Projection money only" on the multi-bill list and records, the bill forms, the Budget and FR Report Forms, and shows on pages about one fixed thing (Close FY26 can show FY24 in the picker). Choices: hide the bar on pages that ignore it; make the multi-bill list follow the partition and year; leave. Recommend: hide on forms and records, make the multi-bill list follow. Left as it is.
- **Events on a paid multi-bill that also have a bill of their own never sent** sit under "Bills made but never sent" on Ready to bill. Take them off, or keep them and say why? Recommend: keep, with a few words. Left.
- **The admin's funding request page scrolls sideways** (ten columns of lines). Stack the lines, narrow them, or leave, since lines are edited on the site's own page? Recommend: leave. The Description box was made small.
- **A meeting that has started is under "Past meetings" until it ends**, so someone taking attendance finds it in the wrong half. Show it under "Coming up" until its end? Left.
- **Bulk add films, step two, on a phone:** the table scrolls sideways in its box and the ticks start off screen. Stack the rows? Left.
- **Clients or organizations, for a client's own people?** The Home tab is "My organizations" and the help pages say organization; the pages under it say "Client request", "Request a client", "Clients you own or belong to". Recommend: "organization" on everything under /my/, "client" for officers. Left (needs the tab row and help pages).
- **Owner or person in charge?** One person is called both. Recommend: "Owner" everywhere. "User in charge" is gone.
- **The 2025 invoice's font:** `font-family: 'Helvetica-Neue', 'Sans-Serif'`. In quotes, 'Sans-Serif' is a font's name and not the generic family, so a server without Helvetica Neue falls back to its default, likely a serif face. Write `sans-serif` unquoted? It changes how every client's invoice looks, and WeasyPrint cannot run on the review machine. Left.
- **A meeting notice's events table at 360px** wraps a long name a word a line. Drop Services onto a second line? Left.
- **Edit profile lets an officer save a blank first name**, though a complete profile needs one. Require it? Left.
- **After a failed save on Edit profile** the title and back link show the unsaved name. Worth fixing? Left.
- **Form box borders are about 1.3:1 on white**, where 3:1 is asked for a control's edge. Darken inputs and selects only (recommended), darken the border token everywhere, or leave? Left (every form's look).
- **A table of lines on a touch tablet** scrolls sideways and the remove X starts off screen. Stack up to 992px on touch (recommended), or leave? Left (the layout is documented).
- **Inline links on touch are 34px**, and the docs say 38px. Raise the padding (recommended) or correct the docs? Left.
- **The search box says "Search or go" between 992 and 1199px**, cut short. A shorter placeholder at that width? Left.
- **Dashboard card "Department vs student org"** now has four slices. "Clients by type"? Left.
- **Import's warning ends "Are you sure you want to proceed?"** though the button says "Import 12 lines". Shorten? Left (the Treasurer's own safeguard).
- **"Subledger metadata"** heads the editable half of an entry's page. "This entry"? Left.
- **"Awaiting Payment", "To Be Billed", "No Bill Needed"** are title case against the sentence-case rule. The words are also CSS class slugs and in tests and docs. Change them? Left.
- **A test's docstring says its amounts "are a real purchase's"** (`finance/tests/test_detail.py`, from before this review). The repository is public. They are three amounts with no name beside them, and changing them changes what the test exercises. Replace them? Left.

- **People in the admin's client, transfer and 2012 event pages are typed ids now.** Found: each drew a menu of every account (470 to 710 KB and about a second a page). Choices: typed ids with Django's lookup, as an event's other people already are (done); autocomplete boxes, which need search fields on the account admin; put the menus back. Recommended: settle it in the admin panel work that follows this review, with the earlier question on typed ids or autocomplete boxes. Meanwhile: typed ids. The site's own client form is untouched.
- **Admin attachment and notice-send forms list every meeting or notice in one select** (about 100 KB, 0.11 s). Left for the admin panel work.
- **How long may a queue row wait for its answer?** Found: settling a row had no time limit, so on dead wifi the row stayed busy until a reload, which lost what was typed in the other rows. Now it gives up after 30 seconds and can be sent again. Too short a wait reports a slow save as no answer while it still lands (a second press is then refused by the server with its message). Recommended: keep 30 seconds.
- **May the ledger's bulk action skip re-checking that unchanged foreign keys still exist?** Five queries an entry of about thirty. The database enforces them anyway, but the view's rule is to validate each row. Recommended: leave it. Nothing was changed.
- **May the club's website keep an API answer for a minute without asking?** Found: the API now sends an ETag and `Cache-Control: no-cache`, so a caller that has the answer gets a 304 and no body, and never an old one. `max-age=60` would save the request too, but office hours or a canceled event could show a minute late. Recommended: stay with `no-cache`.
- **Should the weekly billing digest cap or summarize old events?** Found: it lists every event that is paid, or needs no bill, and is still open: several hundred old events, every week. Choices: leave it; list the newest and count the rest; close the old ones once (a data step). Recommended: list the newest and count the rest. Nothing was changed.
- **Should the pages fetched ahead leave out My events and My workorders?** They take about 0.8 s to build and their links are in every page's top bar, so a rested pointer costs the server that much. They change nothing. Recommended: leave them in until those lists are paged (decided, and being built in another branch), then look again.
- **A short cache lifetime on the public films page for signed-out visitors?** It is 3 queries and about 25 ms now. Recommended: leave it.
- **Smaller stored copies of posters?** The stored file (up to 1100 by 1700) is drawn at 40 to 320 px. A thumbnail is a second stored file, a model change and a migration. Recommended: leave it until image weight is a complaint; the posters below the first are now fetched as they come near.
- **Should the object rules be tried in a fixed order, cheap ones first?** Found: the permission library keeps a model's rules in a set, so their order differs between server processes, and one client's page cost 29 queries in one process and 129 in another. That page now loads the payer's people, so it costs 31 every time (2 more for an officer, who never reaches the rules). A fixed order in `data/backends.py` would make every page's cost the same in every process and changes no answer. Recommended: do it with the next change to the permission layers. Nothing else was changed.
- **Is "anyone not signed in" the right rule for leaving out the picker files?** The public films page and events list are the only signed-out pages on the full layout, and neither has a picker, a date box or a table of rows; a test fails if either gains one. The other choice is a block each public page empties, which a new page can forget. Recommended: keep the automatic rule.
- **Officer photos are kept by a browser for an hour, posters for a week.** A replaced photo keeps its file name, so a longer lifetime would show the old face. A new name for each upload would allow a week, but old addresses on the club's website would stop working. Recommended: leave it.
- **The events list jumps as its rows arrive on a slow line** (a layout shift of 0.11 to 0.25), because the table lays itself out again as rows come in. Fixed column widths would stop it and are a design change; paging the list (decided) may be enough. Nothing was changed.
- **A finance page no longer keeps a sign-in alive.** Found: every finance page wrote the session to remember the year and side, even when neither had changed, and each write also pushed the sign-in's end out. The write now happens only on a change, so someone who opens nothing but finance pages is signed out 14 days after signing in, as on every other page of the site. Choices: accept it; write once a day to keep the old sliding end; set a session lifetime on purpose. Recommended: accept it.
- **The rows the permission rules keep are not read again after a change that sends no signal** (`update()`, `bulk_create`, raw SQL). Nothing in the code changes crew, hours, an event's clients or a client's people that way, and the kept rows last one request. `docs/reference/events.rst` says so. A rule for new code, or leave it at the note? Recommended: the note.

- **Workday's fund types are a constant in code** (`events/models.py` `WORKDAY_FUNDS`, eight of them, the choices of an event's and a client's fund), where the rule is that a list people may want to change is rows in the admin. Choices: keep it (WPI's fund types rarely change, and the choices are in committed migrations); make them rows, with a migration and a change in finance. Recommended: keep it unless a ninth has ever been needed. Nothing was changed.
- **The `ProjectTags` name picker is used by no page.** Every form picks a project from a dropdown. Delete the channel and its tests, or keep it for a picker to come? Kept, and its docstring says so.
- **Rules that are not forms sit in `finance/billing_forms.py`** (which events can be billed, a client's tally, releasing events and seven more). By finance's own rule they belong in `finance/billing.py`. Both files are being changed on another branch, so nothing was moved. Recommended: move them after the branches are merged.
- **Split `finance/models.py`?** It is 4,929 lines. Already on the maintainer's list; left for after the merge.
- **Five Slack settings no code reads** (`SLACK_TARGET_GENERAL`, `_ACTIVE`, `_WEBDEV`, `_TESTING`, `_WEBMASTER`). The comment beside them says they wait for the Slack work. Keep or drop? Kept.
- **`import_real_events` turns any error from its download into one message.** Narrowing it to network errors would show a developer the real failure. Kept as it is.

- **Two statements in the finance reference that no code can confirm:** "LNL has no SGA budget yet" (Year over year, Known limits) and "The events app holds no bills from before FY25" (Known limits; an earlier review speaks of bills from 2014 and 2015). Keep, reword or drop? Recommended: drop the FY25 line (the comparison it limits moved to analytics) and reword the budget lines once you say whether FY27 has a budget. Nothing changed.
- **"Filed" in the finance reference's prose** (about six places), though its glossary says the site never says filed. A by-hand pass after the branches are merged? Left.
- **A help page names a meeting location with an en dash** ("Zoom – Virtual Meeting", `docs/help/meetings/meeting-details.rst`). If the location's real name has a plain hyphen the page should match. Left.
- **A client asking for several bills in one PDF before approval is refused (403)**, where the event's own page hands that client the quote. No page offers that address to a client. Recommended: leave it. The PDF reference now says what the code does.
- **Dependabot targets a branch that does not exist** (`.github/dependabot.yml`, `dev`), so it can open no pull request, and CI runs only for `master` and `dev`, so nothing checks `claudes-plan`. Choices: point both at `claudes-plan` until the deploy (recommended), at `master`, or leave. Left as it is.
- **Six sentences people read were corrected with no test pinning the new words:** two notes on Balances and the Record a balance intro, the purchase order page's note ("the blue button"), the weekly billing digest's "Sent" for "Emailed", and two form messages about a side that can't change here. The API docs page's description now says read-only. Worth a look.

## Fixed

### Sweep 1: UI

Eight readers photographed every page of their part at phone and desktop width in both color modes, about 1,500 pictures of some 550 addresses, as a superuser, an officer, a member and signed out, and measured each for sideways scrolling, contrast, tap sizes, unnamed boxes and heading order. They drove what moves (menus, dialogs, pickers, added rows, bad submits) in a real browser on a copy.

**Every page**

- **Keyboard:** there was no way past the bars. Every page now starts with *Skip to the page*, shown when the keyboard reaches it, and the page is in `main`.
- **Phone:** *Color mode*'s menu opened off the left of the screen. Both folded menus open from the left edge, and a long name wraps.
- **Touch:** the menu button and the way home were 35px tall and are 44. View pills, icon-only actions and the footer's links are larger.
- **Contrast:** the name over the account menu was 3.3:1 and quiet words on a row under the pointer 4.4:1. Both are over 4.5:1 (`--lnl-muted` is a shade darker).
- **Phone:** a name picker's matches were two thirds as wide as its box, and the *Columns* menu sat against the edge.
- **Paper:** the printed event list lost its last column. Dates wrap on paper now, and the way back is not printed.
- **Touch:** a tick box in a table was 25px and is 39, a page number is as wide as it is tall, a link inside a notice has room, and a scrolling row of tabs no longer shows its scroll bar.
- **A kept file** was shown by where it is stored ("Currently: finance/receipts/…") on the receipt, officer photo, film poster and attachment forms. One shared box names the file as it was uploaded, with *Remove* where the file may be left out.
- **Tabs that went dark or wrong:** *Add*, *Change* and *Remove access* lost the row of views, the encumbrance pages lit *Balances* though they go back to the *Ledger*, a 2012 event's crew page was drawn under *Home*, and the menu said "Request training" for a page called *Request PIT*.
- **Small things:** a table typed in Markdown in an agenda or minutes has lines, the crew form's first box no longer reads "Assigned cre", and the *Back* mark on a returned pull list line reads in dark mode.
- **Calendar, from the speed pass merged the same day:** on a phone, a break that was already over was drawn on the 1st of the month, because the page now carries its neighboring months. A break that ended before the first day in sight stays where it was.

**Events**

- **Crash:** the check-in menu answered with an error when the event of an open check-in had been deleted, and *My calls* offered "Check out of None". Both say the event is gone and let the person check out.
- **Survey line:** the event page said a survey "Will be sent" when it never would be (a called-off event, a requester with no email address). It follows the rule the survey job uses, and says why not.
- **Declined events** were called "Canceled" and "Closed" in the Progress panel.
- **Rain plan:** *Call off the rain plan* moved the event and emailed the crew with no question, while calling it asked. Both ask.
- **Headings over nothing:** Files, Hours, Crew chiefs, Assigned crew, the status log and History on the event page, Hours on the review page, an empty group, and a client with no events or history. Each is one plain line.
- **Empty menu:** *More* opened an empty menu for someone who may only look. It is left out.
- **Schedule tab:** a part's third line was cut off or ran out of its block.
- **Called-off events** were not struck through on a client's page, *My events* and *My workorders*.
- **A client's own people** were sent back to *Clients*, which refuses them. Their way back is *My organizations*.
- **Hours forms:** a six-line title, no way back, and Cancel and Save led to different pages. The crew hours list was a bare table.
- **Said twice or too long:** the event's name in three headers, the sign-up's parts, the *Check out of …* button on a phone, the hand-over pages, the check-in messages.
- **Small things:** the requester's phone number can be pressed, a client's address keeps its lines, the clients list keeps the name on screen on a phone, the survey dashboard's table is no longer squeezed on a tablet, the swipe box asks a phone for its number pad, a sorted column is no longer read out as "A to Z", and the 2012 form says "LNL contact".

**Finance**

- **Billing pages told a biller the page was read-only**, above *Mark paid* and *Edit*. They need the billing permission, not the books one, and no longer say so.
- **Queue:** a line whose entries already add up drew the whole form, with boxes and a strip that could only answer with an error. It shows one sentence and *Review & settle*. A reader's row said *Split* and says *Open*. The table of lines on purchase orders linked nowhere for a line on another page of the queue.
- **Phone:** the queue's purchase order table, a Workday line's entries, the import preview and the client's comment on *Create ISD* ran off the screen. They stack or wrap.
- **Split rows:** boxes that share a cell all read `---------`. They say which box they are (*No multi-bill*, *No request*).
- **Client type** read "Department" and "Unknown" on the ledger, its download, an entry's page and the *Events* tab after the reports were renamed. Every page prints the group as the reports name it. No stored value changed.
- **Owed to LNL:** a Projection funding request's row had no purple bar.
- **Words that weren't so:** the billing email form promised a "PAY NOW" button the email doesn't have; an *Events* flag that fits nothing said the year was empty; the dashboard still said "Department" after the reports were renamed.
- **Which event:** *New bill*, *Update bill* and *New billing email* did not say. The event is linked under the title.
- **Small things:** the fold carets on the funding form and a budget's lines were too faint to see, the split table's *Description* box cut a two-word description, the billing stages stay on one line on a tablet, *Copy* always goes back to *Copy*, back links name where they go, taking a transfer back asks in red as removing a balance does, a queue row's message is read out by a screen reader, the projects page's entries carry the Projection bar, and a funding request line in the admin is a small box.

**Analytics, emails and PDFs**

- **Reports tab:** drawn in place it came without finance's stylesheet. Only the tabs of charts are drawn in place now.
- **In-place redraw:** the partition switch lost the keyboard's place, a second choice made on a slow line dropped the first, the skip link fetched the page again, and a screen reader was told nothing when a tab opened.
- **Letter editor:** an older draft's preview could arrive late and replace a newer one.
- **Meeting notices and crew lists:** the Secretary's message ran its lines together, left a bare link unlinked and kept its stars in the text part. It is drawn as a letter's body is. The events table keeps its headings for a screen reader.
- **API reference:** signed out it was a bare "401". It leads to the sign-in page.
- **PDFs:** the old bill printed "Billed Account: None" and a heading over nothing; a workorder with nothing booked had an empty *Event Type*; the projectionist list wrapped a name; a group's document squeezed its columns and wrote a credit as `$-25.00`.

**People**

- **Training lists** linked every name to a profile, and for an associate the profile refuses. A name is a link only where the profile opens, worked out for the whole list in one query.
- **New member pages** had an empty tab title. The steps say "Step 2 of 3" and end on *Finish*.
- **Small things:** the Hall of shame is the shared table and stacks on a phone, *Change* is no longer cut off on the card access list on a tablet, the radio log's time stays on one line, and *Add user*'s warning is two sentences.

**Meetings and projection**

- **Pickers:** the projection forms' lists of names opened at the top of the page, over the menu. They open under their own box (the earlier review's question 48).
- **Attachments:** the edit page printed where the file is stored, and called the tick box "Private" where every other page says "Closed".
- **Attendance:** a meeting nobody had signed in to said "0 of N active members came".
- **Events with one name:** the notice and crew list forms offered a film's nights with nothing to tell them apart. Each has its day.
- **Projectionists** were listed in the order they were added. They are by last name.
- **Small things:** the delete page names the person and has a way back, the PIT pages have the footer, bulk add writes a week's Saturday out, and "Cancel this PIT request?" says PIT.

**Checked by two reviewers who had not seen the work.** They ran all 75 new or changed tests in the areas' own files against the code as it was, and every one fails there. They served the old and the new code side by side on one copy and compared 324 pages word for word: every finance figure is the same. They proved three of the fixes wrong, and those are put right:

- The schedule grid's fix for a cut-off note hid the part's name in a week-wide grid. The note follows the name now, so the note is what gives way.
- The queue's new *Ready to settle* row dropped its *Maybe encumbered* warning, so a purchase could be settled twice with no hint. The tag stays, and says what to do.
- The training lists' fix for links that refuse had not reached a meeting's attendance list.

### Sweep 2: Speed

Eight readers measured every page of their part on a copy with real amounts of data (queries, time, bytes, and the main pages on a line slowed to 400 kbit and 400 ms), fixed what was slow, and compared every page before and after: about 6,000 answers, as a superuser, an officer, a member, a client and signed out. A second round then made the changes one reader had asked of another's files. Nothing anyone sees or may do was meant to change, and the comparisons found no page, figure, email or saved row that did, apart from what is listed under "What people will notice". Every figure is from SQLite on the review machine. MySQL, the server and real phones were not measured.

**Every page**

- **A stale page after a save.** A page fetched ahead by the speed pass (the pointer resting on a link) could be shown after a save that changed it. Every answer to a POST now tells the browser to drop what it fetched ahead (`data.middleware.DropFetchedAheadMiddleware`).
- **Menus:** building the tab row asked the same permission many times: 136 calls to `has_perm` a page are 27. A superuser's page asks two fewer queries, on 318 of 325 pages.
- **Columns hidden by choice** were drawn, then hidden when the script ran, and the page jumped. They are hidden before the table is drawn: the ledger's layout shift on a slow line goes from 0.28 to 0.01.
- **Signed out,** the public films page and events list were sent the people picker, the date boxes and the row scripts they never use. First visit to the films page: 19 files and 281 KB are 12 files and 180 KB, and it finishes loading in 4.8 s on the slow line, not 6.7 s.
- **A static file's address** is worked out once a process, not on every use.

**Events**

- **Duplicate** asked about twice what it needed: one copy with its crew 594 queries to 320, a series of five 2,812 to 1,442. Every row and email a copy makes is the same.
- **The permission rules** read an event's crew, its clients and their people on every question. They use the rows the page loaded, or read them once for the event. Asking every permission of one event for 54 people: 135,706 queries to 513. All 143,424 answers are the same.
- **A group's quote:** 1,035 queries to 65. **The review's save:** 250 to 119. **The Workday form:** 93 to 53. **Putting someone on the crew:** 124 to 51, and the invite it sends 81 to 9.
- **The scheduled jobs:** who owes a report or a survey took 1,322 queries and takes 10. The reports owed, over ten years of crew chiefs: 360 ms to 138 ms.
- **Old addresses** of the event lists took up to three redirects. Each takes one: 222 addresses with more than one hop are 0.
- **The Django admin's event pages:** 458 queries to 106.
- **A client's page** cost 29 queries or 129, depending on the order a server process happened to try the rules in. It costs 31 every time.
- New tests hold the query count on 16 event pages however long the list is.

**Finance**

- **The queue** looks up what a page of lines could be about once, not line by line: 62 queries to 38 on the first page, 4,576 to 3,426 over all 126 pages. Every suggestion for all 1,074 lines on the copy is the same.
- **Long lists are sent without the template's indentation:** all the finance pages together are 43.4 MB, down to 29.8 MB; the Events report for every year 1,113 KB to 302 KB; analytics' Event report for ten years 3.4 MB to 0.8 MB.
- **A long list of events** loads clients, hired gear and bills as plain lists: the Events tab for every year 2.5 s to 1.9 s, its report 0.69 s to 0.45 s.
- **The dashboard:** 118 queries to 94. **The books download:** 7.0 s to 1.5 s.
- **On dead wifi a queue row stayed busy for good.** It gives up after 30 seconds, says so, and can be pressed again with what was typed still there.

**Analytics and what goes out**

- **Pages narrowed by a filter** took 39.7 s over the set measured and take 10.3 s; all the analytics addresses together 137 s to 86 s. The Crew tab reads each part when a chart first asks for it.
- **A chart tab was fetched twice,** once by the script that draws it and once by the browser fetching ahead. It is fetched once.
- **The API** answers "unchanged" (a 304 with no body) to a caller that already has the answer.
- **An event's details in an email** read its services and its payer twice each. Once now.

**People**

- **Whether a name may be a link** (do the two share an event?) is one query a side that uses its indexes: 12.9 ms to 2.5 ms a pair, and 300 names on a list 4.6 s to 1.2 s. All 70,475 pairs tried give the same answer.
- **A client's profile:** 23 queries to 17. **The Secretary's dashboard:** 27 to 25. Every list in the area has a test that holds its query count.

**Meetings and projection**

- **A new meeting with 63 subscribers:** 146 queries to 21. **The public films page:** 9 to 3. **A film showing with 20 nights:** 36 to 10. **The Terms page with weekly meetings:** 29 to 17.
- **Posters** below the first are fetched as they come near.

**What people will notice**

- In the Django admin, the people on a client, a transfer and a 2012 event are typed ids with Django's lookup, where each page drew a menu of every account (up to 710 KB). The site's own forms are untouched. See the questions.
- A queue row that gets no answer says so after 30 seconds.
- Someone who opens nothing but finance pages is signed out 14 days after signing in, as on the rest of the site. Each finance page used to push that out by writing the session. See the questions.

**For the server** (`docs/develop/deploy.rst`, worked out here and not measured there): keep-alive and HTTP/2 (only on Apache's `event` MPM, and the page says how to check), how long a browser may keep posters and officer photos, and a check that the API answers 304.

**Tried and undone, or left**

- Keeping each row's text for the find box halved the script's time and changed nothing a person could see: on a 3,000-row list the browser's own layout is 95% of the wait. Undone. Paging those lists is decided and being built in another branch.
- The ledger's bulk change costs 30 statements an entry, and 21 are Django's own checks of seven constraints. Nothing safe to save. Left.
- The site-wide form renderer that finance uses for long selects gains nothing outside finance and the admin. Left; the admin's long selects go with the admin panel work.
- `bulk_create` for a copy's crew rows: each row's save writes its history and sends its reminder. Left.

**Checked by two reviewers who had not seen the work.** They unpacked the code as it was beside the new code and compared them on one copy: 607,007 permission answers, about 13,500 pages, files and API answers as up to six kinds of person, every workbook cell by cell, the rows and emails of 67 saves on the events side (38 of them copies) and 134 on the finance side, and every suggestion for about 3,700 real and made-up Workday lines, alone against in a page. None differs. Of 125 new tests, 93 fail on the old code; the other 32 hold a count that was already flat or pin something that must not change. They measured the larger gains themselves and found them real, some smaller than first claimed (an event page for a crew chief saves 4 queries, not 14). They proved these wrong, and each is put right:

- The events a viewer shares with someone were kept for the request and not read again after a save, so a name could stay unlinked on the same page load. They are read again once any events row changes.
- The admin's attachment rows read their whole event, 95 columns where 7 are used.
- The listener that makes the rules read their rows again was on every model, which stops Django deleting any table's rows in one statement. It is on the events tables only.
- A test for the old list addresses had been loosened to "the address holds these words". It checks the exact page and query again.
- The deploy page's check for the API's 304 used `curl -I`, which asks with HEAD and never gets one, and its keep-alive lines would tie up a worker for each idle browser on Apache's `prefork`.

### Sweep 3: Structure

Eight readers read every file of their part, measured every function for length and nesting, searched for repeats and for names nothing uses, and restructured what was hard to read. Each wrote tests that pin what the code did before touching it, then compared old against new on a copy: about 18,600 pages and files, the rows and emails of some 570 saves, jobs and commands, and every finance figure. Nothing people see or do was meant to change. The code as a whole was already in good shape: outside finance no function was longer than 72 lines.

Another branch (`agent-docs`) changes 267 of the same files and will be merged with this one. In those files nothing was moved between files, renamed or reordered; changes there stay inside one function. What moved is listed for that merge, and what was left for after it is under "Left for after the merge" below.

**Events**

- **The event page's More menu** was worked out in the view and again in the template, with a comment asking to keep them in step. One function decides it.
- **Whether a survey will be sent** was written in the survey rules and again in the event page's view. The page reads `surveys.plan`, and a test holds it to the rule the job uses.
- **Confirming, reviewing, starting a client transfer and checking out** were each one function nested five deep (56 lines at the longest). Each is a short function and its named steps.
- **The Progress card** wrote the same "who and when" block four times. It is one partial.
- **The permission rules' kept rows:** a rule's last step kept ids under the same name the rows are kept under, so a future rule could have read the wrong kind. Each has its own key. No answer changed (247,830 compared).
- `load_terms` and `convert_rain_locations` are steps with names; a term's code, a period's days and a copied file each have one piece that works them out.

**Finance**

- **The four longest reports** (118, 110, 108 and 92 lines) are 77, 49, 39 and 52, and the balance statement is 23 lines where it was 76. Every figure, note and warning is the same.
- **The books file:** the export and the import each knew the control figures and how to hash a file. They share one of each.
- **Saving a split and removing an entry** are apart from saying what happened (95 and 91 lines nested four deep are 56 and 67 nested two).
- **The two SGA report form PDFs** shared a 175-line style block and a receipts table by copy. They are two partials, and the PDFs are the same.
- **A suggestion chip** was applied by the same handler copied in two scripts. It is once, in `routing.js`.
- A context key nothing read (`fin_page`, set in 17 places) and three more on the dashboard are gone.

**Analytics and what goes out**

- Three copies of "menu of years, read the dates, build the report" are one `dated`, and the rule for what a table of clients gathers a show under, written four ways, is one function.
- The letter editor, the charge page and the choices command have their steps as named functions; the API's officer fields and events filter are written flat, with a new test of every field and its order first.
- The 2025 bill's column headings, written four times, are one partial.

**People**

- The WPI ID import, the directory search, the Secretary's meeting pages and the Slack callback are split or flattened.
- The two name pickers repeated the same four-field word match, and now use search's own.
- A new crew chief's temp ID reminder read the settings and the event's days twice. Once now.
- Six training forms are a line each where they were an if and an else.

**Meetings and projection**

- The notices job built its worker three functions deep. It is one function at the top of the file.
- The length between two times of day was worked out in three places. One now.
- Bulk add, attaching a film and filling in a week are flatter; three forms no longer set what the library already defaults to.

**What every page shares**

- The version stamp's reader, the field rules of an access-limited form, the private files check and the dump cleaner are each split into named steps.
- **The search cache's listener** was on every table in the database, which stops Django deleting any table's rows in one statement. It is on the searched tables only, as the permission rules' listener is since sweep 2.

**Deleted as unused**, each after a search of every template, script, stylesheet, Python file and doc: four rules in `local_styles.css`, two shadowed selectors in `lnl-theme.css`, a selector in `lnl.js` for a kind of tab no page has, two rules in the PDF stylesheets, Home's `msg` argument and its alert, a commented-out function in projection, a dead block in two templates, and a Python 2 test application in `passenger_wsgi.py`.

**Sizes.** Functions over 40 lines went from 5 to 3 in analytics and the rest of that part, and the deepest nesting from 5 to 4 in the event pages, 4 to 3 in the events rules, the people apps and analytics. 164 new tests, most of them pins that pass on the old code by design.

**Checked by two reviewers** who had not seen the work. Each read every changed file old beside new and ran both on a copy. For events, people and meetings: 9,889 pages, 1,278 saves and jobs and 17,091 direct answers. For finance, analytics and the shared code: 1,190 reports and balances, 688 pages as six kinds of person, 261 posts (undo, settle, match, split, remove), 1,592 analytics, API and email answers, 96 PDFs drawn, the books file out and in through 76 kinds of damage, a suggestion chip clicked 18 times in a browser, and the whole computed style of 43,732 elements on 64 pages. Two things came of it, both fixed: `surveys.plan` asked the database once more than it had to, and the books import would have counted an event as closed or reopened if its move were ever refused with no reason given (none is today).

The reviewers then made 175 deliberate one-line mistakes in the moved code, to test the new tests. 43 were noticed by no test in the suite. 40 of those now have a test that was run against the mistake and fails on it; the other three change nothing a person or a caller can see.

**Not checked:** nothing ran on MySQL (the sweep has no migration) or on real WeasyPrint. Old against new was not replayed for finance's billing posts, upload and confirm, closing a year, bulk actions, transfers, checkpoints and funding and project edits, analytics' keep and kept, or the meeting announce pages; the test suite covers those. Tabs were not clicked after the unused tab selector left `lnl.js`.

**Left for after the merge with `agent-docs`** (each is in a file that branch changes): the find box written out in ten templates; a `grant` helper written seven times across test files; the same location field defined five times in `events/forms.py`; the notice card and crew list card of a meeting's page, the same 27 lines twice; three repeats in `finance/suggestions.py`; the day and date block of a Home section; `finance/models.py` at 4,929 lines.

**Left alone:** `reports.work_split` (130 lines) and `activity_trends` (74), settled by an earlier review and now pinned whole by six tests; the long but flat `workflow.move`, `copy_event`, `next_step` and `duties`; finance's money-moving views nested four deep (try, with, for, if); the broad `except` around each scheduled job and email, which is deliberate; the multi-bill invoice's column headings, which would need the 2025 bill's partial in a file with different line endings.

### Sweep 4: Documentation

Eight readers checked everything written about the site against the code as it is now: every reference page and help page sentence by sentence, and every docstring and comment in every module, template, stylesheet, script, command and test. About 15,000 claims were looked up. Around 650 were wrong or left something out and are corrected. The help pages were followed on a scratch copy as each kind of person they are written for. Almost everything changed is words; the few changes to code are listed first.

**Code that changed**

- **The People area claimed an address nothing serves** (`/slack/moderate/`, from the Slack message reports removed long ago). Dropped, with a test that every address an area or tab covers is served.
- **263 "source" links in the built docs led nowhere.** Sphinx filed a forms module's source under the first views module that showed one of its classes. One setting in `docs/conf.py`; none is broken now, and no source page was lost.
- **The API's own documentation** showed examples as a list inside a list, listed the wrong fields for the sitemap, and left out two answers the notifications address gives (400 and 404). Corrected, with two tests. Its description said "most of our endpoints" and "connect apps and services"; it is six read-only addresses and says so.
- **Samples on the email preview page** showed a pay link to an address the site doesn't have and a sample of an email the site never sends. Corrected, with three tests.

**Words people read**

- Balances: "Not settled yet" is what queue lines have no entry for yet; an account's cash is counted from its earliest balance, not the first one typed in; event costs wait until the event is paid, marked No bill needed or closed.
- The purchase order page said "until you click *Encumber*", but the button can read "Apply 2 changes". It says "the blue button".
- The weekly billing digest said "Emailed" for a bill that may have been marked sent by hand. It says "Sent".
- A funding request's or encumbrance's side "can't change" now says it can't change here, and where to move it from.
- The office hours page and its help page said hours show on the club's website on each day of the term's classes. The website and the profile show the set of the term that is on, so between terms the next term's.
- Two admin actions named a "workorder form" that is gone.
- The Reports tab's line for Charges said "every other charge by what it was for"; the table has hired gear in it.

**Help pages** (each followed on a copy)

- Three screenshots still showed the old site (2021 and 2023). Replaced with new ones on invented data.
- Events and clients, 17 pages, 10 corrections: a draft report saves three seconds after the last key, not "every few seconds"; My calls waits for the event to be confirmed; someone already on the crew in another department gets a second row; the pull list's place starts at the last line's, whoever added it; an empty LNL contact gets the program's first; a copied group leaves declined events behind too.
- Finance, 11 pages, 9 corrections: what the import's confirmation page shows and what its button says; *Settle selected* has no *Save anyway*; the tick box is *SGA-funded*; *Charge another year*; the ledger download has no Services or receipt column.
- Analytics: Money has four figures, not three; three reports take dates, not one; a renamed building can't cause the yellow line.
- People and meetings: a client's Edit profile has two parts where a member's has four; terms are typed in by the Secretary, not in the admin; bulk add has no date box in its first column.

**Reference pages**

- `events.rst` (1,140 lines): 39 sentences corrected and rows added to its table of pages. Among them: a stagehand's time goes on the days of the parts they ticked; the rain plan can be called only while the event is to come; confirming warns about the payer only when there is no client or several; the 20,000 character limit goes by permission, not by who the client is; what the payer's people can do with a bill; the feed leaves terms out; three permissions are checked nowhere.
- `finance.rst` (4,258 lines): 31 corrected. Among them: a shared bill's odd cents go to the shows that lost most to rounding, not the last show; seven reports, not nine; a side can be moved; a declined event's costs never wait; kept reads last a minute, not until a restart; a staged books upload is removed when the next is uploaded, not within a day; pointers to a numbered plan that is in no file are gone.
- `analytics.rst`, `emails.rst`, `pdfs.rst`, the API overview: 20 corrected, and the overview gained the six addresses, their status codes and the unchanged-answer behavior from sweep 2.
- `access.rst`, `slack.rst`, `meetings.rst`, `projection.rst`, `inventory.rst`, `data.rst`: 6 corrected and 4 things added (the Slack auto-join setting, which events a notice's pickers offer, pictures and phone numbers in `data`). `projection.rst` said the events app never imports projection; Home does.
- `docs/develop/`: there is no `dev` branch (four places, the README too); CI does not run on every push; `private_files orphans` walks all five folders, not three; `SENTRY_DSN` was documented nowhere; django-reversion wraps every request but GET, HEAD and OPTIONS; seven shared pieces in `front-end.rst`.

**Docstrings and comments:** about 450 corrected across 250 files. The common kinds: a function that was split and still described the whole; a count ("three things", "four warnings") that is one short; a permission named in words that is not the one the next line checks; a comment describing a bug that is fixed; a test's docstring describing what an older version tested. Five names are now marked unused where they read as live (`Call.key`, `Extra.formfield`, `Organization.eventcount`, `Event.ccs_needed`, `copying.YEAR`). Every tracked module has a docstring again.

**Plans:** six status lines were behind (three plans are merged, one's cleanup command is written, one contradicted its own decision). Corrected; the history under them is untouched.

**Checked by two reviewers** who had not seen the work. They checked about 500 of the changed statements against the code and found six wrong or nearly right, all corrected (for example a help page said three Crew charts don't change with the menus, when *Years* and *Up to* move them). Every changed Python file was parsed with its docstrings stripped and compared with the commit before: 144 of 160 are identical, and each of the 16 that differ is one of the code or wording changes above. Every stylesheet and script is identical with its comments stripped. The readers' six new tests each fail on the old code. Nothing true was removed.

They also sampled about 150 statements nobody had changed and found five wrong, now corrected. One was on a page: the warning before closing an event that isn't over said nobody could check out afterwards. A closed event does take a check-out, and the warning says so. That is about one in thirty, so some wrong statements are certainly left.

**A documented rule is wrong.** The root `CLAUDE.md` says saving a model through a view fails with `RegistrationError` unless the model is registered with django-reversion. A test through the site's own middleware shows it saves and gets no history, with no error; what raises is putting an unregistered model in a revision by hand. `docs/develop/architecture.rst` says so now, and the correction to the agent file went to its owner.

**Not checked:** nothing on the server (Apache lines, cache lifetimes); figures measured once and quoted in comments; what the comments say Workday and SGA do; outside links; the pages in a real browser beyond the events help pages and three new screenshots (most were fetched and read, so what a script changes after load was not seen); PDFs, since WeasyPrint does not run here. Parts of the finance help pages (budgets, a new bill, No bill needed, reopening a year, the purchase order review and the import's confirmation) were checked from templates and code only, because the copy has no rows for them.

**For the other branch.** The agent files (`CLAUDE.md` in each area, `DESIGN.md`, the skills) belong to the session working on `agent-docs`. They were checked line by line and 38 wrong or incomplete lines were sent to it, with the places where the two branches' docs will conflict and which side is true.

**Sent on to later sweeps:** 4 privacy leads to sweep 5 and about 45 places where the docs were right and the code looks wrong to sweep 6 (for example: the yearly workbook's crew-hours and days of notice count differently from the charts; a crew list form shows the meeting notice's 24-hour warning; nobody is emailed about a server error unless Sentry is set up, though the error page says the Webmaster hears).

### Sweep 5: Security

**The findings are not in this file.** The repository is public and production still runs the code from before these fixes, so what was found, the steps and the questions are in `deep-review-2026-12-24-2-private.md`, which git never tracks. Read it before merging or deploying. This section says only what was covered and what changes for the people who use the site.

**What was covered.** Eight readers asked every route of the site, with each method it takes, as every kind of person, on a scratch copy of the database: about 19,600 address, method and person pairs across 600 routes (signed out, no membership, each member group, each role group, a client's owner and its people, the payer's people, crew, a crew chief, an officer with the page's own permission taken away, an officer, a superuser). Beside those went 2,766 direct permission questions of the events rules and 4,140 status-step posts. Then they went past the routes: another record's id in every address, field and formset row; fields a page does not show, posted anyway; every place a private thing can appear (pages, search, pickers, feeds, the public API, exports, PDFs, emails, the Django admin as staff who are not superusers); typed markup in about 40 kinds of field over several hundred pages; formulas in every CSV and workbook; redirects to an outside address; every POST without its token; GETs that change something; the same request twice and from two threads; uploads; the sign-in limit and password reset; the Slack callback; single sign-on's addresses with every outside connection cut; the settings against `check --deploy`; the tree and the whole git history for the shapes of keys.

**What came of it.** The documented rule held on all but a handful of the pairs. About 40 changes were made, each with a test that the wrong person is refused and the right one still gets in, and each test fails on the code before. 78 tests are new. Most of what was closed needed a permission given by hand, a file made on purpose, or database access; none of it was being used on the copy.

**Checked by two reviewers** who had not seen the work. Each reproduced the findings on the old code and tried to get through every fix by another road. Four fixes did not hold and were mended, two were too strict and were loosened (one would have refused ordinary phone photos), and five more small things were found and fixed. Their comparisons of old against new: 432 pages as an officer, a crew chief and a client have the same statuses and the same query counts; 459,796 permission answers are the same but the ones meant to change; 76,944 past versions in history open exactly as before; a real exported books file and a full year of Workday import to the same rows; the members' calendar is byte for byte the same.

**What people will notice**

- **Sign-in:** the count of wrong passwords now lasts its 15 minutes whatever else the site is doing (`CACHES['tries']`).
- **Pictures:** a picture over 65 megapixels is refused with a message. A picture typed in Markdown shows only when its address is a picture file of this site; anything else is a link.
- **Files:** a private file stored from now on has no extension in its stored name (people still download it under its own name). A replaced meeting file can be 20 MB at most, like a new one. A receipt is judged by the name it will be kept under.
- **Workday imports:** a workbook is read up to 50 MB unpacked and two million cells, far above a real export.
- **The books file:** an import refuses a row that names a file outside finance's folder, leaves out a past version that is not a row of its own record, and no longer crashes when billing is taken from a file exported without files.
- **The Django admin:** an event's pages there open only for someone who also holds the site's three permissions for seeing all of an event (officers do). A crew chief report not yet handed in is its author's there too. A kept analytics report's figures and a receipt's name show there only to whoever may see them on the site.
- **The public calendar** shows an event as confirmed from then until it ends; what happens to it after that is for members.
- **Meetings:** a waiting notice that the job has just taken can no longer also be sent or canceled from its page, so it goes once.
- **Letters:** a link typed without the site's address (`[the calendar](/list)`) now gets it, where it used to go out dead.

**Plain bugs fixed on the way:** unticking Staff status in the admin with a mistake elsewhere on the form gave an error page; a charge that took the whole of an encumbrance line did not record the override its part would have; `import_real_events --file` could not read a dump of today's events; the Slack callback and the Snipe client each answered one kind of bad input with an error page.

**Questions.** 21 wait in the private file, most important first. Two are of medium weight (how single sign-on matches an account, and who may change a login), and one list is of things to tidy by hand on production's groups. Nothing was loosened or tightened on a guess.

**Not checked:** nothing on MySQL (row locks were read, not run; SQLite turns a second writer away by itself); two truly simultaneous requests; a real browser, mail server, Microsoft sign-in, Sentry, Slack or S3; production itself, its groups, its web server and its settings files; known problems in the pinned packages (no audit tool here, and it needs the network); real WeasyPrint. One new test checks a file's mode and runs only on Linux, so CI is the first to run it.

**For the other branch.** `agent-docs` changes some of the same files. The hunks were kept apart from its hunks and new tests went into new files where it edits the old ones. It was told which functions changed, and nothing else.

**Sent on to sweep 6:** about ten plain bugs met on the way (three finance addresses answer an error for an absurdly large id; one bad stored email address stops a meeting's later invites; several GETs change something small and are now fetched ahead).

## Left alone

To come.
