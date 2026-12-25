# Deep review, fourth pass (2026-12-24)

Status: **done 2026-12-25.** Asked for by the maintainer once the speed pass was merged: the whole site, every app, as deep as it goes. The three passes before it (`deep-review.md`, `deep-review-2026-12-21-2.md`, `deep-review-2026-12-24.md`) and the two bug sweeps are merged, so this one does not report what they fixed or left alone on purpose, and spends its time on what they did not reach.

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
- Sweep 2, speed: done. 4,494 tests, the same three failing. `flake8` clean, the docs build with their one known warning. No migration. It ran on SQLite only. Sweep 6 ran on MariaDB.
- Sweep 3, structure: done. 4,658 tests, the same three failing. `flake8` clean, the docs build with their one known warning. No migration.
- Sweep 4, documentation: done. 4,665 tests, the same three failing. `flake8` clean, the docs build with their one known warning and no broken source link (262 before). No migration.
- Sweep 5, security: done. 4,743 tests, the same three failing and one skipped (it checks a file's mode, which Windows doesn't have). `flake8` clean, the docs build with their one known warning. No migration. The findings are in the private file beside this one, which is never committed.
- Sweep 6, everything else: done. 5,151 tests forward and in reverse, the same three failing and one skipped. `flake8` clean, the docs build with their one known warning. No migration. The whole suite also ran on MariaDB 10.5.

## Summary

The whole site was gone over six times, by eight to ten readers a sweep, and each sweep's work was then given to reviewers who hadn't seen it and tried to prove it wrong. No migration, no new package and no new setting that the site needs.

| Sweep | What came of it | Commit |
|---|---|---|
| 1, UI | About 130 fixes on 550 addresses at phone and desktop width, in both color modes | 85c5b17e |
| 2, speed | Every page measured, with fewer queries and less sent | 079d4c69 |
| 3, structure | Long and deeply nested functions split, repeats merged, unused code gone, nothing anyone sees changed | 2626f77c |
| 4, documentation | About 650 statements corrected | 0b05d6a5 |
| 5, security | Every route asked as every kind of person, about 40 fixes. The findings are in the private file | 08918018 |
| 6, everything else | Wrong figures, two people at once, odd input, dates, whole paths, and what the first five missed | with this file |

**The most serious of what isn't about security:** the ingestion queue would have failed on the live site's database once a refund was recognized, two people saving one event overwrote each other without a word, *Owed to LNL* named the wrong payer for some shared bills, a purchase order's encumbrance divided by hand was encumbered twice by the next upload, and a name typed in a picker and never picked was dropped without a word.

**Tests:** 5,151, run forward and in reverse. Only the three that always fail on Windows fail. They were 4,285 before the review.

**Not covered,** because it can't be here: real WeasyPrint, real mail, Slack and Microsoft sign-in, the server itself, Safari and a real phone. Each sweep's own *Not checked* says the rest.

## Before merging

1. **Close the site while the deploy migrates.** 218 migrations took four to seven minutes on a copy of the database in MariaDB. A release like that can't be migrated back where there are rows, so the way back is the backup. `docs/develop/deploy.rst` has the steps, rehearsed on a laptop and not on the server.
2. **Look at two bills drawn by the real WeasyPrint** (CI, or the server before it opens): one that is SGA-funded and one 2025 bill with a discount. Their rows changed.
3. **Give the officer positions that are told about temp ID requests to people,** in the admin. On the copy nobody holds them, and then nobody hears of a request.
4. **Check that the new public site has the pages the old addresses lead to,** `/pricing/` first.
5. **On the server:** set `SENTRY_DSN`, take out the old crontab lines, and expect the first `run_scheduled_jobs` to act at once on what is due. Run `python manage.py buildwatson meetings.Meeting` once after the migrations, to bring the search index up to date. If the server's own settings file sets `CACHES`, add the new `tries` cache to it.
6. **People will notice:** Edit, Confirm, Review and Services ask before saving over someone else's change. A name has to be picked from the list. *Match & settle all* leaves out a bill that was imported before its order was encumbered. Someone who opens only finance pages is signed out 14 days after signing in, as on the rest of the site.

