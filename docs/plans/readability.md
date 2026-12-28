# Readability review

Status: **done 2026-12-28.** Phases 1 to 3 and every answer of the maintainer's are built; only watson waits, for after the deploy. Asked for by the maintainer: review the code so it is readable by a person, since much of it was written by agents. Events and finance go first, as the biggest and most read.

## What is looked for

1. **Patterns agents leave:** wrappers that only pass a call on, checks for what can't happen, comments that repeat the code or tell its history, near-copies of a helper that exists already, docstrings that restate the signature.
2. **Code that is hard to follow:** a function doing several jobs, dense one-liners, deep nesting, names that say nothing, numbers with no name.
3. **Dead code:** names nothing uses, checked against the whole repository, migrations, templates, scripts and docs included.
4. **Tests too:** names that don't say what is checked, copied setup, duplicate tests.

## Decisions

- **R1. The three largest files are split first,** each into a package by subject, with every name still importable from where it was (the maintainer, 2026-12-28). `finance/models.py`, `finance/forms.py`, `events/models.py` and `events/forms.py` are packages now.
- **R2. A fix changes no behavior.** The same output, queries, messages and permissions. Anything that might change behavior, needs a migration or touches a rule is a finding for the maintainer instead.
- **R3. Fixes stay small:** no new abstractions, no moving code between files, no renaming a name used outside the file, no style churn on lines not otherwise fixed.
- **R4. Eight reviewers, one per part,** each on a worktree of its own, then merged together and the whole suite run on the result.

## Phases

1. **Events and finance, code and tests.** Built.
2. **The bigger fixes** below. Built.
3. **The other apps**, the same way: accounts, analytics, meetings, access, data, emails, projection, the rest; then `static/js/` and `tools/`. Built.

## Phase 1: what was fixed

About 330 fixes in 131 files: 711 lines added, 1,440 taken out. The whole suite passes (5,824 tests: 10 fewer, as 10 tests were exact copies of others).

- **Finance's code** (about 80): one-line helpers inlined, a `try` around a required import, `getattr` on real fields, `OSError` beside the `FileNotFoundError` it already includes, two near-copies merged (`_clear_staged`, `_record_workday`'s two branches), about 20 imports moved to the top of the file, `reserved` renamed `encumbered` in local names, section banners written with ` -- `, `LineRemoval.from_encumbrances` and an unused `Writer` argument removed. `BillingUpdate` and `BillingDelete` lost a `get_object` that refused a closed event: `EventBillMixin.dispatch` refuses it first, and the bill is always found through that same event, so it never ran.
- **Events' code** (about 30): `Extra.formfield`, `Organization.eventcount`, `Call.key`, `copying.YEAR`, `surveys.NOT_APPLICABLE` and the unused `approval` column removed; the 2012 event's price properties written as one line each (the same sums); a variable named `foo`; a survey form that built its rows with a trick; a permission check copied in `post_chief`.
- **Finance's tests** (about 260): 197 imports inside tests moved to the top, about 35 docstrings that told history, review numbers that pointed at a list no longer in the repository, 10 duplicate tests.
- **Events' tests** (about 190): about 40 test and class names that said nothing, 52 permission lookups put in a variable used once, a test whose name said the opposite of what it checks, a hard-coded event id, a lowercase `setup()` called by hand.

## Open: needs the maintainer

Each would change behavior, needs a migration, or touches a rule.

