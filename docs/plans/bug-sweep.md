# Bug sweep, December 2026

Run 2026-12-16 and 17 with `bug-sweep-prompt.md`, on branch `bug-sweep` from `claudes-plan` at 33028323. Status: **waiting for Dillan's review.** The sweep itself pushed nothing, but the branch was pushed to GitHub from Dillan's computer while it ran; the last commits are only there.

## Summary

- **54 commits.** Each fix that changes what the site does has a test that failed without it, except the few marked *(no test)*, which were checked in a browser or change nothing a test can see.
- **The whole suite:** 3,342 tests, 3 failures, all known and only on Windows (two need WeasyPrint, one a path's slashes). It started at 3,306 with 5: one only ever failed on Windows and now passes, and one read other checkouts.
- **No migrations, no new dependencies.** `makemigrations --check` is clean.
- **Security findings aren't here.** They are in `bug-sweep-private.md`, on Dillan's machine and in no commit. Read that file first.
- **17 questions** wait for an answer below. The books import one should be settled before the deploy.

| Severity | Fixed here | Questions | Left alone |
|---|---|---|---|
| High | 4 | 1 | 0 |
| Medium | 15 | 8 | 7 |
| Low | 18 | 8 | 10 |

A row below can hold several findings. Severity: **high** loses or corrupts data, or stops a page people rely on; **medium** gives a wrong result or an error page; **low** is a rough edge.

### Merging it
`claudes-plan` gained five commits during the sweep (the emails on one base, and the start of Films), and merging conflicts in ten files:
- **The seven email templates: take `claudes-plan`'s.** It rebuilt them, and already escapes what people typed, fixes the crew list's link and message, and puts the key in the pay link. The tests here for those still apply.
- **`projection/forms.py` and `projection/views.py`: keep both.** Films is new there; from here, keep `check_can_change_request`, `approved` only on the Head Projectionist's form, and `pit_complete`.
- **`docs/plans/README.md`:** keep both rows.

The crew list's subject (the day of an evening meeting) is fixed only here. Run the whole suite after the merge.

### Covered
- Read through: the views, forms and permission rules of events, accounts, meetings, projection, trainings and laptops; the API, calendar feeds, search, PDFs and email. In finance, billing, the import, the ledger and what the findings named.
- All 21 files of the December review in `runtime/code-review/`: each finding is accounted for at the end.
- 85 pages as an officer, 19 as a member and 13 as a client, in light and dark mode at desktop and phone width. No page crashed, and no script failed.
- Menus, the column chooser, pickers, the date picker, the calendar's views and tooltips, search as you type, rows added and removed, and the confirmation dialog, in a headless browser.

### Not covered
- **The rest of finance, line by line:** reports, balances, funding, purchase orders, projects and most of the books transfer were opened in a browser or read only where a finding led.
- **MySQL.** Everything ran on SQLite. Two requests at the same moment were imitated, not run.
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

---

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
8. **61 clients have "(" as their phone number,** left by an old input mask. The box is required, so "(" passes. **I'd** empty them when the clients are sorted after the deploy.
9. **The client request form loses what was typed when the mail server is down** (43), because the email is all it makes. **I'd** show the form again with a message.

### Low
10. **The directory password is never used** (65): an import that always fails hides it, so `scrape_ldap` searches without signing in. Fixing it starts using whatever `CCC_PASS` holds on the server. Is `scrape_ldap` still run? If not, **I'd** remove it.
11. **A $0.00 Workday line counts as an import error** (24). **I'd** call it skipped.
12. **Grey hint words in seven finance boxes** break finance's own rule (12). Some say something useful, such as "Same as the encumbrance". **I'd** move those to the help text and drop the rest.
13. **The onboarding wizard still texts a code** (62) though nothing else sends texts, and with more than one worker the step can be lost. **I'd** remove it, which takes a migration.
14. **Four finished or development-only commands** can run on a server (46), and one would fill production with copies of its own events. **I'd** delete the three that are done and make `import_real_events` refuse unless `DEBUG` is on.
15. **CI checks neither flake8 nor missing migrations, nor runs on MySQL** (21, 75). The apps are now clean of unused imports. **I'd** add the first two now and a MariaDB job before the deploy.
16. **The date picker's week starts on Sunday, the calendars' on Monday.** On purpose?
17. **An event's history names fields as the code does** ("Fields changed: datetime_end"), and so do the emails. **I'd** use the form's labels.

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