## Questions

The maintainer answered nearly all of them on 2026-12-25. The answers are in `maintainer-answers.md` (*Answered 2026-12-25, in the afternoon*), which arrives with the branch `agent-docs`, and are built after it is merged. Still open, the most important first:

1. **Undoing a ledger entry in the admin when its amount or its line has changed since.** It is refused, because the site's own pages keep the encumbrance and the line in step and an old version can't. The choices are to keep refusing, or to allow it with a warning. Recommended: keep refusing.
2. **Putting back an old version of an event that is still open** is refused in the admin, because its parts, crew and prices have a history of their own. The choices are to keep refusing, or to allow it for the event's own fields. Recommended: keep refusing.
3. **A client whose category decides what it counts as** can have any fund, and its page still says that the two disagree. Recommended: drop the warning there.
4. **Edit and Services when someone else saved meanwhile.** The page comes back and says what changed, also when nobody touched the same box. It could keep the other person's change without a word there and ask only when two people changed the same box. Confirm and Review would go on telling, since they approve what is on the page. Recommended: do that on Edit and Services.
5. **Where should Dependabot point?** It names a branch that doesn't exist, so it can open no pull request. The choices are `claudes-plan` until the deploy or `master`. Recommended: `claudes-plan`.
6. **Smaller ones the maintainer wasn't sure of:** a second survey after an event was put back to Confirmed, a warning on odd dates, a report reminder by email for someone who chose Slack and isn't on it, the price box on a pull list whose lines still have prices, a crew list scheduled after its meeting has started, asking before a crew list with nothing ticked, and showing a meeting under *Coming up* until it ends. Each stays as it is.

## Fixed

### Sweep 1: UI (85c5b17e)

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

### Sweep 2: Speed (079d4c69)

Eight readers measured every page of their part on a copy with real amounts of data (queries, time, bytes, and the main pages on a line slowed to 400 kbit and 400 ms), fixed what was slow, and compared every page before and after: about 6,000 answers, as a superuser, an officer, a member, a client and signed out. A second round then made the changes one reader had asked of another's files. Nothing anyone sees or may do was meant to change, and the comparisons found no page, figure, email or saved row that did, apart from what is listed under "What people will notice". Every figure is from SQLite on the review machine. The server and real phones were not measured.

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

- **The queue** looks up what a page of lines could be about once, not line by line: 62 queries to 38 on the first page, 4,576 to 3,426 over every page. Every suggestion for every line on the copy is the same.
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

### Sweep 3: Structure (2626f77c)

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

### Sweep 4: Documentation (0b05d6a5)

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

### Sweep 5: Security (08918018)

**The findings are not in this file.** The repository is public and production still runs the code from before these fixes, so what was found, the steps and the questions are in `deep-review-2026-12-24-2-private.md`, which git never tracks. Read it before merging or deploying. This section says only what was covered and what changes for the people who use the site.

