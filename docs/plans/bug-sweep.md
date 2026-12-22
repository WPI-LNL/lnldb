# Bug sweep, December 2026

Run 2026-12-16 and 17 with `bug-sweep-prompt.md`, on branch `bug-sweep` from `claudes-plan` at 33028323. `claudes-plan` was merged in on 2026-12-17 (bdf5467e, up to 14f8835c: the emails on one base, and Films), and everything it brought was swept the same way. Status: **merged into `claudes-plan` on 2026-12-17, through `docs-cleanup` (2dc01242), and reviewed by the maintainer the same day.** The sweep itself pushes nothing; the branch is on GitHub because it is pushed from Dillan's computer.

## Summary

- **54 commits, then the merge, 13 more, and the answers to the questions.** Each fix that changes what the site does has a test that failed without it, except the few marked *(no test)*, which were checked in a browser or change nothing a test can see.
- **The whole suite, after the merge:** 3,399 tests, 3 failures, all known and only on Windows (two need WeasyPrint, one a path's slashes). It started at 3,306 with 5: one only ever failed on Windows and now passes, and one read other checkouts.
- **One migration of its own** (`accounts.0021`, from answer 13), and two the merge brings (`projection` 0008 and 0009). All three went forward, back and forward on SQLite and MariaDB 10.5, empty and on copies of real rows. No new dependencies, and `ldap3` is gone. `makemigrations --check` is clean.
- **Security findings aren't here.** They are in `bug-sweep-private.md`, on Dillan's machine and in no commit. Read that file first.
- **All 20 questions are answered** (below). What is left of them is in `deploy.md`.

| Severity | Fixed here | Questions | Left alone |
|---|---|---|---|
| High | 4 | 1 | 0 |
| Medium | 21 | 9 | 7 |
| Low | 24 | 10 | 12 |

A row below can hold several findings. Severity: **high** loses or corrupts data, or stops a page people rely on; **medium** gives a wrong result or an error page; **low** is a rough edge.

### The merge
Ten files conflicted:
- **The seven email templates are `claudes-plan`'s.** It rebuilt them, and they already escape what people typed, fix the crew list's link and message, and put the key in the pay link.
- **`projection/forms.py` and `projection/views.py` keep both sides:** Films, and the sweep's `check_can_change_request`, `approved` only on the Head Projectionist's form, and `pit_complete`. The training request emails are plain text, as the new base asks for.
- **`docs/plans/README.md`** has both rows.

Four tests failed on the merged code and passed on each side alone. Three were the sweep's own, written for the old email templates. The fourth was a real fault in the new film search (the first row of "After the merge", below).

### Covered
- Read through: the views, forms and permission rules of events, accounts, meetings, projection, trainings and laptops; the API, calendar feeds, search, PDFs and email. In finance, billing, the import, the ledger and what the findings named.
- All 21 files of the December review in `runtime/code-review/`: each finding is accounted for at the end.
- 85 pages as an officer, 19 as a member and 13 as a client, in light and dark mode at desktop and phone width. No page crashed, and no script failed.
- After the merge: every file it changed, read in full; the film, movies and email preview pages (21 as an officer, 2 signed out) in light and dark mode at both widths; and attaching, removing, deleting and uploading a poster clicked through in a browser.
- Menus, the column chooser, pickers, the date picker, the calendar's views and tooltips, search as you type, rows added and removed, and the confirmation dialog, in a headless browser.

### Not covered
- **The rest of finance, line by line:** reports, balances, funding, purchase orders, projects and most of the books transfer were opened in a browser or read only where a finding led.
- **MySQL.** Everything but the migrations ran on SQLite. Two requests at the same moment were imitated, not run.
- **WeasyPrint.** It isn't on this machine, so invoices were checked as HTML.
- **Outside services:** Microsoft, Slack, 25Live and real email were stood in for.
- The admin was opened only where a finding led there, and long pages were looked at down to their first screens.

---

## Fixed

### High
| What went wrong | Where | Proof | Commit |
|---|---|---|---|
| Checking out twice at once, as a double tap does, doubled the hours (2) | `events/crew.py` `finish` | 2 hours filed twice came to 4 | ac90e083 |
| Sorting the event list by client dropped events off the end: one with two clients took two rows, and the page count stayed the same (34) | `events/views/list.py` | Test with an event of two clients | f896a920 |
| A mail server that is down undid adding a file, sending a worktag, or moving or deleting a meeting (43) | `events/views/flow.py`, `meetings/views.py` | Error page, and the change gone | 6cf5ac8d |
| On a MySQL without its time-zone tables, the public calendar, search by date and two emails would find nothing, and a term's meetings could be made twice (1). Whether production has the tables isn't known; this works either way | `data/dates.py` | Test that keeps the look-ups out; not run on MySQL | 043f05da |

### Medium
| What went wrong | Where | Proof | Commit |
|---|---|---|---|
| A double click on "Make the meetings" made a term's meetings twice (102) | `meetings/terms.py` | Test | 07a64fff |
| Someone with no email on file in WPI's directory got one made of their first letter, so their mail went to a stranger (58, 65) | `accounts/graph.py`, `ldap.py` | `j@wpi.edu` in place of `jexample@wpi.edu` | b0913e93 |
| The site couldn't start while Microsoft's sign-in service was unreachable (57) | `accounts/graph.py` | Test | b0913e93 |
| A Slack outage was an error page on every profile (64) | `slack/api.py` | 500, now 200 | 10623db1 |
| The search box showed nothing when a group's report matched (31) | `data/views.py` | 500 | bcd1cfca |
| Pay links in a bill email's text didn't open for someone not on the client (80) | `site_tmpl/emails/` | The key was missing | 83e31a4c |
| The crew list email: dead "View Online" link, the VP's message missing from its text, wrong day in the subject after 7 PM (66, 79) | `site_tmpl/emails/`, `meetings/models.py` | 404 | bc0b6694 |
| A PIT that had been taken away stayed so after retraining, and two rows for one level were an error page (63) | `projection/views.py` | Test | cec35c13 |
| A double click on an import's Confirm was an error page after a correct import (5); a refused Settle showed a Python list (6) | `finance/views/ingest.py` | 500; `['Cannot settle...']` | 79d3a010 |
| A bill could be edited or deleted under another event's address (11) | `finance/views/billing.py` | 200, now 404 | 57f94898 |
| An event that couldn't be priced became $0 with nothing in the log (7) | `finance/calculators.py` and others | Test | 94521ab7 |
| Renaming a fund made every closed year look changed (47) | `finance/balances.py` | Test | e6eb087b |
| A worktag or 25Live code was saved with whatever followed it (45) | `events/forms.py` | `1234-CC x` accepted | 370befb5 |
| The API answered wrong values with a server error, and ran a query for every event (61) | `api/views.py` | 500, now 400 | 656461b5 |
| Unticking "Time not known yet" let an event go without times (74) *(no test)* | `static/js/event-times.js` | Browser: required, not required, required again | 744bfb40 |

### Low
| What went wrong | Commit |
|---|---|
| Event addresses with letters in the number were server errors (69) | ae3ea5e0 |
| Changing your own password signed you out; a member in two groups was listed twice as having no MDC (69) | 1a3bd5dc |
| "Open in 25Live" opened an event called None (73) | a99a39dc |
| Multi-bill messages wrote `1250.00` for `$1,250.00` (10) | 3bcd8256 |
| The ledger asked about 190 more questions of the database per page than it needed (40), and an event's page asked again for each person (72) | 593661f4, f5b3f885 |
| A credit on an invoice read `$-25.00` (83) | ad03f022 |
| Templates: Google's script was loaded with no ID set, plain-text emails held HTML tags, two misleading links, a dialog nothing opened (73, 83) | a57ade2e |
| ` -- ` showed in finance's sentences (30) *(no test)* | dc20e7b5 |
| Slack's edit notices gave UTC times. **New** | f2bf36d1 |
| Admin pages that drew a menu of every event; archived and repeated clients in a picker (69) | 28243a33 |
| "My organizations" listed a client twice for someone who owns and belongs to it. **New** | 623480d7 |
| Lists printed "None" for no LNL contact; the decline page said "Cancelled reason"; finance's Projects page was one letter wide on a phone. **New** | 5ba54451 |
| A confirmation's red button said "×", not "Remove". **New** *(no test)* | ed5a4896 |
| 2012 events always showed the "other services" icon (52) | cb97b627 |
| Tests that couldn't fail, and a real name in one (82, 91, 92, 96, 97) | 1bf05f3f |
| Test runs filled, and could delete from, a developer's media folder (89); a patch no longer needed (98); tests that ran twice (99) | 87822e31 |
| Tests that failed for no reason: one read other checkouts, one raced the clock (85) | 731d6d93, b32c7ebe |
| Code and imports nothing uses (19, 67); the deploy page names the settings a server must have (59, 76); a tool left real rows in the temp folder (86) *(no tests)* | 158b880f, e5811926, 0637fe8d |

### After the merge
In the Films pages, the bulk movie form and the emails.

| Severity | What went wrong | Proof | Commit |
|---|---|---|---|
| Medium | On a MySQL without its time-zone tables, searching for showings by date would find nothing (the same fault as 1) | The test that keeps the look-ups out | bdf5467e |
| Medium | In the bulk form, a sentence in brackets after a title, or a very long title, would stop the whole batch on MySQL: it is read as the format, which holds 32 characters | 59 characters saved on SQLite; not run on MySQL | 69997b22 |
| Medium | "Make a film from this showing" on a *Movie TBD* ticked the next weeks' *Movie TBD*s too, and attaching renamed them all for the wrong film | Test | 51feb688 |
| Medium | A film whose poster file is gone from the disk couldn't be edited at all | 500 | 53aea951 |
| Medium | A training request, or its approval, was an error page when the mail server was down. The first pass missed it (43) | `OSError` from the page | 3414a25c |
| Medium | The steps after the deploy gave the AHP group three Film permissions and not `view_film`, without which they see no tab, and every save ends on a refusal | 403 after saving | b9be84a5 |
| Low | Searching by a day that doesn't exist was an error page | 500 | d7d4d326 |
| Low | *Movie TBD* showings attached together could be numbered backwards | Saturday became #2 | b008b93d |
| Low | The search stopped at 100 events and didn't say so | Test | 7c6f5bc8 |
| Low | "LNL Presents: TBD" in the bulk form made a film called TBD, which goes on the public page | Test | cbc52f21 |
| Low | On a phone the bulk form's Film box was about 25 pixels wide *(no test)* | Screenshot | 18f664aa |
| Low | Words: an advertised film's page said it was on the public page when it might not be, and a meeting notice opened on the web had no tab title *(no test)* | Read on the page | a81115ff |

---

## Answers

Dillan answered all 20 questions on 2026-12-17, and all that could be built then were, each with a test that failed without it, except 12 (words) and 13 and 15, which take things away or are CI's own. The questions are kept below as they were asked.

| # | Answer | Where it stands |
|---|---|---|
| 1 | Leave those overrides out, off the expected count, and list them in the report | Built: 1f863d78 |
| 2 | Saving a kind with a purpose takes it from whichever had it | Built: 808c73f6 |
| 3 | A code counts only within a year of the line's date | Built: 01a28e62 |
| 4 | Whole words and their plurals | Built: 76cb8f6c |
| 5 | Only at the start | Built: dbbb56b9 |
| 6 | The API leaves expired notices out | Built: 143fd190 |
| 7 | Delete the `/welcome/` page, which nothing links to, and send its address to Home; the link on a client's Home says what it opens, My workorders | Built: 0592bfbb. On review the maintainer dropped the redirect too: `/welcome/` is not found, since no page or email links to it |
| 8 | Empty them on production, when the clients are sorted | After the deploy (`deploy.md`) |
| 9 | The two forms come back filled in with a message; the membership is saved with a warning | Built: 07f516b4 |
| 10 | Nobody runs `scrape_ldap`: remove it | Built: 026f8ace |
| 11 | Leave it as an error, so every $0.00 line is looked at | Nothing to do |
| 12 | Make finance's rule the same as the rest of the site's, which has no rule against hint words. The seven boxes stay | Built: 0066c62b |
| 13 | Remove the texted code | Built: a4433f39, with migration `accounts.0021`. `User.carrier` keeps its column, unused |
| 14 | Delete the finished commands; `import_real_events` needs `DEBUG` | Built: 0650e79b. `close_finished_events` stays: production still has to run it (`deploy.md`) |
| 15 | flake8 and missing migrations in CI now, MariaDB before the deploy | Built: ec92dc6a. MariaDB is in `deploy.md` |
| 16 | Monday everywhere | Built: e9a85053 |
| 17 | The form's labels | Built: b06953ba |
| 18 | Rename the group and the bill's line while they still say "Movie TBD" | Built: ba7afb77 |
| 19 | One past the highest number in use | Built: 84b479b9 |
| 20 | The title alone means the film without a year | Built: 6ad0b089 |

## Questions for the maintainers

Each has the choice I'd make first.

### High
1. **The books import refuses the whole file if any Workday line was ever removed** (*Remove this line* on a transaction). Removing one keeps an override that points at a line no longer there. The import leaves it out with a warning, then finds one row fewer than the file says and keeps nothing. An override on a bill does the same without `--take-billing`. Proved with the import's own test fixture. The local copy has no such override, but the Treasurer's laptop may. *(`finance/books/load.py`)*
   - **I'd** take what was knowingly left out off the expected count, and list it in the report.
   - Or carry the override over with nothing to point at, which keeps the record of why the line went.
   - Either way, **count them on the laptop first**: overrides whose rule is `line-removed`.

### Medium
2. **Clearing the "purpose" of the default event kind breaks New event** (37; proved, 500). A plain refusal would leave no way to move the purpose to another kind, because two can't hold it at once. **I'd** let saving a kind with a purpose take it from whichever had it.
3. **Product names are read as terms** (41; proved): "E26 lamps" is taken as E-Term 2026, and "A24 rights" as A-Term 2024, so the right event isn't suggested. **I'd** accept a code only within a year of the line's own date.
4. **"Contains the whole word" also matches the start of longer words** (15; proved: "cab" matches "cable"). **I'd** match whole words and their plurals. First look at which rules lean on it.
5. **A fund code matches inside a longer number** (14; proved: 220 matches "9220 Other"). The docstring says it's meant to. **I'd** match only at the start, as the partition codes do.
6. **Website notices never expire in the API** (proved: one that ended three days ago is still sent, with its end date). If the static website checks the date itself, nothing is wrong. Otherwise **I'd** leave expired ones out.
7. **Two ways to ask for an event may go nowhere.** A client's Home says "Request an event" and opens My workorders, which has no form. `/welcome/` links to `/workorder`, which LNLDB doesn't answer. **I'd** point both at the static website's page, if it has one.
8. **Dozens of clients have "(" as their phone number,** left by an old input mask. The box is required, so "(" passes. **I'd** empty them when the clients are sorted after the deploy.
9. **The client request form loses what was typed when the mail server is down** (43), because the email is all it makes. Starting a client's transfer and making someone an associate member (the welcome email) send the same way (read in the code, not run). **I'd** show the form again with a message for the first two, and save the membership with a warning that the welcome wasn't sent.

### Low
10. **The directory password is never used** (65): an import that always fails hides it, so `scrape_ldap` searches without signing in. Fixing it starts using whatever `CCC_PASS` holds on the server. Is `scrape_ldap` still run? If not, **I'd** remove it.
11. **A $0.00 Workday line counts as an import error** (24). **I'd** call it skipped.
12. **Gray hint words in seven finance boxes** break finance's own rule (12). Some say something useful, such as "Same as the encumbrance". **I'd** move those to the help text and drop the rest.
13. **The onboarding wizard still texts a code** (62) though nothing else sends texts, and with more than one worker the step can be lost. **I'd** remove it, which takes a migration.
14. **Four finished or development-only commands** can run on a server (46), and one would fill production with copies of its own events. **I'd** delete the three that are done and make `import_real_events` refuse unless `DEBUG` is on.
15. **CI checks neither flake8 nor missing migrations, nor runs on MySQL** (21, 75). The apps are now clean of unused imports. **I'd** add the first two now and a MariaDB job before the deploy.
16. **The date picker's week starts on Sunday, the calendars' on Monday.** On purpose?
17. **An event's history names fields as the code does** ("Fields changed: datetime_end"), and so do the emails. **I'd** use the form's labels.

### From the merge (18 medium, 19 and 20 low)
18. **"Movie TBD" stays behind after the film is chosen** (new; proved): the showings are renamed, but their group keeps the name, and so does the client's line "Showing rights: Movie TBD", which is on the bill. F18 says the event's is the only name ever rewritten. **I'd** rename both while they still say "Movie TBD".
19. **Two showings of a film can get the same number** (new; proved): take #1 off a film with two, attach another, and it is #2 again. Numbers come from how many there are. **I'd** go one past the highest number in use.
20. **A film without a year can't be picked in the bulk form once another has its title** (new; proved): "Dune" asks for a year, and any year finds the other one or makes a third. Typing "Up (1984)", "Up (2021)" and "Up" in one batch is an error page. **I'd** take the yearless film when no year is typed.

---

## Left alone: for you to fix, or not worth it now

### Medium
| Finding | Why, and where to start |
|---|---|
| Two people settling the same Workday line at once can both draw one encumbrance (4) | Locks in five places where money is written, and it needs a test on MySQL. `finance/views/ingest.py` |
| The finance dashboard runs about 290 queries (8) | Three causes, listed in `03-finance-speed-and-structure.md`. Share the fix with the analytics plan |
| **Nine tests start failing on known dates: 6 May, 1 July and 10 August 2027** (93) | Needs the clock moved to check. Do it before May |
| A finance test file reads the developer's real database as it loads (90) | Changes how five files build their dates |
| Money rules live in a view file, and library code imports from views (9) | A move of 300 lines, best on its own |
| `serve_file` needs files on local disk (18) | Only matters if S3 is ever switched on |
| Row numbers assumed, superusers by default and other weak spots in older tests (85) | About 100 tests to touch |

### Low
| Finding | Why |
|---|---|
| The same thing written many times (20, 68, 100), tests written twice (99) | Tidying with no change for anyone, and it would hide the fixes in this branch |
| Comments that tell old history (27), an untrue comment (28), imports inside functions (29), branch-only variables (26), style (30) | The same |
| The file decoder's dead branches (23) | Harmless |
| Query-count tests that could fail on a slow machine (94), logging switched off in test files (95), small things in tests (101) | Not seen failing |
| Dates with their own format strings (73), the rest of the template list (73, 83) | About 200 places, better as a `ui-pass` |
| Other small things (69, 74): thresholds in code, names looked up in code, `'vtext.com'` listed twice | Each needs a small decision |
| The queue's Projection filter and tag could disagree (16) | Only for a code such as `315-AGX`. None of the lines here has one |
| A show's name used more than ten times (42) | **Couldn't reproduce:** the right year was picked out of 16 |
| The ledger's bulk bar says "updated" when a side didn't change (17) | **Not a bug:** the bar has no such action |
| Deleting a film, or changing its poster, leaves the old picture in the public media folder | As other public uploads do. Nothing lists them: `private_files orphans` looks only in the private folders |
| A hand-typed address with `²` for a number, or a date in the year 9999, is an error page on the film pages | The whole site reads numbers and dates this way, and no page links to one |
| S3, `slack` channels, `suggestions_json`, the Snipe client (19, 67) | Kept on purpose, or for a planned project |

---

## Every finding in `runtime/code-review/`

| Outcome | Findings |
|---|---|
| Fixed on this branch | 1, 2, 5, 6, 7, 10, 11, 22, 25, 31, 34, 40, 45, 47, 57, 58, 64, 66, 72, 79, 80, 82, 89, 91, 96, 97, 98, 102 |
| Partly fixed; the rest is a question or left alone above | 19, 30, 43, 52, 59, 61, 62, 63, 65, 67, 69, 73, 74, 76, 83, 85, 86, 92, 99 |
| Questions above | 12, 14, 15, 21, 24, 37, 41, 46, 75 |
| Left alone above | 4, 8, 9, 16, 18, 20, 23, 26, 27, 28, 29, 68, 90, 93, 94, 95, 100, 101 |
| Not a bug, or not reproduced | 17, 42 |
| In the private file | 3, 33, 44, 48, 49, 50, 53, 54, 55, 56, 60, 70, 71, 78, 81, and parts of 59, 61, 63, 65 |
| Fixed before this sweep | 35, 36, 51 |
| Nothing to do | 84 (the tests it lists were changed with their fixes), 87 |
| For the old analytics branch | 13, 32, 38, 39, 77, 88: read `20-old-analytics-branch.md` before taking a part from it |