1. ~~**Word lists written in code,** against "no hardcoded vocabularies": `finance/suggestions.py` (`FR_LINE_STOPWORDS`, `EVENT_NAME_STOPWORDS`, `WPI_TERM_MONTHS`) and `finance/purchase_orders.py` (`COMMON_WORDS`, mostly the first again). An admin list, or at least one shared list?~~ Answered 2026-12-28: they stay in code, since they tune matching and nobody would edit them. The words all three share are one list, `suggestions.FILLER_WORDS`, that the others start from; each list holds the same words as before.
2. ~~**Chart colors written in code:** `finance/calculators.py` (`SERIES_COLORS`, `FALLBACK_COLOR`, `EVENT_BILLING_COLOR`), when spend categories and services take theirs from the admin.~~ Answered 2026-12-28: they stay in code, as the charts' design; a comment in `finance/calculators.py` says why.
3. ~~**`--take-billing` in the books move** (`finance/books/load.py`, about 200 lines, and `finance_books`): the move was decided without it (2026-12-17). Delete it and its tests?~~ Answered 2026-12-28: deleted, with its 11 tests.
4. ~~**2012 events in the projection clean-up list:** `events/management/commands/projection_cleanup.py`, `services_of`, tells the two event models apart by `serviceinstance_set`, which both have, so a 2012 event's services column is empty. Fix: `isinstance(event, Event2019)`.~~ Answered 2026-12-28: fixed, with a test.
5. ~~**Unused fields and permissions** that need a migration to go: `Service.addtl_cost`, `Event.ccs_needed`, `finance.ServiceColor` (and its admin), and the permissions `events.event_images` and `events.create_org_event`, which are granted but never checked.~~ Answered 2026-12-28: all removed (events 0127 and 0128, finance 0033 and 0034). The books file no longer has `service_colours.csv`; an older file that has it still loads, and the sheet is passed over.
6. ~~**`UserLimitedOrgLookup`** (`events/lookups.py`): no form uses it, but it is registered in settings and tested. Delete it?~~ Answered 2026-12-28: deleted, with its settings line and its tests.
7. ~~**The watson search registrations** (`events/apps.py`) run on every save and nothing reads them. `dead-code-cleanup.md` has them for a later phase.~~ Answered 2026-12-28: they go after the deploy, as decided on 2026-12-16: production drops watson's tables (`migrate watson zero`) before the package is uninstalled (`dead-code-cleanup.md`, Phase 4).
8. ~~**`events/signals.py`'s `__all__`** names only `tell_position`, so the docs leave out four documented functions. Delete it?~~ Answered 2026-12-28: deleted, so the docs list all five.
9. ~~**`AssocUsersCustomPermissionLogic.has_perm`** (`events/perms.py`) answers `None` rather than `False` when nothing matches (the same to every caller), and its debug logging fills the test log.~~ Answered 2026-12-28: it answers `False`, no longer changes `field_name` on the class while answering, and writes no debug lines.
10. ~~**An unknown status in a step's address** answers 403, not 404 (`events/views/steps.py`).~~ Answered 2026-12-28: it answers 404 now, with a test.
11. ~~**The onboarding redirect** works by setting `last_login` back a minute (`events/views/indices.py`). A session flag would be plainer.~~ Answered 2026-12-28: the session remembers which login the welcome was shown on, and `last_login` is left as it was, with a test.
12. ~~**The `reserved` key** in three finance report columns (`finance/reports.py`): kept reports may have stored it, so renaming it could break them.~~ Answered 2026-12-28: left as it is: a key nobody sees, and the page says encumbered.
13. ~~**`suggestions_json`** (`finance/views/ingest.py`) is only for debugging suggestions. Keep it?~~ Answered 2026-12-28: kept, as the quickest way to see what the suggesters make of a line.
14. ~~**`logging.disable(logging.WARNING)` at import** in three events test files turns warnings off for the whole worker, so a later `assertLogs` passes or fails by test order.~~ Answered 2026-12-28: it was in 13 test files, not three, so removing three changed nothing. Warnings are switched off once, in the settings when testing, and every copy is gone; a test that checks a warning turns them on for itself.

## Open: safe, but bigger than phase 1 allowed

These are readability only, but move code between files or add a small helper.