**What was covered.** Eight readers asked every route of the site, with each method it takes, as every kind of person, on a scratch copy of the database: about 19,600 address, method and person pairs across 600 routes (signed out, no membership, each member group, each role group, a client's owner and its people, the payer's people, crew, a crew chief, an officer with the page's own permission taken away, an officer, a superuser). Beside those went 2,766 direct permission questions of the events rules and 4,140 status-step posts. Then they went past the routes: another record's id in every address, field and formset row; fields a page does not show, posted anyway; every place a private thing can appear (pages, search, pickers, feeds, the public API, exports, PDFs, emails, the Django admin as staff who are not superusers); typed markup in about 40 kinds of field over several hundred pages; formulas in every CSV and workbook; redirects to an outside address; every POST without its token; GETs that change something; the same request twice and from two threads; uploads; the sign-in limit and password reset; the Slack callback; single sign-on's addresses with every outside connection cut; the settings against `check --deploy`; the tree and the whole git history for the shapes of keys.

**What came of it.** The documented rule held on all but a handful of the pairs. About 40 changes were made, each with a test that the wrong person is refused and the right one still gets in, and each test fails on the code before. 78 tests are new. Most of what was closed needed a permission given by hand, a file made on purpose, or database access; none of it was being used on the copy.

**Checked by two reviewers** who had not seen the work. Each reproduced the findings on the old code and tried to get through every fix by another road. Four fixes did not hold and were mended, two were too strict and were loosened (one would have refused ordinary phone photos), and five more small things were found and fixed. Their comparisons of old against new: 432 pages as an officer, a crew chief and a client have the same statuses and the same query counts; 459,796 permission answers are the same but the ones meant to change; every past version in history opens exactly as before; a real exported books file and a full year of Workday import to the same rows; the members' calendar is byte for byte the same.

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

**Questions.** They wait in the private file, most important first. Nothing was loosened or tightened on a guess.

**Not checked:** nothing on MySQL (row locks were read, not run; SQLite turns a second writer away by itself); two truly simultaneous requests; a real browser, mail server, Microsoft sign-in, Sentry, Slack or S3; production itself, its groups, its web server and its settings files; known problems in the pinned packages (no audit tool here, and it needs the network); real WeasyPrint. One new test checks a file's mode and runs only on Linux, so CI is the first to run it.

**For the other branch.** `agent-docs` changes some of the same files. The hunks were kept apart from its hunks and new tests went into new files where it edits the old ones. It was told which functions changed, and nothing else.

**Sent on to sweep 6:** about ten plain bugs met on the way (three finance addresses answer an error for an absurdly large id, and one bad stored email address stops a meeting's later invites).

### Sweep 6: Everything else

Ten readers went through every part once more for what the other sweeps don't look for: wrong figures, paths that end nowhere, odd input, two people at once, dates and clocks, and tests that can't fail. Beside them, four readers compared the code from before this review with the code after sweep 5, two followed whole paths through the site in a browser, and three checked the help, reference and developer pages again. No migration.

**Events**

- **Two people on one page:** Edit, Confirm, Review, Services and a report already handed in notice when someone else saved a change while the page was open. The page comes back unsaved, says what each box holds now and keeps what was typed. Saving again goes through.
- **Moving an event:** Edit says what is still at the old times (its parts, its crew's call times, the times stagehands gave) and links to each. An event marked Happened that moves to a coming date is offered *Back to confirmed*.
- **An event ends with its last part.** While strike is still on, the event is in *Upcoming*, is not *Pending billing review*, and Review says it isn't over yet.
- **A canceled event with costs to bill** says *Canceled* beside its status on the event's page and in lists. It is under *Called off* and not in *Upcoming*.
- **A client reads sentences of their own** once the event is reviewed: that the bill is being prepared, that it was sent, that the worktag came in, that it is paid. The person who can pay has the *Pay with Workday* button on the event's page.
- **An old payment link** says that it no longer works, why that may be, and to ask the Treasurer.
- **A bill that is made and not sent** says so on the event's page.
- **Reminders:** *Remind* says hours are missing only when they are, and names anyone who can't be reached. The daily job tries such a person again at its next run. Someone who asked for email and Slack gets one email even when Slack is down.
- **Home** lists what someone signed up for as a stagehand. It asks a crew chief for hours only where the reminders do.
- **My events and My calls** mark canceled events, and offer *Change or cancel*, *Write report* and *Crew hours* only while they can be used.
- **Sentences that ask for something** (make a new quote, add people on *Edit crew*) are shown to people who can do it.
- **Services:** a service someone else booked meanwhile doesn't stop the save. If one was removed, the page says that what was typed for it isn't saved.
- **The event form:** unticking *Time not known yet* brings back the times typed before, and changing the kind takes back the times the last kind filled in. Both copy buttons on the 2012 form work.
- **An edit page opened before a cancellation** keeps the reason for it.
- **The list of events** shows the same status as the event's own page.
- **Calendar:** *Only ones that need a chief* leaves out called-off events. An invite's times are in UTC, so every calendar program reads them the same. A date in the address that can't be read opens at today.
- **A film and an ordinary event on one multi-bill:** the purple bar is on a multi-bill only when every event on it is a film, the rule finance's filter already had.
- **Small things:** *What else they are on that week* stops at Sunday, undoing a costs review keeps who called the event off, accepting a quote for a confirmed event no longer talks of confirming it, and the list of film events to clean up opens in Excel with every letter right.

**Finance**

- **The queue's page failed on MySQL** whenever a line gave a purchase back in full and the site filled in which one. SQLite, which every test runs on, allows that query. It was found by running the whole suite on MariaDB, and a test on SQLite now catches it.
- **An order's encumbrance divided between funds** on its own page stays one: the new part keeps its purchase order line. The next upload used to take it for missing and encumber it twice.
- **An encumbrance reopened by an undo or a credit** keeps the day it was made. A bill that belonged to it could be passed over, or one that didn't could be chosen.
- **Queue:** the dollars on the tile follow the count as rows are settled and undone, and the *Settle* button names what is left on the line.
- **Entry page:** the amount can be typed with or without its minus, as on the split page. After a failed save the boxes keep what was typed and the rest of the page shows what is saved.
- **Kind of income:** choosing one with no fund of its own brings back the account's fund.
- **Tags** say *ISD on 2 bills* and *Number on 2 requests* where a number fits more than one.
- **Suggestions:** when several lines of a request share a name or a category, none is filled in and the person picks.
- **Imports:** an amount is read right however the file writes it (a typeset minus, brackets inside a currency sign, an exponent). A row whose date can't be real, or whose amount is too large to keep, is listed as an error and the rest of the file goes in. The banner counts the unmapped categories it doesn't name.
- **Purchase orders:** a report can be saved with nothing ticked, since its invoice numbers are what match charges later. A line gone from an order is named. A cut in Workday that was left unticked is offered again, unticked. A bill already in the queue when its order was encumbered isn't matched to that encumbrance, and says why. Its line leaves *Match & settle all*.
- **Undoing a supplier's credit** whose money a later bill has used says how much to take off the encumbrance by hand.
- **Owed to LNL** names who the bill is to, which on a multi-bill need not be the event's client. The dashboard's two figures follow the side chosen, and both link to the report.
- **Income by source** on the dashboard counts what SGA returned of money it had taken back, as the reports do.
- **Balances** for a year that hasn't started are those of its first day.
- **Billing:** an event in a group offers *Bill with its group*. An event left off its group's bill can still be billed. A multi-bill comes to less than $1,000,000, and a change that would pass it is refused with the total.
- **A sent multi-bill whose prices moved** says that the invoice keeps its total until someone updates it.
- **A budget or request form left open** while someone deleted a line says so, and how to go on.
- **SGA report forms** no longer ask to settle money that SGA took back, which was never going to be on them.
- **A client whose category says what it counts as** can have any fund. Its page still points out that the two disagree.
- **Books file:** when a row names a person, event, client or multi-bill that the import can't find, it stops and names it. A damaged number, a missing column or an id that can't be one is listed as a problem, and nothing is half replaced.
- **Small things:** *Save anyway* pressed twice records one override, a report counts a bill's age from the date on the bill, and a negative *Approved* amount is refused at once.

**People**

- **New member pages** keep what was typed when someone goes back or opens them in a second tab.
- **People pickers** list Active members first, and show the username beside two people of the same name.
- **Temp IDs:** a step pressed twice happens once and tells people once. Someone who presses after another officer's answer goes back to the request, which says where it stands. A request says when its card was returned or lost, and says so when nobody holds the position that should be told.
- **Crew chiefs who need a temp ID:** one whose access was ended early, or who gave the card back, is on the list again, and so is one whose strike is still to come.
- **Card access:** dropping a renewal that was never sent leaves the access ended, so it can be renewed later.
- **Radios:** a table left open sees a radio ID that someone else has taken since.
- **Officers:** a new officer has their own photo or none. A deactivated officer or stand-in is passed over.
- **Welcome email:** the site says so when the person has no email address and none was sent.
- **Hours** on a profile show quarters, and a row with no hours in it no longer counts as an event worked.
- **Slack:** a message from Slack that the site can't read is logged as an error, and Slack doesn't send it again. A welcome or a channel join that Slack refuses is logged too.

**Meetings and projection**

- **Due notices:** one that fails no longer holds up the crew lists due in the same run. One address that can't be written out no longer stops the invites after it.
- **Crew lists** no longer carry the 24 hours' notice warning, which is about the meeting notice.
- **A meeting's events** are in one week's list each, never in both.
- **A film showing made from a series' placeholder** ("CS Social Movie: TBD") lists only that week's nights, and its title is left to type.
- **Renaming a film** renames the showing rights on its open bills.
- **The films page** puts a film shown on the evening of December 31 under the right year, and a license runs out by the day here.

**Analytics, bills and emails**

- **One client alone** (`?client=`) counts each event once, however many clients are on it.
- **The workbook** counts crew-hours and days of notice by the tabs' own rules.
- **Up to an earlier year:** *To check* stops at that year, *Buy or rent* includes it, links keep it, and the charges page has the menu for it.
- **Bills:** the printed parts add up to the total. A cent left over from rounding goes to the category with most of that discount, and an SGA-funded bill shows what LNL doesn't charge with its minus. A bill for a 2012 event has no *Pay with Workday* link, since that form is only for newer events.
- **Letters:** a name somebody typed reads exactly as typed, stars and brackets included.
- **The email previews** match what is sent.
- **API:** a notice for every page is classed as one however its target is typed.

**What every page shares**

- **Name pickers:** a name typed and never picked is an error, "Pick one from the list, or clear the box.", with the name still there. Forms used to save without it.
- **A line someone else removed** says so, and that its red × takes it out.
- **A form sent back** scrolls to its first error when none is on the screen, which on a phone it often wasn't.
- **A form sent after signing in again in another tab** gets a page that says to go back and send it once more.
- **A year typed wrong** is an error beside the date, on calendar notes, copies, meetings and films.
- **Quick search:** *Go to* finds a page by its tab's name and by its own ("MDC", "Card access", "Upcoming"), and Up from the box goes to the last line.
- **Pictures:** one with damaged notes inside it uploads, and a 16-bit gray one keeps its grays.
- **Scheduled jobs** print nothing when there is nothing to say, so cron's mail means something happened.
- **Home sections:** one that has no row can be given one in the admin.

**Documentation**

- About 6,000 statements on the help, reference and developer pages were checked again. Around 90 were wrong or missing and some 45 were loose. 27 help pages changed, permissions now have the names the admin shows, and nine pictures that no page used are gone.
- **Deploying:** the page has the steps for a release with many migrations, for backing up the database and putting it back, and for the next release from start to finish. It says which steps have only been tried on a laptop.

**How it was checked**

- **Figures worked out a second way.** One reader wrote the sums again in plain SQL and whole cents, using none of the site's own, and compared about 30,000 finance figures on a copy with invented odd rows added. Another did the same for about 11,000 figures of analytics and the API. Two wrong figures came of it (who owes a shared bill, and income by source). After the fixes everything agrees, but for how one median is rounded. Bills were also added up for 600 invented events, encumbrances for 300 random cases, purchase orders on paper for 17 histories, and the queue after each step of ten random walks (about 2,450 steps).
- **Old code against new.** Sweeps 1 to 5 were compared with the code before this review on one copy: several thousand pages and answers as up to eight kinds of person, over 2,000 forms sent, and finance's figures, reports, imports and books file. No figure, saved row, email or redirect differs, except where a sweep meant it to. Two faults were found and fixed: a test helper that failed at random when a minute-long cache ran out, and one small fault that this review had brought in. After sweep 6, finance, the bills and the emails were compared again, and each difference was traced to a fix listed above.
- **Whole paths, walked in a browser with invented people:** an event from request to closed, a film with three nights, a cancellation taken back, a rental, a shared bill, a new member from first sign-in to Active, a change of officers, a meeting with its notices, a client and a request for a temp ID. The walks gave 35 findings. Most are fixed above. The rest are questions, or are for the maintainer to choose.
- **Damaged files:** about 4,300 broken books files, 27,000 damaged pictures, and Workday files that were empty, had only a header, or were not Workday files at all.
- **Dates:** the clock set to leap day, both clock changes, midnight, New Year and July 1. Twelve billing tests that failed when a run crossed midnight no longer do.
- **MariaDB 10.5.** The first sweeps said that no server was on the review machine. There is one. All 218 new migrations went forward on a copy of the real database. About 13,000 pages were opened, all 15 scheduled jobs ran twice, and the finance and books tests chosen for it pass. Check-ins, hours, settling, matching, undoing and replacing the books each came out right when several people did them at once. A backup was put back over a half-migrated database, and every table came back the same. Then the whole suite ran there: beside the queue's fault above, about 30 tests fail for reasons of their own (they expect the first row to be number 1, or look for SQLite's quotes). `docs/develop/contribute.rst` has the command.

**Checked by reviewers who had not seen the work**, one to an area. They ran the new tests on the old code, and tried to break each fix by another road. They then made 274 deliberate one-line mistakes. The tests nearest to the code missed 73 of them. 58 of those now have a test that fails on the mistake. The other 15 change nothing anyone would see, are caught by another app's tests, or are small. 408 tests are new in this sweep. These fixes were wrong or went only part of the way, and are put right:

- A Workday cut left unticked came back ticked, and the page showed the old amount as ordered.
- Some ways of writing a negative amount were still read as positive.
- An entry saved against its line's sign could not be saved again.
- The limit on a multi-bill was asked only when a charge was typed.
- *Bill with its group* led nowhere for an event left off its group's bill.
- The books import still left out three kinds of link without saying so.
- A typed name in a letter still lost some of its signs.
- The page that notices someone else's change came up when nobody else had made one: after the browser's Back button, or when services were saved or the event confirmed in another tab.
- A name already in a list of names, picked again, stopped the form from saving.
- The second officer to answer a temp ID request got the wrong page, not word that it was answered.

**Small choices made on the way**

- **The "changed since you opened it" page** asks once. What a person saved from the same page themselves doesn't count. A report that is still a draft isn't asked about, because its page saves it as it is typed.
- **A meeting notice or crew list is scheduled at least 15 minutes ahead** of the meeting, because the job runs every 15 minutes and could miss a later one.
- **Bulk add films** takes a year of dates at a time, since it draws a row for every week.
- **Changing a meeting's type tells nobody.** Emailing the old and the new list was built and taken out again, because it is mail to whole lists that nobody had asked for. The help page says to tell people yourself.
- **Someone who chose Slack alone for reminders and isn't on Slack** gets none, and the officer is told. Sending an email instead would change how they asked to be told.
- **A Workday cut isn't offered** while a charge for the same line waits in the queue. The charge draws on what is encumbered first, and then the cut can be judged.
- **An unexpected error in a books import** is shown as a problem with the file and is also logged. If a good file is refused, look in the log.
- **A straight apostrophe in a typed name** stays straight in a letter.

**Not checked:** real WeasyPrint, so look at an SGA-funded bill and a 2025 bill with a discount drawn by CI before the deploy, because their rows changed. The temp ID steps pressed at the same instant on MariaDB. An invite opened in Outlook. Real mail, Slack and Microsoft sign-in. The deploy page's steps on the server.

## Left alone

Found in one of the six sweeps and not changed on purpose. What waits for an answer is under *Questions*, and what waits for the merge with `agent-docs` is at the end of sweep 3.

**Every page**

- **Reloading after *Skip to the page*** opens a record page at its first tab, because the link leaves its mark in the address. The link is plain HTML with no script behind it, and the case is rare.
- **Printing a record page** prints only the tab that is open. That is what is on the screen.
- **The gray dash** for "doesn't apply" is fainter than text should be. `DESIGN.md` makes it a mark, not something to read.
- **The month calendar's entries** are about 20px tall on a touch screen. The calendar library sets that height.
- **The find box** waits on the browser laying out a long table, not on its script. A faster script was built, measured and undone.
- **The menu is worked out again on each page.** A copy kept between requests would be wrong after someone's groups change.
- **The renderer finance uses for long menus** was tried on every form. It gains nothing outside finance and the admin.

**Events**

- **Two clients or two programs can have the same name.** Nothing goes wrong, and two clients may really share a name.
- **An event with several clients and no payer** goes to the first client by name. The page warns, and naming the payer settles it.
- **Two tabs of one unfinished report:** the later save wins. The page saves a draft by itself, so a question each time would only be in the way.
- **Duplicating an event saves its crew one row at a time.** Each save writes the row's history and sends its reminder, which saving them together would skip.
- **The calendar feed** takes about half a second to build. The time is in the library that writes it, and the answer is kept for 15 minutes.

**Finance**

- **A payment in parts over a shared bill** is split to the cent each time, so one show's share can read a cent more or less. The totals and what is owed are right.
- **A line settled in another tab** stays in the queue's count until the page is reloaded.
- **The ledger's download leaves out Services and the receipt,** as the code and the help page say. It has every other column.
- **A report whose own dates start before the books** has no warning about it. Only a year it is compared with has one, and a test keeps it so.
- **The note under a row of *Owed to LNL*** gives the event's kind of client, also when someone else pays the bill.
- **Amounts and dates written in ways Workday doesn't write them** (one bracket missing, `CR` after the number, the day before the month) are read as best they can be. Refusing more shapes risks refusing real rows.
- **The ledger's bulk change** takes about 30 statements an entry. Most are Django's own checks, and the page's rule is to check every row.
- **Paid multi-bills are still priced** when the Billing page is drawn. Skipping them would save well under a tenth of a second and add a rule about money.
- **The queue sends its menus with every row.** Filling them by script would leave them empty for anyone whose scripts don't load.
- **The admin's page for a funding request** scrolls sideways. Its lines are edited on the site's own page.

**Analytics, bills, emails and the API**

- **An old-style bill** counts gear priced line by line in its total and doesn't list it, and writes a credit as `$ -25.00`. It is for older events, and newer ones have the 2025 bill.
- **The API isn't paged.** Paging would change the shape that the club's website reads.
- **The website asks whether an answer is still good** every time (`no-cache`). Letting it keep one for a minute could show a canceled event a minute late.
- **PDFs** take as long as the library that draws them.
- ***Add to calendar*** is only in an email's drawn half, not in its plain-text half.

**People, meetings and projection**

- **Officer photos are kept by a browser for an hour only.** A new photo has the old one's address, so a longer time would show the old face.
- **Posters are sent larger than they are drawn.** A smaller copy means a second stored file and a migration. Posters below the first are fetched as they come near.
- **The public films page isn't cached.** It is three queries.
- **Invites to a new meeting go out one by one** while the page waits, so nobody sees who else got one, and the page can say which meetings' invites failed.
- **A canceled meeting's email** goes to today's subscribers of that kind of meeting, who may not be exactly the people who got the invite. A change to the list between the two is rare.

**The code and the deploy**

- **`reports.work_split` and `activity_trends`** are long and stay whole, settled by an earlier review and pinned by tests.
- **`workflow.move`, `copy_event`, `next_step` and `duties`** are long and flat, and read better in one piece.
- **Finance's views that move money** are nested four deep: a try, a transaction, a loop and a condition, each needed.
- **The broad `except`** around each scheduled job and each email is meant. One that fails must not stop the rest.
- **The shared bill's invoice** repeats the 2025 bill's column headings. Sharing them would rewrite the whole file for its line endings.
- **Some migrations can't be undone where there are rows,** in `events` and `devices`. They are committed, so they aren't edited. The way back from such a release is the backup (`docs/develop/deploy.rst`).
- **A few help texts in the admin** are behind the code, such as the one for Workday imports, which also take .xlsx. Each change is a migration, so they wait for the next one.
- **Twelve card access tests use dates in the spring of 2030** and will fail once it has passed.
