# Bug sweep 2, December 2026

Run 2026-12-18 with `bug-sweep-2-prompt.md`, unattended, on branch `bug-sweep-2` from `claudes-plan` at 8e541209. It covers the 58 commits since the first sweep (`bug-sweep.md`, merged at 2dc01242). Status: **finished, its questions answered and the answers built (9f7f8e1b), and merged into `claudes-plan`.** What follows is as it was written on the day.

## Summary

- **Four fixes, each its own commit,** and this write-up. The three that change what the site does each have a test that failed without the fix (two new tests, and one made stricter). The fourth is docs and comments.
- **The whole suite:** 3,557 tests passed before the sweep, and 3,559 pass after it, on SQLite.
- **No migrations of its own.** The 47 migrations added since 2dc01242 went forward, back and forward on empty SQLite, a copy of the local database and empty MariaDB 10.5. No committed migration was edited, and no model change lacks one.
- **Security findings aren't here.** They are in `bug-sweep-2-private.md`, in no commit: two findings, both fixed, and the dependency audit. Read that file first.
- **Seven questions wait for an answer** (below): two medium, five low.

| Severity | Fixed here | Questions | Left alone |
|---|---|---|---|
| High | 0 | 0 | 0 |
| Medium | 2 | 2 | 0 |
| Low | 2 | 5 | 6 |

The table counts the two fixed security findings (one medium, one low). Severity: **high** loses or corrupts data, exposes sensitive data, or stops a page people rely on; **medium** gives a wrong result or an error page; **low** is a rough edge.

### Covered

- **The access app, read in full:** every view, form, model, template, job, signal and admin class, with the menu entries and the groups' permissions in `fixtures/groups.json` and on the local copy. Four candidate faults were tried with throwaway tests; one was fixed and three are questions.
- **Home by role:** `events/home.py` and `partials/_home_section.html` read in full, each section's permission compared with its page's, and each list checked for `events/visibility.py`.
- **The American English rename** (f3470b14), by a helper that went through the diff and searched the tree for every renamed name. One real fault, fixed. The stored names (`cancelled`, `FundSource.behaviour`, `QuickLink.colour`, `service_colours.csv`) keep their spelling, and the four migrations it added change words only.
- **Forms changed by the phone and UI passes** (b99bf395, fcc3a0d9, 38f17fc4, c170b0dc, b4d4c086), by a helper that read all 54 changed templates against their views. Nothing lost: every CSRF token, hidden input, submit name and back link is there.
- **General security** in the scope: see the private file.
- **Dependencies:** `pip-audit` on both requirements files. The result is in the private file.
- **Pages:** 28 addresses in all, as a non-superuser officer (the President), an Active member, an account in no group and a superuser, in light and dark mode at desktop and phone width: 280 pictures. No page crashed, no script failed and nothing scrolled sideways. Every refusal was one that should refuse (an Active member on the officers' access pages, someone else's temp ID, a ring's reminder).
- **Docs:** by a helper, the reference and help pages touched since 2dc01242 against the code, the jobs table against the registered jobs (14 and 14), new modules' docstrings, style, real data, and the Sphinx build, which gives the same output as at 2dc01242 (one old warning: the theme's `analytics_id` option is deprecated).

### Not covered

**Done 2026-12-18 in a second session:** the pictures were taken again and every one was looked at, and what was skimmed was read in full. See "Fourth pass" below. The notes that follow are about the first pass as it was run.

- **The pictures were not all looked at.** The check's own report was read for all of them; I opened 8 (Card access, Temp IDs, Keys, a request, Temp cards, Add access, and Home as the President and as an Active member). The rest were deleted unseen.
- **Nothing was clicked in a browser.** Forms were read and covered by tests, not submitted in a page.
- **MariaDB with rows in it.** There is no MySQL copy of real rows on this machine, so the migrations ran there on an empty database only. The whole test suite ran on SQLite only.
- **The scope's other work was only skimmed:** finance's changes, the payer and requester becoming officers-only (559414be), the projection addresses and their redirects, the phone number format, and the projection cleanup command. The letters' editor and the scheduled meeting notices were read for permissions and for script getting through, not for every rule.
- **The admin** was read (`access/admin.py`), not opened.
- **Outside services** (email, Slack, Microsoft) were stood in for by the tests.