- ~~**Files that still do several jobs:** `finance/suggestions.py` (about 2,700 lines), `finance/purchase_orders.py` (about 2,000), and `events/views/flow.py` (880, six jobs: the event page and its tabs could go to a module of their own).~~ Built 2026-12-28.
- ~~**Near-copies to share:** the "hold an upload until it is confirmed" code in `finance/importers.py` and `finance/books/load.py` (they wait 6 and 24 hours); the 0 to 100 clamp three times in finance; about ten finance properties that repeat "use the annotation, else ask"; `_style_for_dark_bar` and `_style_widgets`; `survey` and `group_survey` in `events/views/my.py`; `join` and `share_payment` in `events/groups.py`; one message written twice in `finance/suggestions.py`.~~ Built 2026-12-28.
- ~~**Hand-written forms of helpers that exist:** `date_format(x, 'M j, Y')` across finance's views (`finance.reports.date_words`), about 20 plurals built by hand (`counted`).~~ Built 2026-12-28.
- ~~**Private names imported across modules:** `events/views/interest.py` and `list.py` (`_remember_projection`, `_remembered_projection`, `data.navigation._allowed`).~~ Built 2026-12-28.
- ~~**Imports inside functions** in `finance/activity.py` and `finance/suggestions.py` that may not need to be there.~~ Built 2026-12-28.
- ~~**Tests:** shared builders that live in other test modules (`FinanceViewTestCase`, `CacheResetMixin`, the billing page's `bill` and `show`) belong in `finance/tests/util.py`; test modules named after a review sweep (`test_s6_*`, `test_structure`, `test_rules_structure`, `test_pages_pinned`) belong under their subjects; helpers redefined in each module (`bank()` six times, `_post` nine); about six pairs of duplicate tests that each keep one assertion of their own; `EventBasicViewTest.setup()` called by hand in 25 tests.~~ Built 2026-12-28.
- ~~**Docstrings that argue rather than say the rule:** several in `finance/suggestions.py`, `finance/encumbrances.py` and finance's forms, and the module docstrings of `finance/views/ingest.py` and `dashboard.py`.~~ Built 2026-12-28.

## Phase 2: what was built

- `finance/suggestions/` (11 modules) and `finance/purchase_orders/` (6), split by subject; every name, private ones too, still imports from the package.
- The event page and its tabs moved to `events/views/event_page.py`; `flow.py` keeps hours, files, charges and the Workday form.
- One `importers.Staging` for both held uploads, each keeping its wait and name check. One change: the books upload now reads its age from the file store first, as the Workday one always did; the time in the name is the same second for every file the site writes.
- `clamped_percent`, `annotated_or`, `date_words` in `finance/models/basics.py`; `style_widgets` in `finance/forms/fields.py`; 15 plurals through `counted` where the words came out the same.
- `finance/activity.py` and `calculators.py` import each other as modules at the top, so tests that patch `finance.activity` still work.
- events: the two survey views share their checks; `join` calls `share_payment`; the projection cookie check is one helper, and its two names lost their underscore; `ratings` and `_results` share `_old_scores`; the group page builds its tabs in small helpers; three checks made twice in a row are made once.

## Phase 3: what was fixed

About 200 small fixes, the same kinds as phase 1, and about 80 tests renamed to say what they check. No dead code was found in accounts, analytics, meetings, access, data, lnldb, helpers or our JavaScript; the dead bits found were in emails (`build_html`), the API (`lookup_field`) and `data/search.py` (`url()`'s `**params`). One change was taken back: `Meeting.name` kept `astimezone`, since `localtime` refuses a time with no zone.

## Phase 3's findings: what the maintainer decided (2026-12-28)

- **Built:** an edited-event Slack message leaves out the Client line when there is none; `slack_post` lost `thread`, `username` and `icon_url`; the analytics loader finds older files' charge kinds by purpose; the PDF `sub` filter gives "" for values that aren't numbers; the old path in `lnldb/wsgi.py` is gone; the queue says "Couldn't save; try again" when nothing is highlighted.
- **Built, shared:** the JavaScript money, cents, clock time, CSRF and shift-click helpers live once in `lnl.js` (`lnlMoney`, `lnlCents`, `lnlClockTime`, `lnlCsrf`, `lnlShiftRange`); meetings' three attachment views share `_attachment_for`; `Trainee.reads_every_why`; the pickers' `ShownByName`; analytics' `building_of`, `RENTAL_FEE`, `OTHER_TYPES` and `crew.whole_hours`. One change: someone without `edit_mtg` who opens the edit address of a file that doesn't exist gets 403, not 404, as the other two views already did.
- **Renamed:** meetings' views (`meeting_detail`, `meeting_edit`, `meeting_new`, `meeting_list`) and projection's `WeekForm`. Addresses and URL names are the same.
- **New code is modern JavaScript** (`const`, `let`, arrow functions), written in `docs/develop/front-end.rst`; old scripts change only when worked on. `lnl.js` stays one file, for one request per page.
- **Tests:** finance's and events' shared builders moved to `finance/tests/util.py` and `events/tests/util.py`; the modules named after a review sweep are renamed or folded into their subjects; `grant(user, *codenames)` in `data/tests/util.py`; setup called by hand is a real `setUp` in events and accounts; long tests in projection and members split, one per thing; misplaced tests moved; 12 true duplicates deleted. 5,830 tests.
- **Kept, with the reason written:** `FieldAccessForm._clean_fields`. Django's own handling of a locked field crashed Add Event and Add Client and refused the client picker, so the copy stays, with a comment and a test that a forged value is ignored. `MeetingNoticeMail` stays as old records. Chart colors stay in code.

## Still open

- **After the deploy:** watson in meetings and in `tools/` goes with the rest (`dead-code-cleanup.md`, Phase 4).

The last small items were built 2026-12-28: every test grants permissions through `grant` (named in `data/CLAUDE.md`), `assertOk` lost `binary`, projection's PIT approval email is built only when it is sent, `settle_number` reads as "stop if a night has #1, else rename the first that can take it", and finance's importers, admin, models and commands say their rules plainly.

## Progress

- 2026-12-28: `finance/models.py` split (8a649e78), `finance/forms.py` (4e71db05), `events/models.py` and `events/forms.py` (76a0ba04).
- 2026-12-28: phase 1 built by eight reviewers and merged in one uncommitted diff. Two of their claims checked by hand: the bill pages' removed checks never ran, and the 2012 price properties give the same sums. A quantity of 0 on a multi-bill charge, thought to get through, is refused by `clean()`; the line that tried to set the minimum does nothing and stays for now.
- 2026-12-28: open items 3, 4 and 5 answered and built. Each migration checked forward and back on SQLite, a copy of real rows and MariaDB; the rows go in migrations of their own, before the tables.
- 2026-12-28: open items 6, 8, 10, 11, 13 and 14 answered and built.
- 2026-12-28: the rest of the open items answered: 2, 7, 9 and 12. Nothing in "Open: needs the maintainer" is left.
- 2026-12-28: phase 2 built, but the tests; phase 3 built across every other app, `static/js/` and `tools/`. 5,805 tests pass.
- 2026-12-28: the maintainer's answers on phase 3's findings built, with finance's and events' tests and finance's docstrings. 5,830 tests pass.
- 2026-12-28: the last small items and finance's remaining docstrings built. Plan done. 5,830 tests pass.
- 2026-12-28: checked afterwards by three reviewers (finance, events, the rest) and a mechanical sweep (every module imported, every URL name, template, tag, settings path and `mock.patch` target resolved, the docs built, 846 pages opened on a copy). No behavior change beyond the agreed ones; seven stale references in `docs/reference/finance.rst` fixed.
