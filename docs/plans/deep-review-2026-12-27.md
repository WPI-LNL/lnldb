# Deep review, fifth pass (2026-12-27)

Status: **under way.** Asked for by the maintainer: everything added since the fourth pass (`deep-review-2026-12-24-2.md`), which ended at 6c4f0dde. On `deep-review-2026-12-27`, off `claudes-plan` at 4560ef0b (the same as GitHub's when it began). Older code was read for context and fixed only where the new code broke it or shares its fault.

Security findings are in `deep-review-2026-12-27-private.md`, which git does not track.

## How it is run

Six readers, one for each part of the code, in every sweep: crew chief calls, slides and pictures; events; finance; analytics, emails and PDFs; people, meetings and projection; and what every page shares, the Django admin included. Each reads all of its part's new code, proves what it finds and fixes it.

## Progress

- Baseline (d9434e8b): 5,660 tests, with only the three that always fail on Windows (two need WeasyPrint, one is about path separators). `flake8 --select F,E722` and `makemigrations --check` clean.
- Sweep 1, UI: done. 5,669 tests, the same three failing. No migration.
- Sweep 2, speed: done. 5,679 tests, the same three failing. No migration. Measured on SQLite only.
- Sweep 3, structure: done. 5,679 tests, the same three failing. No migration.
- Sweep 4, documentation: done. 5,679 tests, the same three failing. The docs build with no warnings. No migration.
- `claudes-plan` merged in again after sweep 4: Phases 5 and 6 of crew chief calls. Six files conflicted; both sides are kept.
- Sweep 5, security and permissions: done. 5,690 tests, the same three failing. No migration. Details are in the private file.
- `claudes-plan` merged in after sweep 5: physical temp IDs.
- Sweep 6, everything else: done. 5,721 tests on SQLite, the same three failing. On MariaDB 10.5 the new migrations go forward, back and forward on an empty database and on a copy of production, and the whole suite found no fault in the site: what fails there are tests that expect row number 1, SQLite's quotes or names longer than their column.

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