---

## Fixed

| Severity | What went wrong | Where | Proof | Commit |
|---|---|---|---|---|
| Medium | In the private file (S1) | `access/bulk.py` | Test | 722ed2b4 |
| Medium | A canceled event no longer looked canceled: on the calendars it lost its hollow, dashed, struck-through look, and in the event lists its dimmed, struck-through row. The class is made from the status's label, which the rename turned to "Canceled", while the style sheets still said `cancelled`. The old test looked for the class only in the style sheet, so it kept passing | `static/css/lnl-theme.css` (5 rules), `static/css/local_styles.css` (2 rules); made in `events/cal.py:303` and `site_tmpl/events.html:92` | A test that reads the class from the label and looks for it in both style sheets; it failed on the old files | a24fb362 |
| Low | In the private file (S2) | `events/home.py` | Test | f2930f59 |
| Low | Docs that said what the code no longer does *(no test)*: the card access help told officers to set an access's status by hand, to choose "Done or Refused", and to remove access by changing its status; none of those exist now. It also said a ring's owner is emailed (they are told by email or Slack). The reference left alumni out of who asks for a temp ID and who is reminded. The jobs table described the missing-chief email by services, not by kind. The duplicating help quoted a tick box by its old spelling. Four stale comments: the access forms' docstring named the removed report upload, a comment sat above a constant that had moved, the key reminder's docstring named the wrong person, and the menu said "removed" for "ended" | `docs/help/access/card-access.rst`, `docs/reference/access.rst`, `docs/develop/deploy.rst`, `docs/reference/meetings.rst`, `docs/help/events/duplicating.rst`, `access/forms.py`, `access/tempids.py`, `access/views.py`, `data/navigation.py` | Each read against the code it describes | cf0408de, a24fb362 |

---

## Questions for the maintainer

Each has the choice I'd make first.

### Medium

1. **An end date changed while a request waits for WPI is recorded as WPI's, and never sent.** Change someone's end date while their access is *Requested*: the form saves it and asks nothing, since the "send or only record" choice shows only for *Active* access. When the request is then marked *Done*, the access goes active with the new date as WPI's own (`wpi_ends`), though WPI was sent the old one. Nothing puts the new date on a later request. *(`access/forms.py:43`, `access/bulk.py:115`. Proved with a throwaway test: sent with June 1, 2031, changed to January 1, 2033, marked Done; the row then said active, ends and WPI's end date both January 1, 2033.)*
   - **I'd** have *Done* record the date that was sent (the line's own), and when the access's date differs by then, put it back to *To request* so the new date goes next time. No migration.
   - Or refuse a change of end date while a request waits, with a message to mark the request first.
   - Or show the same "send or only record" choice for *Requested* access.
   - **Decided 2026-12-18:** the form refuses a new end date while the access is *Requested*; the request is marked first. Done.

2. **Someone who unticked both boxes for "added to a crew" in Preferences hears nothing from Access.** Every Access message goes through `events.tell.tell`, which sends by the person's crew notice preference: email, Slack, both or neither. With neither, a President is never told of a temp ID request to approve, an Advisor of one to put in, a member that theirs was approved or declined, a ring's owner that it went out, and a card's holder to bring it back. New accounts start with email ticked, so this only reaches people who turned it off. *(`events/tell.py:25` and `:38`. Proved with a throwaway test: the position told of new requests with both boxes off, a request asked, no mail sent.)*
   - **I'd** have Access fall back to email when the person has ticked neither, since these aren't crew notices and nothing on the Preferences page says it switches them off.
   - Or leave it, and say on the Preferences page that the choice covers access messages too.
   - Or give access its own preference.
   - **Decided 2026-12-18:** access messages fall back to email when the person ticked neither. Done.

