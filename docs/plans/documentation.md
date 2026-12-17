# Documentation

Status: **done**, reviewed by the maintainer 2026-12-16. All five phases built 2026-12-10 on `claudes-plan` and committed as 5b7f9c9. The bugs found on the way were fixed the same day, in their own change.

## What was asked

1. Document the code in depth.
2. Say what documentation is missing and what is confusing.
3. Add more documentation and context for AI agents.
4. Rewrite every comment in the repository in the maintainer's writing style (the `my-writing-style` skill).

## Audit (2026-12-09)

### What is missing

- **Docstrings outside finance.** Finance documents nearly everything; the other apps mostly don't. Counted with `ast` (tests and migrations left out):

  | App | Modules without one | Classes without one | Functions without one |
  |---|---|---|---|
  | events | 27 of 29 | 95 of 140 | 203 of 332 |
  | data | 17 of 19 | 21 of 38 | 101 of 149 |
  | accounts | 13 of 13 | 18 of 39 | 61 of 85 |
  | meetings, projection, members, pages, api, helpers, pdfs, emails, slack, devices, inventory, lnldb | all but one | 65 of 104 | 92 of 196 |
  | finance | 0 of 38 | 13 of 175 | 154 of 1183 |

  The reference pages are built from these docstrings with `automodule`, so a missing docstring is a blank entry in the docs.
