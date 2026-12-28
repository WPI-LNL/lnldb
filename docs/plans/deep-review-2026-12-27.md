# Deep review, fifth pass (2026-12-27)

Status: **done**, waiting for the maintainer. Asked for by the maintainer: everything added since the fourth pass (`deep-review-2026-12-24-2.md`), which ended at 6c4f0dde. On `deep-review-2026-12-27`, off `claudes-plan` at 4560ef0b (the same as GitHub's when it began). Older code was read for context and fixed only where the new code broke it or shares its fault.

Security findings are in `deep-review-2026-12-27-private.md`, which git does not track. Read it first.

## Summary

- **Covered:** everything added since the fourth pass, in six sweeps: crew chief calls and slides, events, finance, analytics, people, meetings, projection, the admin and the shared pieces. `claudes-plan` and `ui-fixes` were merged in as they moved on, and the workorder PDFs were taken out afterwards, as asked.
- **Most serious, all fixed:** saves that overwrote what someone else had just saved, on a dozen forms; two people taking one crew spot at once; a moved meeting whose old invites nobody was told about; calls that asked the database some 200 to 470 times.
- **Tests:** 5,719 on SQLite, with only the three that always fail on Windows, against 5,660 at the start.
- **MariaDB 10.5:** the new migrations go forward, back and forward on an empty database and on a copy of production. The whole suite ran there in sweep 6, before `ui-fixes` and the workorder removal, and found no fault in the site.
- **Not checked:** an invoice drawn for real (WeasyPrint doesn't run here), a real email in Outlook, an iPhone, real slow wifi, and the packages against a list of known problems.

## Before merging

- **Migrations** to apply, up to access 0024, accounts 0042, analytics 0012, data 0042, emails 0012, events 0115, finance 0032, meetings 0014 and projection 0021. Nine change tables and rows in one file, so on MariaDB one that fails halfway needs a restore: access 0023, accounts 0039, data 0032, events 0105 (category purpose) and 0107, finance 0027, meetings 0012 and 0013, projection 0020. They passed on the copy. Rolling back leaves officers a few permissions.
- **No new package.** The server needs nothing new.
- **People will notice:**
  - Workorder PDFs are gone, and a client's *My workorders* is *My requests*.
  - Slides downloaded before this are marked as changed once.
  - A picture for an event, group or slide has to be a JPEG, PNG, WebP or GIF.
  - A group's card and slide leave out its events members can't see yet, and tell exec.
  - A CSV of one table has a *Section* column.
- **Help pictures to take again:** `meetings/email-list.png`, `meetings/email-form.png`, `bulk-films.png`, and any that show a blue main button.
- **CI** runs only for `master` and `dev`, so it hasn't seen this. Dependabot aims at `dev`, which is gone.

## Questions

Each says what it does until answered. All answered 2026-12-28.

1. ~~Officer's permissions differ between the fixture and the migrations.~~ **Answered 2026-12-28:** officers get `auth.change_group`, which lets them look at groups in the admin (only a superuser changes one), and not `accounts.delete_user`. Built, accounts 0042. The small differences of ATD, Away and Inactive went the way production has them, 2026-12-28: none of the three keeps its extra permission (accounts 0045).
2. ~~A projection license counts as expired on its last day.~~ **Answered 2026-12-28:** the last day counts. Built.
3. **May members tick a canceled event in a call?** *Recommended:* no. Now: they can, and the card says *Canceled*. **Answered 2026-12-28:** no. A card whose events were all called off takes no new ticks. Built.
4. **AVPs reach the answers of closed calls** through *All calls*. They could already read them, with no link. *Recommended:* keep. **Answered 2026-12-28:** keep.
5. **The next GBM is found by the meeting type's name, "General"** (`GENERAL_MEETING` in `events/decks.py`). Renaming the type breaks it. *Recommended:* a tick on the meeting type. **Answered 2026-12-28:** a box. *The GBM* on the meeting type (meetings 0015, ticked for General). Built.
6. **What AVPs may do with bills and closing isn't written down.** The database gives it, no document says so. *Recommended:* keep and write it down. **Answered 2026-12-28:** the AVP keeps what comes before billing and leaves the Treasurer's part (bills, bill emails, multi-bills, *Bill*, *Close*, clients' billing checks) to officers. events 0126, and `docs/reference/data.rst` says so. Built.
7. **Markdown pictures have no limit per person,** and Inactive and Away members may upload. *Recommended:* officers can take them down, so leave it. **Answered 2026-12-28:** leave it.
8. **Home's *To do after your events* has no oldest date.** *Recommended:* leave. **Answered 2026-12-28:** leave it.
9. **Taking a choice out of a question's list drops it from an answer when the member next edits it.** *Recommended:* leave. **Answered 2026-12-28:** leave it.
10. **"Crew chief N times before" counts events the reader can't see,** as a number only. *Recommended:* leave. **Answered 2026-12-28:** leave it.
11. **Two finance tests use names close to real ones** (*SocComm*, *Amazon Capital Services*). *Recommended:* invent others. **Answered 2026-12-28:** invented names, in every finance test that had them. Built.
12. **`analytics/CLAUDE.md` says two things that are no longer so:** when *Crew*, *Services* and *Money* read their events, and which price lists *Prices across lists* shows. *Recommended:* correct both. **Answered 2026-12-28:** both corrected. Built.

## How it is run

Six readers, one for each part of the code, in every sweep: crew chief calls, slides and pictures; events; finance; analytics, emails and PDFs; people, meetings and projection; and what every page shares, the Django admin included. Each reads all of its part's new code, proves what it finds and fixes it.

## Progress

- Baseline (d9434e8b): 5,660 tests, with only the three that always fail on Windows (two need WeasyPrint, one is about path separators). `flake8 --select F,E722` and `makemigrations --check` clean.
- Sweep 1, UI (2987973f): done. 5,669 tests, the same three failing. No migration.
- Sweep 2, speed (4f350aee): done. 5,679 tests, the same three failing. No migration. Measured on SQLite only.
- Sweep 3, structure (094849f0): done. 5,679 tests, the same three failing. No migration.
- Sweep 4, documentation (90230bac): done. 5,679 tests, the same three failing. The docs build with no warnings. No migration.
- `claudes-plan` merged in again after sweep 4: Phases 5 and 6 of crew chief calls. Six files conflicted; both sides are kept.
- Sweep 5, security and permissions (c3560051): done. 5,690 tests, the same three failing. No migration. Details are in the private file.
- `claudes-plan` merged in after sweep 5: physical temp IDs.
- Sweep 6, everything else (6ebb16fb): done. 5,721 tests on SQLite, the same three failing. On MariaDB 10.5 the new migrations go forward, back and forward on an empty database and on a copy of production, and the whole suite found no fault in the site: what fails there are tests that expect row number 1, SQLite's quotes or names longer than their column.
- `claudes-plan` and `ui-fixes` (gold main buttons) merged in, then the workorder PDFs removed (02799507) and four fresh readers over all of it: 5,719 tests, the same three failing.
- 2026-12-28: `claudes-plan` merged in once more (crew posting, group tabs, crew invites, notifications), 5,766 tests, the same three failing. That new work was merged and tested, not reviewed.

## Fixed

### Sweep 1: UI

**Crew chief calls and slides**

- *Rename* on a deck opened with the next GBM's title, or empty, so a save could rename it by accident.
- Slides drew a box for every accent and dash. They use the font already in `static/fonts`.
- Cards said *Not confirmed yet* of canceled, finished and reviewed events. They say *Canceled* or nothing.
- AVPs, who may read a call's answers, find closed calls in the list with a link to them.
- A draft or closed call seen as members see it says what state it is in, not that only active members can answer.
- Arrow keys, Space and Page Down turn full screen slides. Upload errors show under a Markdown box, not in the browser's popup.
- Lists stack on a phone, a call's picture no longer fills the card, and the add lists say when they stop.
- Slides write dates as the rest of the site does, so every slide downloaded before this is tagged as changed once.

**Events**

- A client's event list says *time TBD* for an unknown end, not 11:59 PM.
- A refused Confirm or Edit is headed by the event as saved, not by what was typed.
- A term import with a badly written year says how to write it, where it crashed.
- Empty choices say *No fund*, *Choose a day* and the like in place of dashes.

**Finance and analytics**

- The balance sheet's *What is left* has its column names, and a kept copy of an empty report is no longer a blank page.
- *Record ISD* fits its table on a 1280px window.
- Changing a chart's own category no longer leaves it empty, and a kept copy's label says what was asked of the report.
- A picture in an email fits its window. Outlook on Windows may still stretch it.

**People, meetings and the admin**

- Empty MDC and projectionist lists say so, and somebody whose repeater access was revoked is told, not offered *Add radio*.
- An admin add form starts in its first box, where the focus was on Save.

### Sweep 2: Speed

Every changed page was measured on a full-sized copy. Counts are database queries. Times are from one laptop with other work running, so trust the counts more.

| Page | Before | After |
|---|---|---|
| Crew chief call, exec | 213 queries | 19 |
| A call's answers | 471 | 31 |
| Answering a call | 216 | 24 |
| Slide deck, exec | 245 | 25 |
| Profit and loss, FY26 | 140, 795 ms | 68, 199 ms |
| Balance sheet, FY26 | 93, 391 ms | 57, 191 ms |
| Balances, FY25 | 61, 328 ms | 35, 96 ms |
| Admin's multi-bills | 380, 806 ms | 11, 116 ms |
| Admin form of an event with 54 rows of hours | 94 | 40 |
| Request file for 60 people's access | 318 | 140 |
| CSV of *Prices across lists* | 26, 166 ms | 9, 8 ms |

- An event's, group's or slide's picture is shrunk to WebP when uploaded, as posters are, so it has to be a JPEG, PNG, WebP or GIF.
- A slide on a page is a JPEG when it has a picture, kept for an hour under everything it says. Who may see it is checked first, every time. The download is still PNG.
- *Billed and not yet paid* loads each unpaid bill once, however many days a report asks about.
- Money and Services read events and charges only when a chart asks.

**Left alone:** the event page of a multi-bill prices its events three times (144 queries at most); the admin form with 54 rows of hours takes 1.5 s, since each row draws its own service menu; the Money tab takes about 0.4 s; the icon stylesheet names every icon, since a quick link may use any.

### Sweep 3: Structure

Nothing people see or do changed. The call and slide pages (161 addresses and people) and 36 finance pages were compared before and after.

- Crew chief calls and slides work out an event's dates, clients and status in one place (`calls.summary`, `item_of`, `events_in`, `span`), and their pages to add events share one form (`partials/_add_events.html`).
- What a refused form's red summary counts was written in six views and is `lnldb_tags.what_to_fix`.
- Which departments a fee or a discount covers is one function (`categories_covered`). Revoked repeater access is `radios.refused`.
- The event page shares one set of prices between its finance panels: 141 queries to 105 on a multi-bill.
- Unused and gone: `allservices` on both event models, and a tooltip on Billing that could never show.
- Long lines and badly wrapped docstrings and docs reflowed.

**Left alone:** `GENERAL_MEETING` in `events/decks.py` finds the next GBM by its meeting type's name (see Questions). The words of the partition switch are written in two places. `LooksLikeAnotherKind.WORDS` is a list in code. The two `Loaded` classes of analytics only look alike. `static/ccoffice.pdf` and `static/training_manual.pdf` are linked from nothing here, but something outside may use them.

### Sweep 4: Documentation

- **New:** a help page for exec on crew chief calls, slides and event pictures (`docs/help/events/crew-chief-calls.rst`), and a reference entry for importing terms.
- **Words on pages:** What if's percent doesn't move the rental fee; *Prices across lists* shows the six newest lists; the yearly workbook goes back 3, 5 or 10 years; a crew chief report is sent, not submitted.
- **Deploy plan:** a step to check what the migrations filled in by name (roles, membership settings, purposes, Home sections), the `slides` cache, five dead `.env` lines, two admin paths and the counts.
- **Reference and help:** who may change access levels and temp ID settings, where a lapsed license is marked, finance's migrations and reports, button names (*Add*, not *New*), and what the *More* menu holds.
- **Area files:** facts only, in `data/CLAUDE.md`, `events/CLAUDE.md` and `meetings/CLAUDE.md`.
- Examples in finance's comments, docs and tests use invented names and figures.

**Pictures to take again,** since buttons have new names: `meetings/email-list.png`, `meetings/email-form.png` and `bulk-films.png`.

### Sweep 5: Security and permissions

Every new or changed route was asked as each kind of person, from signed out to superuser and a deactivated account. Details are in the private file, which git ignores.

- **Calls and slides** follow the events each person can see, card by card, and tell exec when a group has events members can't see yet.
- **Finance and analytics** show a link only to someone who can open it.
- **Two answers at once,** on who gets a crew spot or on recording an accepted quote, no longer both go through.
- **Admin:** the clients list and access requests follow the pattern of the other lists.

### Sweep 6: Everything else

- **Lost edits:** letters, charges, programs, groups, calls, slides, film showings, meeting files, notices, projectionists and weekly meetings keep what someone else saved meanwhile, and stop only over a box both changed.
- **Emails:** a meeting retyped and moved with the box unticked now tells those who had its old invite. An unchanged PIT request emails nobody.
- **Calls:** a call takes over only the departments its card asks for, an answer sent after closing is shown back instead of lost, removing something with answers asks first, and deactivated people no longer count.
- **Money:** two invented fiscal years worked out by hand agree on every report compared, the dashboard and Billing. A one-table CSV keeps its table's name, counts have thousands separators, and the price breakdown of a gear rental with services SGA covers adds up.
- **Events:** someone who isn't a member and signs up for a public event lands on *My calls*, not on a page that refuses them.
- **PDFs and the workbook:** pictures are found wherever the site was started from, and a client's name with `~`, `*` or `?` finds its own type.
- **Page numbers under a list** are boxes of one height, on the site and in the admin.
- **Tests** that would have begun to fail during 2027 no longer depend on today's date.

### After the sweeps

- **Workorder PDFs removed** (02799507), on the maintainer's word: the buttons, *Get workorders*, the attachments on crew emails and report reminders, and the code, templates and tests only they used. The survey's old answers about the workorder form stay. *Select for PDF* on an event list makes only bills now, so only those who may see bills are offered it.
- **Four fresh readers** then went over the whole difference from 6c4f0dde, merges and removal included. What they found is fixed:
  - *Make crew chief* on a group left its wanted row open on every day. With two wanted rows in one department it could fill the wrong one.
  - *Tell them now* told nobody when the person was already on the crew, and said nothing about it.
  - A call's choice moved to another department kept the ticks for the old one. It asks first and drops them. A page that asks first also says that a picture has to be chosen again.
  - Analytics stopped counting a canceled event as canceled once its costs were billed.
  - A kept *Event activity* says whether it counts events or money.
  - A report stopped saving itself after a stopped *Send*. The event form drew the login page inside itself once someone was signed out. The search list reopened after it was closed. The calendar and the draft now give up after 20 seconds and say so.

## Left alone

- *Make crew chief* leaves a day's wanted row open when the person already has a row in that department on that day only.
- The client details, the letter preview and the search have no time limit of their own: a stalled one waits for the browser's.
- *Close without books* on an event's page takes no lock, so two people pressing it at once both go through. Nothing is counted twice.
- An old-style bill can print `-$0.00`, and the text version of the billing digest has no link to the event.
- Two tables with one title merge in a kept report's copy.
- About 20 test uploads are never closed, which only warns.
- More under sweeps 2 and 3.