### Low

3. **Someone who approves temp IDs can ask for one for anybody**, a client's account included: the form's picker offers every user, and nothing checks that the person is an Active member, officer or alum, as it does when they ask for themselves. An officer still has to approve it. *(`access/views.py:269`. Proved: a request saved for an account in no group.)* **I'd** refuse it on the form with the same rule as asking for yourself, unless officers need to ask for outsiders, in which case leave it.
   - **Decided 2026-12-18:** whoever it is for must be an Active member, officer or alum too, and the picker lists only them. Done.
4. **Home's *Scheduled jobs* rows link into the admin**, which needs a staff account as well as `data.view_jobrun`, the permission the section checks. A Webmaster who isn't staff gets the admin's login page. *(`events/home.py:387`. Proved: 302 to `/admin/login/`.)* **I'd** leave it if the Webmaster is always staff, and otherwise also ask for `is_staff` before showing the section.
   - **Decided 2026-12-18:** nothing to do: officers are always staff and the Webmaster is a superuser.
5. **Who is a physical card for?** The tick box's help says "For Alumni without WPI ID's only." (`access/models.py:259`), the help page says to tick it "if your own WPI ID won't do", and the Temp cards page says "for alumni and for access that didn't go through in time". The form lets anyone tick it. **I'd** make the tick box say what the Temp cards page says, which takes a words-only migration. ("ID's" there should also be "IDs".)
   - **Decided 2026-12-18:** anyone may tick it, and the tick box, the Temp cards page and the docs all say "for alumni without WPI IDs"; a card for a request made too late is an unwritten rule, for emergencies. Done, with a words-only migration (access 0021).
6. **The help page promises a card reminder that is off until it is set.** It says "You're reminded to give it back a few days after your dates end", but *Remind about cards after (days)* in Temp ID settings starts blank, which means never (`access/models.py:225`). **I'd** set it on production when the cards are entered, and add it to `deploy.md`'s list; or give the setting a starting value.
   - **Decided 2026-12-18:** set it on production; it is on `deploy.md`'s list for after the deploy.