- **The events reference page** is 48 lines for 12,300 lines of Python, and is all `automodule`. It does not say how an event moves from request to billing, what `Event2019` and `BaseEvent` are, how services, crew chiefs, hours, attachments, reports and the workorder fit together, or who can do what. Finance's reference page is 3,760 lines; events is the app most of the site depends on.
- **Thin reference pages:** `pdfs` (10 lines), `inventory` (12), `devices` (18), `slack` (20), `projection` (26), `pages` (28) and `emails` (35) say what the app is for and nothing about how it works.
- **No page explains the whole system.** A new developer has `contribute.rst` (setup and rules) and `front-end.rst` (look), but nothing on how a request reaches a page: the URL layout (`/db/...`, `/my/...`, `/api/...`), the permission model (Django permissions plus django-permission's object rules in `*/perms.py`), the shared layout and navigation, reversion, and how events, finance and meetings depend on each other.
- **Agent context exists only for finance.** `finance/CLAUDE.md` holds the rules that are easy to break there. Events, accounts, members, meetings and data have rules just as easy to break (polymorphic events, the `Event2019` name, object permissions, home sections, the always-sent event fields) and nothing for an agent to read first.

### What is confusing

- **Stale statements:**
  - `PRODUCT.md` says the Bootstrap 5 port is "under way on the `bootstrap-update` branch"; it is done and merged.
  - `docs/api/overview.rst` tells readers to "register your application with the API"; registered applications were removed with the token flow.
  - `docs/develop/index.rst` says the API reference needs a login, while `docs/api/overview.rst` says no authentication is needed.
- **Names that don't say what they are:** `Event2019` is the current event model (the 2019 rewrite), and `Event` is the old one kept for old records; `mkedrm.py` is "make, edit, remove"; `flow.py` holds the approval steps, crew, hours, reports and check-in; `uglydetail.html` is the printable event page; `indices.py` holds Home and the public pages. None of this is written down.
- **Two kinds of permission check** sit side by side (`user.has_perm('events.x')` and `user.has_perm('events.x', event)`), and which one applies is decided in `events/perms.py` and `accounts/perms.py`. Nothing explains the difference.
- **Dashes in comments.** About 920 dashes join clauses in comments and docs (78 em dashes and about 840 ` -- ` stand-ins), mostly in finance. They make long comments harder to read and go against the maintainer's style.
- **Bugs and oddities found while documenting** (documented in this pass, then fixed on 2026-12-10 with tests, except where noted):
  - `events.views.orgs.org_mkxfer` raises `NameError` when `SEND_EMAIL_ORG_TRANSFER` is off (`email` is never set). Fixed, along with the form disappearing from the page after a refused submit.
  - `pdfs.views.generate_event_bill_pdf_multi` raises `NameError` for IDs that match no event (`Http404` isn't imported), and `generate_event_pdf_multi` has no `@login_required` and checks `events.view_event` rather than `events.view_events`. Fixed: both now ask for each event what its own PDF asks.
  - `@123` event links (`events/templatetags/at_event_linking.py`) and the "events starting or ending now" email (`emails.generators.generate_event_start_end_emails`) read the 2012 `Event` model, so they never find a current event. Fixed; the email now also obeys `SEND_START_END_EMAILS`, which is off. The approval page's unpaid-bills warning (`events/views/flow.py`) had the same bug and the same fix.
  - `InternalEventForm2019.cancelled_reason` ended with a stray comma, so it was a tuple and the model's field was used instead. Fixed by the review-fixes branch.
  - An SGA-funded event on the old discount system comes to its one-offs less the rental fee (`Event2019.cost_total`), because rentals were never in that total. Fixed in the model and in finance's copy of the rules (`finance/activity.py`).
  - Bulk projection writes its place (Perreault Hall Upper) and service (Digital Projection, $50) into code (`projection/forms.py`), against the no-hardcoded-vocabularies rule. Fixed: both are picked on the form. `inventory/api.py` writes the rental group's Snipe-IT ID (3); left, because nothing calls it until checkout is rebuilt.
  - The CPD authorization page has no permission check, so anyone logged in can open it. Deliberate (Campus Police and campus administrators sign in with plain WPI accounts); recorded by the review-fixes branch in `members.views.authorization`, `members/CLAUDE.md` and `docs/reference/members.rst`.
  - `docs/help/clients/workorder-wizard.rst` describes the workorder wizard, whose back end was removed. Left: `docs/plans/dead-code-cleanup.md` keeps the page until the rebuild replaces it.
  - Committed code named a real member and their nickname (the attendance picker's docstring, from #1007); rewritten without the names.

### How to give agents more context

- A `CLAUDE.md` in each area with rules that are easy to break (events, accounts and members, data, meetings), in the same shape as `finance/CLAUDE.md`: where the code is, product rules, decided-against, words.
- The root `CLAUDE.md` points to them and to a new architecture page.
- Module docstrings at the top of every file, saying what the file holds and where its neighbours are. Agents (and people) read the top of a file first.
- Keep plans current; this file is one.

## Decisions

- **Every comment in the repository is in scope**, including ones written before this branch. (Maintainer's choice.)
- **Committed migrations are left alone,** comments included, because the root rule forbids editing them.
- **Third-party files** (`static/vendor/`, minified files) are left alone.
- **Register:** comments and docs are technical writing in the maintainer's voice: lead with what the code does or why, plain words, present tense, no em dashes or ` -- ` joins, none of the stock AI words.
- **Text shown on pages is not a comment.** The grey dash that means "does not apply" and other on-page dashes stay; only comments, docstrings and docs prose change.
- **Docstrings say what a thing is for and any rule it keeps,** not a restatement of its name. Obvious one-liners (a `__str__`, a URL list) get none.
- **All phases in one session, without stopping.** (Maintainer's choice.)
- **Commented-out code is code, not prose,** and mostly stays. A few lines were removed where they sat inside a comment being rewritten (old `print` calls, a removed `Reset` button, the CAS-era URL stubs).
- **Public API docstrings stay as they are.** Viewset and serializer docstrings in `api/` are the public Swagger reference, so only module docstrings were added there.
- **Unused code is marked unused,** not described as live, and not removed: removal is a code change for its own plan.

## Phases

1. **Audit and plan.** This file.
2. **Agent context and stale docs.** Area `CLAUDE.md` files, root `CLAUDE.md` pointers, an architecture page in `docs/develop/`, and the stale statements above fixed.
3. **Events in depth.** Module, class and function docstrings across `events`, and a rewritten `docs/reference/events.rst`.
4. **Every other app.** Docstrings in data, accounts, members, meetings, projection, pages, api, helpers, pdfs, emails, slack, devices, inventory and lnldb, and the thin reference pages filled in.
5. **Comment style pass.** Every comment, docstring and docs page outside migrations and vendor files: dashes replaced, stock words and filler removed, old jokes and unclear notes rewritten.

## Progress

- 2026-12-09: audit done, plan written.
- 2026-12-10: Phase 3 built. Every `events` module has a docstring (29 of 29), with the models, views, forms, permissions, calendars and helpers documented and their comments rewritten; `docs/reference/events.rst` rewritten (words, two models, an event's life, price, permissions table, pages, calendars, old code, oddities).
- 2026-12-10: Phase 4 built. Module docstrings in every other app (`data`, `accounts`, `meetings`, `members`, `projection`, `pages`, `api`, `helpers`, `pdfs`, `emails`, `slack`, `devices`, `inventory`, `spotify`, `lnldb`, the root scripts), class and function docstrings where they say something, comments rewritten (jokes, "Create your views here", CAS-era notes, settings boilerplate). The thin reference pages (pdfs, projection, pages, emails) gained a "How it works" section. What is left undocumented is mostly standard Django hooks (`get_success_url`, `form_valid`) and finance's own small helpers.
- 2026-12-10: Phase 2 built. `docs/develop/architecture.rst` (apps, URL layout, the two permission layers and the shim backend, accounts, history, dependencies, old code), linked from the docs index and the developer start page; `CLAUDE.md` for `events`, `accounts`, `members`, `meetings` and `data`; root `CLAUDE.md` points to them and states the comment style. Stale statements fixed in `PRODUCT.md`, `docs/api/overview.rst` and `docs/develop/index.rst`.
- 2026-12-10: Phase 5 built. 1,079 joining dashes in comments, docstrings and docs (outside migrations and vendor files) replaced by a script (two in a sentence become parentheses, one becomes a colon, or a comma before *and*, *but*, *which* and the like), then about 20 by hand; every changed line was reviewed. Em dashes that show UI output (`└ Fixtures — $340.00 left`, table cells, quoted labels) stay. Stock words in the help pages ("navigate to", "In order to", "easily") rewritten. The docs build with no errors.
- Checks: the full suite ran (2,583 tests); the only failures are the 7 Windows ones in `slack`, `pdfs` and `accounts`, which fail the same way on a clean checkout of HEAD. `data` and `events` re-run after the last edits: 230 tests, OK.
