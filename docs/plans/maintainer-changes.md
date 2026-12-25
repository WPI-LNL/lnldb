# Building the maintainer's answers

Asked 2026-12-25. Status: **built** on `agent-docs` (off `claudes-plan`), to be merged once the review there ends. What was decided and why is in [maintainer-answers.md](maintainer-answers.md); this file says how it is built and how far it is. Answers about security are built from a private file and not listed here.

## How it is built

- One branch per area, each in a worktree of its own, merged into `agent-docs`: events, finance, people (accounts, members, meetings, access, devices, projection) and pages (what every page shares).
- **A review of the whole site runs on `claudes-plan` at the same time** (`deep-review-2026-12-24-2.md`). Its commits are merged into `agent-docs` as they land, never the other way round while it runs. Where the two disagree, the maintainer's answer wins.
- Each change has a test, and updates its reference and help page. A change to a rule in an agent file drops "decided, not built" from it.

## Phase 1: events

- An event is paid by its latest bill (`BaseEvent.paid`, `unpaid`), read without a query per row.
- Repricing takes the site-wide `edit_event_fund`.
- A crew chief who isn't Active, Alumni or Officer is saved past a warning.
- Typed hours and crew chief reports are in the event's history.
- Clients can't cancel an event.
- The VP's list: big changes at once, the rest in a daily summary; nobody about their own edit.
- *Workorder PDF* off My workorders. *Canceled* on the calendar's box. The warning on Close says what is still allowed.
- Pager on My workorders. The calendar opens as the list on a phone.
- The admin refuses to delete the last main location role or client-facing kind, and survey answers.
- Profile links that refuse the reader use `person_link`.

## Phase 2: finance

- An encumbrance stretches by up to 10%.
- Closing an event with money owed, from the Billing page, and skipping the worktag's confirmation are checks: *Save anyway* and a reason.
- Edit buttons soft blue; no purple in finance's own charts.
- Pagers on the Events tab and on Billing's *Paid* and *No bill needed*, with totals and counts from every row.
- One *Email client* on a multi-bill. `csv_response` out of a view. Invented figures and names in docs and comments.

## Phase 3: people, meetings, access and projection

- Membership numbers are settings in the admin.
- A typed WPI ID has nine digits. *WPI ID* in the admin, *WPI information* in the wizard.
- A session's training type changes in the admin and not on the site.
- Active members may see a laptop's administrator password.
- Pagers: All members, Unaffiliated, training sessions, a laptop's look-up log, each with its search on the server. The Secretary's lists by surname.
- A missing key ring is told to the President's list.
- The office hours reminder is tried again; changing a weekly meeting already made has its new end time; the meeting form lists its sections at the left.
- *(license expired)* off alumni on the projectionist PDF. The four projection pickers lose a malformed option. `User.owns`, `User.orgs` and typed addresses go.

## Phase 4: what every page shares

- One yellow, #FFF204, on the site and in emails.
- A tag's note opens on a tap. An icon for crew chief reports in search. *Files* everywhere.
- Fourteen page subtitles that say what a page is for.
- jQuery UI down to Autocomplete. The footer's Help goes to the user guides. No Google Analytics in the docs.

## Phase 5: docs, checks and merging

- `docs/develop/`: branches, CI, reversion and the redirect for `/crew`.
- The whole suite; every migration forward, back, on real rows and on MySQL; the changed pages in a browser, with the four Q77 names.

## Not built here

- **Group, service category and PIT level names read by code.** Making them settings touches nearly every app at once, and the category names decide prices. It wants a plan of its own, once the review has finished.
- Everything in the answers' *For the other developer*, and what is marked *By hand*.

## Progress

- 2026-12-25: agent files corrected, seven new ones, this plan written.
- 2026-12-25: phase 4 and the docs of phase 5, on `mc-pages`. The browser tab's icons and the PDF logo are pictures and keep the old yellow. The site itself still has its Google Analytics tag, for a server with `GA_ID` set.
- 2026-12-25: phase 2 built.
- 2026-12-25: phases 1 and 3 built, and all four merged. Three migrations: `accounts` 0035 and 0036 (membership settings, *Revoked*) and `devices` 0015 (Active members and the administrator password).