7. **One seeded description is still British:** the Software spend category is seeded as "Licences and anything billed on a recurring basis." (`finance/migrations/0002_seed_reference_data.py:61`), which the spelling test can't see inside a migration. I didn't check which pages show it. **I'd** add a data migration that changes it where it still reads as seeded, with the next finance migration.
   - **Decided 2026-12-18:** changed in the admin after the deploy (on `deploy.md`'s list); the seed is put right when the hardcoded seeds come out of the migrations.

## Third pass, 2026-12-18: forms whose parts don't follow each other

Asked for by the maintainer after the temp ID form was found offering one person's events for another. Three helpers read the whole site, not only the 58 commits: every picker against what the server accepts, every form where one field depends on another or on the address, and every help page outside Access against the code. Security findings are in the private file (S3 to S6).

### Fixed

| Commit | What |
|---|---|
| `9740e545`, `ab78431d` | The temp ID form's person picker lists only who may have one, and picking someone opens the form again with their events. |
| `ccec1166` | A date or time a script fills in shows on the page: New meeting's type defaults, the projectionist form's *Reset date*, the 2012 event form's copy-the-start button. Proved in a headless browser on New meeting only: picking a type sent a start and end while both boxes looked empty. No automated test. |
| `d02567eb` | The key ring hand-off picker lists only who the form accepts. A line that never filtered the projectionist picker is gone. |
| `68f8e714` | Thirteen wrong statements in the help pages: who gets a client handover's link and for how long, who a copied event leaves out (no training check exists), a *Reset form* button that doesn't exist, who hears of a changed or deleted meeting (those subscribed to that type's invites, not attendees), four button and tab names, a finance check described as a refusal, the permission to mark a bill paid, and when the billing digest is sent. |

### Questions

8. **A new event started from a program keeps that program's payer when the program is changed on the form** (medium). *Add an event* on a program's page opens the form with its usual payer and LNL contact filled in (`events/views/mkedrm.py:101`). Change or clear Program and save: `making.prepare` fills them only when empty, so the event is billed to the first program's payer. Read, not run. **I'd** stop filling the two in on opening: `prepare` already fills both on saving from the program finally chosen, and the form already says "Payer from its program or kind" for an empty payer. The cost is that the payer isn't shown until saved. Or have the Program box refill them with a script.
9. **A paid bill can be changed without *Mark unpaid* first** (medium). The help says to mark it unpaid first, and deleting does refuse (`finance/views/billing.py:252`), but `BillingUpdate` (line 144) never checks, and the event page offers *Update*. **I'd** have it refuse as deleting does (`_refuse_paid`); it is a finance rule, so it waits for a yes.
10. **The Preferences row "You're made crew chief" decides every crew notice** (`site_tmpl/preferences.html:30`, `events/tell.py:22`): canceled, back on, rain plan, a position given, "you didn't check out". The help says everyone on the crew hears of a cancellation (`docs/help/events/statuses.rst:35`), which is true only with a box ticked. **I'd** rename the row to say it covers all notices about events you crew. Whether a cancellation should reach people who unticked both is yours to decide; access messages now do (question 2).
11. **Fees and discounts aren't checked against the price list on the server** (low). Only `refresh-event-pricelist.js` unticks a fee the chosen list has no rate for; if its fetch fails the fee is saved. I didn't trace what such a row charges. **I'd** add a `clean` check on the event form, as sub-type against kind has.
12. **The worktag box says "Ends in -AG, -CC, -GF, -GR, or -DE"** (`events/forms.py:1285`, `docs/help/clients/pay-bill.rst:20`) and accepts any two capital letters. **I'd** leave the check loose and reword the help to "such as", unless those five are the only ones Workday has.
13. **Who can see a laptop's administrator password.** The help says active members; the seed (`fixtures/groups.json`) gives it to Officer only; the local copy's Active group has it. **I'd** check production's groups and make the seed and the help say the same.
14. Smaller, words only, left for a yes: quotes' "Exec are told" means the VP's list; the meeting help names a permission "Modify Meeting Details" and ties sending notices to the *New meeting* button, where the code checks `create_mtg` and `send_mtg_notice`; finance's Queue tab needs view and edit in the menu while its page checks only view.

**Decided 2026-12-18:**

- 8: the Program box refills the payer and contact with a script, and leaves alone one someone chose. Done (`1290ae3e`), clicked through in a headless browser.
- 9: a paid bill can't be updated until it is marked unpaid, and its *Update* link is hidden while paid. Done (`76a8273e`).
- 10: the row is renamed *News about events you crew* and says what it covers; cancellations keep following it. Done (`39b95524`).
- 11: traced, and nothing to fix. A fee or discount the price list has no percentage for counts for nothing (`Event2019._percentages_of`), and the event says so until it is put right (`pricing.problems`: "has no percentage for ..., so it counts for nothing"), so no wrong amount reaches a client.
- 12: the Treasurer says the five are examples, so the three worktag boxes and the client help say "such as". Done.
- 13: Active members may see it, so the help is right. The seed (`fixtures/groups.json`) still gives it to Officer only; it is left for the later work on moving away from seeded data.
- 14: the meeting help names the permissions the pages check (`39b95524`). The Queue tab's stricter menu is on purpose (the comment in `data/navigation.py` says so). "Exec are told" is left: every page that calls `tell_exec` says it that way, and whether the VP's list is all of exec is the club's to say.

Not checked in this pass: members, inventory, devices and emails forms beyond a search; views that read ids from a POST without a form; the crew and hours formsets; finance's ledger forms were sampled. About 300 help claims were checked and the helpers listed what they couldn't verify: search behavior, calendar display, term-meeting room warnings, the queue's suggestions and the reports' contents.

---

## Fourth pass, 2026-12-18: the first pass finished

The two parts the first pass left (above, "Not covered"), over 2dc01242 to c45f89df, in a second session.

- **Pictures:** 28 addresses again (the first pass didn't list its 28, so these are chosen afresh from the templates the range changed: Access, Home, the event list, calendar and an event, programs, open positions, meetings and a meeting, the Secretary's pages, finance's dashboard, billing, queue and reports, films and Preferences), as a non-superuser officer (the President), an Active member, an account in no group and a superuser, light and dark, desktop and phone: 448 pictures. Every one was opened by a helper, except the refusal pages, which are all the same page (one was looked at). No page crashed or scrolled sideways. Every refusal was one that should refuse: the Active member is kept out of finance, the officers' Access pages, someone else's temp ID and the Secretary's pages, and the account in no group sees only Home and Preferences.
- **Read in full** by three helpers, each finding proved by a throwaway test: finance's changes; the payer and requester becoming officers-only (559414be), the projection addresses and their redirects, the phone number format and the projection cleanup command; and every rule of the letters' editor and the scheduled meeting notices. One security finding is in the private file (S7).
- **The whole suite:** 3,568 tests pass with the fixes, each new test failing without its fix.

### Fixed

| Severity | What went wrong | Where |
|---|---|---|
| Medium | A list placeholder in a subject (`{meetings}` in the welcome letter's) put a line break in the email's header, so making someone a member gave an error page and their groups weren't saved. A filled subject is now kept to one line everywhere one is made (`letters.fill_subject`) | `emails/letters.py` and the six places that fill a subject |
| Medium | Four production addresses gave "page not found": `training/<id>/update/` (the *Reschedule* link in PIT approval emails already sent), `update/<id>/`, `rm/<id>/` and `list/detail/pdf/`. Each now sends you on, like the others | `projection/urls.py`, `data/tests/test_old_addresses.py` |
| Medium | Onboarding's phone box was a number box, which empties the "(508) 555-0100" form the site writes into it, so the number was saved blank. It is a text box now, as on the profile | `accounts/onboarding.py` |
| Low | The projection cleanup command left a moved event with its old kind's sub-type, so the next edit was refused | `events/management/commands/projection_cleanup.py` |
| Low | The cleanup command refused a list saved by Excel as "CSV UTF-8" (the byte order mark at its start) | the same |
| Low | A bill's email for an event with no client began "Dear None," | `finance/views/billing.py` |
| Low | The multi-bill list had no purple bar for films | `site_tmpl/finance/multibillings.html`, `events/templatetags/projection_marks.py` |
| Low | A comment named `FundBehavior`, a class that is `FundBehaviour` | `finance/models.py` |
| Low | On a phone, an event list's range of days with no times ran off the screen: dates may wrap once stacked | `static/css/local_styles.css` |
| Low | *Remove access* was a tinted red button; removing is a red link (`DESIGN.md`, Buttons) | `site_tmpl/access/access_edit.html` |

### Questions

15. **A scheduled meeting notice still goes out after its meeting was moved, with the old date in its words** (medium). Moving a meeting (Edit, or a term's meetings) leaves its waiting notice's subject, message and `send_at` as they were, so the email can name the old day under a header with the new one, or go out after the meeting. **I'd** warn on Edit and on moving a term's meetings when a notice waits, with a link to it. Or have the job hold back a notice whose meeting has moved or passed and tell the Secretary.
16. **The notice job sends a notice whose meeting has already happened, and retries a failing one every 15 minutes without end** (`meetings/jobs.py`). **I'd** have it skip a notice once its meeting has started, keep it as not sent, and tell the Secretary.
17. **Small things seen in the pictures**, each a choice of words or looks:
    - The temp card buttons say *Returned*, *Lost* and *Found*, which read like statuses next to the status tag; *Mark returned* and the like would say what they do.
    - Billing shows a zero bill as "$0" among "$103.00"-style amounts; finance's rule is that `$0` means zero, so this may be meant.
    - The queue's empty drop-downs show Django's "---------".
    - *Programs* repeats the page title as its first heading.
    - The meeting page's *Edit* is soft gray; `DESIGN.md` says soft blue, as on the event page.
    - On Preferences in dark mode the gray "always" and the locked boxes are faint, and on a phone the tick boxes are small.
    - Someone in no group gets every crew preference (chief reminders, every meeting type's invites).
    - On a phone, Card access's level filter wraps with its last choice alone on a second line.
    - Two quick links on Home have purple tiles. Purple is Projection's alone; their colors are set in the admin.

**Decided 2026-12-18:**

- 15: moving a meeting warns about a notice still waiting, with a link to it (`notices.warn_if_waiting`, on *Edit* and on moving a term's meetings). Nothing changes by itself. Done.
- 16: once the meeting has started the job stops trying, records the notice as not sent and emails the Secretary. Done.
- 17: the temp card buttons say *Mark returned*, *Mark lost* and *Mark found*; the meeting page's *Edit* is soft blue; the queue's empty drop-downs are blank; *Programs* gives its count under the title instead of a heading that repeats it; Preferences reads clearly in dark mode and its boxes are bigger on a phone; Card access's level filter stays on one line and scrolls on a phone. Done. "$0" stays (finance's rule). The no-group account's crew preferences are left. The two purple quick link tiles are changed in the admin after the deploy (`deploy.md`).
- S7 (private file): typed values are escaped in letters' HTML (`letters.escape_markdown`). Done.

### Left alone

- A notice edited and saved in the same instant the job sends it can go twice. The edit page loads the notice again when it is sent and refuses one already gone, so a page left open can't; only two requests at once can.
- A notice whose email went but whose record then failed to save is sent again on the next run. Rare, and the opposite would lose a notice.
- Finance's bulk bar showing over the queue in the pictures: it is fixed to the bottom of the screen and pushed below it until something is ticked, and a full-page picture draws past the bottom. Not on a real screen.
- The past meetings table scrolls sideways inside its box on a phone, which the rules allow.
- A Placeholder that isn't confirmed shows to members: on purpose (`BaseEvent.follow_kind`, an event LNL isn't doing shows to whoever its kind says). The event page's contact card shows to whoever can see the event, as on production.

## Fifth pass, 2026-12-19: review of the calendar feed, every kind of meeting and WPI IDs

A read of 32a922c9 (the one `feed.ics`), d93c1fb6 (*Every kind of meeting*) and 1619e641 with 08463b3d (WPI IDs from Entra's `employeeId`), with the SAML library's `acs`, `get_or_create_user` and `run_hook` read where the login hook runs. Report only: nothing is fixed. `accounts`, `meetings`, `events.tests.test_calendar` and `events.tests.test_visibility` pass (215 tests). F1 was proved by a throwaway test, since deleted. Three security findings are in the private file (S8 to S10; S10 is a note for the feed review `deploy.md` already lists).

| # | Commit | Where | What goes wrong, and when | How sure | Suggested fix |
|---|---|---|---|---|---|
| F1 | 1619e641 | `accounts/graph.py:138` `fill_wpi_id` | "Never stops the login" isn't so for a database error. The SAML answer is a POST, so `RevisionMiddleware` runs the whole login in one transaction. If saving the ID fails (an ID too big for the column under MariaDB's strict mode, a lock timeout), `Model.save` marks that transaction for rollback before the hook's `except` swallows the error, and the library's next queries (`session.flush`, `login`) raise `TransactionManagementError`: the person gets an error page instead of signing in, at every login until it is fixed | Confirmed (throwaway test: after the hook caught a `DataError` inside `atomic`, the next query raised) | Put the hook's work in its own `transaction.atomic()` (a savepoint) inside the `try` |
| F2 | 1619e641 | `accounts/graph.py:101` `wpi_id` | `str.isdigit` takes more than 0 to 9: a superscript digit passes and `int()` then raises `ValueError`, which the people picker (`search_or_create_users`) and `import_wpi_ids` don't catch (an error page, or the import stops). Other scripts' digits are stored as numbers. There is no upper bound either: a value over the column's limit fails on MariaDB, which breaks the picker, rolls back the whole import, and at login leads to F1 | Plausible (Entra's values are normally 9 plain digits) | Accept only `value.isascii() and value.isdecimal()` and at most 9 digits |
| F3 | 1619e641 | `accounts/graph.py:123` `employee_id`, `acquire_graph_access_token` | Everyone with no ID asks the directory at every login, and clients and guests never get one, so they always do. The Graph call waits up to 5 seconds, and getting a token has no time limit at all (msal's default), all inside the login's open transaction. A slow Microsoft sign-in service makes those logins hang | Plausible | Give `ConfidentialClientApplication` a `timeout`; consider a shorter one for the login hook |
| F4 | 1619e641 | `accounts/graph.py:142` | The hook looks the account up with `username=` the lowercased SAML username, while the library found it with `username__iexact`. An account whose stored username has capitals (a picker keeps `mailNickname` as the directory writes it) is never filled. MariaDB's case-blind collation hides this on production; SQLite shows it | Confirmed by reading | `username__iexact`, as the library does |
| F5 | 1619e641 | `accounts/management/commands/import_wpi_ids.py:54` | `by_email` keeps the last account for an email two accounts share (an old hand-made account and the one WPI login made). An ID matched by email can go to the old one; then the live account's login fill is refused as taken, and a swipe finds the old account | Plausible | Build `by_email` only from emails one account holds, and report the rest as needing an officer |
| F6 | d93c1fb6 | `accounts/forms.py:268`, `site_tmpl/preferences.html:108` | When the page comes back with an error (report reminders with neither email nor Slack) while *Every kind of meeting* is ticked, every kind is drawn unticked: the locked boxes weren't sent, and the page draws what was sent. The script then remembers no kinds, so unticking *Every kind* and saving clears the kinds the person had saved | Confirmed by reading | When the form is bound with every kind ticked, draw the saved kinds as ticked (put them in the bound data in `__init__`) |
| F7 | 1619e641 | `docs/reference/accounts.rst:76` | "None of these change an ID a person already has" contradicts `--replace` two lines up, and "that is logged" is only true at login and in the picker; the import prints it | Confirmed | Say "none but the import with `--replace`", and "logged, or printed by the import" |

Looked at and fine:

- **The feed leaves out what it should.** `entries.for_feed` keeps `LISTED` visibility and drops undecided, canceled, declined, billed-canceled (`costs_billed`) and test-kind events (every event has a kind). Occurrences are fetched only for the events kept (`with_occurrences`), so an excluded event's setups stay off too, and only those shown on calendars go. No office hours, terms or notes.
- **Nothing still uses the removed names.** `for_everyone`, `my_calls` in `entries`, `PersonalFeed`, `FullEventFeed`, `LightEventFeed`, `feed-personal`, `feed-full`, `feed-light`, `PUBLIC_BACK` and `_calendar_subscribe` appear only in old plans; the `calendar_key` left in templates and `cal.py` is the color key, a different thing. `/list/feed_full.ics` and `/list/feed_light.ics` give "not found", with a test. Only the Calendar page has `#calInfoModal`, so only it shows *Subscribe*.
- **The feed's cache** (15 minutes) can show a canceled or hidden event for up to 15 minutes. As on production.
- **Invites with *Every kind*.** `send_invite` builds the same list for new meetings, updates and cancellations, and an archived type still reaches both those who ticked it and those with *Every kind*. The form keeps saved kinds, archived ones included, while *Every kind* is ticked (it copies them from the account, not the form's choices), and they come back when it is unticked. Whoever has *Every kind* ticked but no email is skipped, as before.
- **The SAML hook** gets the library's cleaned identity, runs after the account is found or made and before the inactive check, and `run_hook` turns anything it raises into a login error, which `fill_wpi_id`'s `except Exception` prevents for everything but F1. The OData filter doubles single quotes, as OData escapes them, and `requests` encodes the rest. Logs name the username, never the ID; the import prints usernames and counts only.
- **Leading zeros:** a swipe's text and a stored ID both become the same number, so `012345678` matches `12345678`.
- **Two logins or picks at once** could only give one ID to two accounts if the directory gave the same ID to two usernames. Left alone.
- **Migrations 0025 and 0026** were not run here; the plan records 0025 checked both ways on SQLite, a copy and MariaDB. 0026 adds one boolean with a default.

**Decided and done 2026-12-20, with the maintainer:**

- The WPI ID lookup runs only when a WPI login makes a new account (`TRIGGER.CREATE_USER`), not at every login, so F3 is gone. It has its own transaction (F1, with a test that fails without it) and finds the account ignoring case (F4).
- Entra's single sign-on app gives the login's username from `onPremisesSamAccountName` and the email from `mail`, not `mailNickname`. The lookup and the people pickers use `onPremisesSamAccountName` now, with no fallback, and a picker finds an existing account ignoring case, so a first login finds the account a picker made instead of making a second.
- `import_wpi_ids` reads the whole directory through Graph on the server, not a CSV, and saves only plain matches: the rules are in `docs/reference/accounts.rst`, "WPI IDs". That covers F5 and S8 (private file). `graph.wpi_id` takes only the digits 0 to 9, nine at most (F2).
- A picker gives an ID only to an account it just made (S9, private file).
- F6: Preferences drawn again after an error with *Every kind* ticked shows the saved kinds, with a test that fails without it.
- F7: the accounts reference rewritten.
- S10 stays with the feed review on `deploy.md`'s list.

## Left alone

All low.

| Finding | Why |
|---|---|
| WeasyPrint 52.5 has known advisories; nothing else in either requirements file does | Held by production's RHEL 8, and `deploy.md` already puts a newer WeasyPrint after the deploy. Details in the private file |
| On a database that ran the early access migrations, the Officer group still holds permissions for card readers and keys, which were removed (`add_key`, `change_reader` and five more on the local copy) | They open nothing, and `access.md` says so. A cleanup needs a migration; the collapse before the deploy can drop them |
| No help page for Home's role sections, and the access help page says nothing about withdrawing a request, asking for someone else, a ring's *Missing* mark, or Temp ID settings in the admin | New pages to write, not corrections. Temp IDs, temp cards, keys and the bulk request are each a section of `docs/help/access/card-access.rst` |
| Names in tests and docs that are real but not private: role addresses such as `lnl-td@wpi.edu` in new tests, `lnlnews@wpi.edu` in `docs/reference/meetings.rst` (the wrong address `deploy.md` says to delete), and a real film company's name as a test distributor | The role addresses are already public in the help pages. No real person, WPI ID, card number, phone or amount was found in the tests or docs added since 2dc01242 |
| `finance/tests/books/v1/README.txt` has British spellings | A kept books file, which is never edited |
| The spelling test skips a British word beside a quote, hyphen or dot, a one-word string, and anything in backticks | A scan without those skips found only what is listed here, so they hide nothing today |

Read and not a fault (not run): withdrawing, approving or putting in a temp ID twice at once (the status is checked, the second does nothing or tells twice); a hand-off or check-in by someone other than the holder (the plan allows it, and the log names who); someone removed from a level not being offered it on *Add access* (the plan says a removed row is given back in the admin for now).
