# Films: a record for each film, and a public /movies page

## Goal

The club advertises its films by hand today. The database knows every showing, but only as events named like `LNL Presents: Die Hard (35mm) #1`, with nothing a public page could use: no poster, no blurb, no clean title.

This plan adds a **Film**: the film itself (title, year, format, poster, blurb, runtime, rating, who presents it), with its showings attached. A public page at `/movies` shows the films the club chooses to advertise, with their showings, and scrolls back through past terms as far as history has been entered.

## What is there now

- The bulk movie form (`projection/forms.py`, `save_objects`) makes one `EventGroup` per film, named for it, and one event of the Movie kind per showing, all named alike. A term's films usually share a `Program`.
- A movie on the quad, with sound and an inflatable screen, is an Event on purpose, not a Movie (`projection-by-kind.md`). It is Event Production's: blue, its crew and its services.
- `/list` is LNLDB's public calendar (`events.views.list.public_facing`), drawn from the database with no login. It shows only Public events and names no clients.
- Officer photos are already an `ImageField`, and Pillow is installed, so posters need no new package.
- The dev database has an `AHP` group (made in the admin, not by the code).

## Decisions

| # | Decision | Date |
|---|---|---|
| F1 | **A new Film record** (maintainer's choice), not fields on the group or on each showing. A film can run in more than one week, and the poster and words belong to the film, not to a week's billing group or a single night. | 2026-12-17 |
| F2 | **A Film is what is shown, not who runs it.** Any event can be a showing of a Film, whatever its kind. A movie on the quad stays an Event (blue, Event Production's crew, services and bill) and can still be a showing. Attaching a Film never changes an event's kind, colour, lists or counts: "movies shown" and Projection's figures still count the Movie kind only. On members' pages each showing keeps its own mark (the purple bar on Movie showings only). | 2026-12-17 |
| F3 | **The link is a `Showing` row in `projection`**: the event (one-to-one), its Film, and the showing's MyWPI link. The events models are not changed (`events-overhaul-dependencies.md`), and `events` still never imports `projection`. | 2026-12-17 |
| F4 | **The Film's fields:** title; year (optional, to tell remakes apart); format (optional free text, such as *35mm*, the same for every showing of the film); presents line (free text, *LNL Presents* by default, typed for a collaboration such as *SocComm and LNL present*); poster (an optional uploaded image); blurb; runtime in minutes; rating (free text, such as *PG-13*); and **Advertise**. Format and rating are free text, not lists in code, per the project rule on vocabularies. | 2026-12-17 |
| F5 | **The MyWPI check-in link is per showing** (maintainer's choice), since MyWPI has one event per showing. Shown beside that showing's time. | 2026-12-17 |
| F6 | **The presents line is typed, not worked out** from the showings' client or "LNL's own" (maintainer's choice). It handles any partnership, and nothing from billing (clients' formal names) goes public. | 2026-12-17 |
| F7 | **Only advertised Films appear on `/movies`**, and of their showings only those that are Public and not called off, as on `/list`. | 2026-12-17 |
| F8 | **`/movies` is an LNLDB page, beside `/list`** (maintainer's choice). The showings and posters live here, so it is always current and needs no API or script on the static site; the static site's Projection page links to it. It is not one of the removed hand-written pages (`pages`): it is drawn from the club's data, as `/list` is. | 2026-12-17 |
| F9 | **History:** the page shows upcoming films first, soonest first, then past films grouped by term, newest first, with the shared pager, as far back as Films have been entered. A film is upcoming while any of its showings is still to come. A film with no poster gets a plain title card. | 2026-12-17 |
| F10 | **Event names stay the internal label.** `LNL Presents: Die Hard (35mm) #1` still names each showing on crew lists, the calendar, bills, hours and emails, and the public page never shows it; it shows the Film's title and each showing's day, time, place and MyWPI link. The bulk form writes the names from the Film in today's pattern (`<presents line without "Presents">: <title> (<format>) #n`, exact pattern settled in Phase 3). Names are never rewritten when a Film is edited; a stale internal name is fixed on the event. No "rename showings" button. | 2026-12-17 |
| F11 | **Permissions: Django's own `add_film`, `change_film` and `delete_film`** (maintainer's choice: one permission, granular). A data migration gives them to the Officer group; the AHP group gets them by hand in the admin after the deploy, since the code doesn't make that group. `change_film` covers the poster, Advertise and attaching showings. Check with Dillan that granting to AHP sits right with "no role-specific permissions" (`deploy.md`, Decisions); it is a permission for a thing, given to a group that already exists. | 2026-12-17 |
| F12 | **Posters are public files** (default storage, not `private_files`), since `/movies` is public. Uploads are checked to be images (Pillow) and kept under a size limit; the page shows them at a fixed width with the film's title as their alt text. | 2026-12-17 |
| F13 | **A copied event is not a showing** until it is attached from the film's page: `events/copying.py` would have to import `projection` to keep it, which F3 rules out. (Found while building Phase 1.) | 2026-12-17 |
| F14 | **Real showing names mostly don't carry a number**: they read *LNL Presents: Jaws on DCP* or *Interstellar (35mm)*, and many recent ones are the Event kind until the projection-by-kind cleanup. The name reader understands "on 35mm Film" and "in 35mm" as well as brackets and `#n`, and the attach list is newest first for working back through history. | 2026-12-17 |
| F15 | **Advertise starts ticked** (maintainer's choice). The page shows only Public showings (F7), so a members-only screening stays off either way; the box is for a public film the club mustn't promote, such as one whose licence forbids advertising off campus. | 2026-12-17 |
| F16 | **An upcoming film lists only its showings still to come**, and a past film all of its showings, under the term of its last; a film shown again years later moves back to Coming up without its old run. Only a coming showing gets *Check in on MyWPI*. A film with no poster gets a title card, left out on a phone where it would repeat the title. (Found while building Phase 2.) | 2026-12-17 |
| F17 | **The bulk form's film is a free-text box** (maintainer's choice): an existing film's title uses it, a new one makes it, read as an event name is (`SocComm Films presents: Jaws (35mm)` gives its presents line and format), and two films with one title ask for the year. Events are named `<presents line>: <title> (<format>) #n` (maintainer's choice), numbered across all of the film's showings, the format left out when there is none. | 2026-12-17 |
| F18 | **TBD for a film not chosen yet** (maintainer's request): typing TBD makes the showings as `Movie TBD #n` with no film. Attaching one to a film, from either side, renames it from the film; that is the only name ever rewritten (F10). A blank week still makes nothing, since Saturday and Sunday start ticked. | 2026-12-17 |
| F19 | **The bulk form is two cases** (maintainer, 2026-12-17): the CS department's weekly movie, Tuesdays at 7 pm, whose title often comes the day of, with no poster and nothing advertised; and LNL's own weekly Fri/Sat/Sun at 8 pm, whose dates are known long before the title and format, with posters made a few weeks ahead. The form should make the dates as placeholders first and have the titles filled in later (Phase 4). | 2026-12-17 |
| F20 | **CS gets its own rights**, so CS showings make no Film and never appear on `/movies`; their events are only named, `CS Social Movie: Jaws`. No term in the name: the term is in the database now. | 2026-12-17 |
| F21 | **`/movies` lists a week only once its film is known.** No "to be announced" dates (as built). | 2026-12-17 |
| F22 | **A Film is one run of a title** (one week's showings), not the title for all time, so a film shown again a year later is a new Film with its own poster, format and presents line, numbered from #1 again, and listed under its own term on `/movies`. A new run of a title shown before starts with the last run's blurb, rating and runtime. Revises F1, F16 and F17's "numbered across all of the film's showings". Proposed 2026-12-17 and taken as agreed ("that all makes sense"); confirm at review. No model change. | 2026-12-17 |
| F23 | **The bulk form's service is optional**, also for another organization (maintainer's request): left empty, none is booked and services are added on each event. A week has an × to remove it (the shared row X, `formset_rows.js`). Built 2026-12-17. | 2026-12-17 |
| F24 | **A CS week's placeholder is `CS Social Movie: TBD`** (maintainer's choice), renamed to `CS Social Movie: Jaws` once the title is known. | 2026-12-17 |
| F25 | **The placeholder name carries a batch's choice** (maintainer's choice, option A of three): page 1 has an optional "Name the showings" box. Empty, the batch makes Films and its weeks start as `Movie TBD #n`; filled (*CS Social Movie*), it is name-only and its weeks start as `CS Social Movie: TBD`. The *Fill in films* page reads the placeholder: `Movie TBD` makes a Film and attaches, `<name>: TBD` renames the events to `<name>: <title>`. Nothing new is stored and no program is needed. Not chosen: a setting on `Program` (a projection field on an events model, against F3) and a saved movie series in `projection` (a model and an admin page for two batches a term; the way to grow if page 1 gets tedious, since it would also fix page 1 prefilling from whichever batch was last). A placeholder edited by hand into something else is no longer offered for filling in. | 2026-12-17 |
| F26 | **Step one starts with the choice, *On the movies page* or *Not on the movies page*** (maintainer's choice of names, over "named showings" and "unlisted"), each with a line saying what it means; the name box shows, and is required, only for *Not on the movies page*. The rest of step one is in parts: the showings, who and billing, when and where. Step two and Fill in films follow the choice (*Title* for a named batch; a *Not on the movies page* tag). Still decided by the name alone (F25): no new field. | 2026-12-17 |
| F27 | **Fill in films is a section of Film showings, not a page of its own** (maintainer's choice, the third of three, over keeping both and a count on the button): *Waiting for a title*, at the top of the film list, shown only when a week is waiting and to those who may bulk add movies. One place for everything about films; the Movies tab keeps only *Bulk add movies*. The old address saves the section and sends a visit back to the list. | 2026-12-17 |
| F28 | **A film's format is a Projection service, booked on its showings** (maintainer's request): a dropdown of the Projection services still offered (16mm, 35mm, 70mm, Digital Projection) in place of typed text, so no new list to keep. Attaching, the bulk form and filling in book it on each event, LNL's own too (which changes events' "LNL's own movies book none"); changing it swaps the service on showings not closed or billed. Services added by hand, such as 16mm for one night, stay. Names carry the format only for a film gauge, read from the service's name (`35mm`), so digital is `LNL Presents: Jaws #1`: the gauge is read, not listed, so a new gauge needs no code. Not done: renaming existing showings when the format changes. | 2026-12-17 |

## Phases

### Phase 1: Films and showings, for members

- `projection.Film` and `projection.Showing` (F3, F4, F5), registered with django-reversion, with the migration and the data migration giving the Film permissions to Officer (F11). Check both with `check-migration`, on MySQL and back.
- Under Projection, a **Films** tab (`data/navigation.py`, `projection.view_film`): the list (title, year, Advertise, next showing, poster thumbnail), a Film's page (its details, poster and showings, each with its kind's mark and MyWPI link), and New and Edit (`change_film`), with the poster upload (F12).
- **Attach showings** on a Film's page: find events by date and name, any kind (F2), tick them, and set each one's MyWPI link. To back-fill history quickly, the new-Film form can be started from an event: it suggests the title, format and presents line by reading the event name (`LNL Presents: Die Hard (35mm) #1` gives *Die Hard*, *35mm*, *LNL Presents*), and offers that event's same-named siblings to attach.
- An event that is a showing says so on its page (a "Showing of *Die Hard*" line linking to the Film) for those who may view films.
- Tests: the models and permissions, the name parsing, attaching any kind, kind and counts unchanged by attaching (F2), the upload refusing a non-image and an oversize file.
- Docs: `docs/reference/projection.rst` (Films and showings), a help page for the Head Projectionist in `docs/help/`.

### Phase 2: the public `/movies` page

- `/movies/` (no login), on the public layout `/list` uses: advertised Films (F7), upcoming then past by term with the pager (F9). Each film: poster or title card, presents line, title and year, format tag, rating, runtime, blurb, then its showings (day, time range, place, *Check in on MyWPI* when set).
- Nothing on it names a client or shows an internal event name (F6, F10). Only Public, not-called-off showings (F7); a Film with none left to show doesn't appear.
- Tests: what shows and what doesn't (not advertised, members-only showing, called off, no showings), the order and the term grouping, the pager, and no login needed.
- Check it with `check-page` signed out, light and dark, desktop and phone.
- The static site's `projection.html` links to it (on its `claudes-plan` branch).
- Docs: the reference page, and `docs/develop/architecture.rst`'s URL list.

### Phase 3: the bulk movie form and the event form

- The bulk movie form takes a Film (pick one, or make one from the form's film name), makes a `Showing` for each showing, and names the events from the Film (F10).
- A Film picker on an event's page for those with `change_film`, so a quad event can be attached where it is booked (F2), as well as from the Film's page.
- Tests for both, and the projection reference and help updated.

### Phase 4: placeholders first, titles later (built 2026-12-17, waiting for review)

- Page 1 takes the **days** (Mon to Sun, Fri/Sat/Sun to start) and the **time** (the Movie kind's to start), which fill every week's row; a row can still be changed.
- **A week with no film makes placeholders**, not nothing; a week is skipped with its × (F23).
- **Showings with or without Films:** page 1's optional "Name the showings" box; empty makes Films (LNL), filled only names the events (CS, F20). The placeholder name carries the choice to the fill-in page (F25).
- **A *Fill in films* page** beside *Bulk add movies* (since folded into Film showings as *Waiting for a title*, F27): the weeks still named as placeholders, one row each, the same film box; saving makes the week's Film (or, for name-only batches, renames the events) and attaches and renames the showings.
- **One Film per run** (F22): the bulk and fill-in forms make a new Film each week, prefilled from the last run of that title, instead of matching an old one.

## After the deploy

- Give the AHP group `add_film`, `change_film` and `delete_film` in the admin (F11). Goes in `deploy.md`.
- Back-fill past films as far as the club wants (F9), with *Attach showings*.

## Follow-ups

- **To do:** review the whole bulk movie process with the maintainer, step one to the summary page, for refinement and clarity: the steps' wording and order, the Film box and TBD, the names it writes, and what it says it made.

## Progress

- 2026-12-17: plan written with the maintainer's choices (F1, F5, F6, F8, F9, F11). Nothing built.
- 2026-12-17: Phase 1 built, waiting for review. `Film` and `Showing` (migrations 0008 and 0009, Officer given the four Film permissions there and in `fixtures/groups.json`), the Film showings tab under Projection (the maintainer's name for it, since a film gathers its showings over the years; list, a film's page, New and Edit with the poster, Delete), *Attach showings* with any kind of event, a showing's MyWPI link, *Make a film from this showing* on a movie's page and *Showing of* on a showing's, and the film in the admin. Tests in `projection/test_films.py`. Migrations checked on an empty SQLite database, a copy of the dev database and MariaDB 10.5 (forward, back, forward). Pages checked light and dark, desktop and phone. The development server doesn't serve `/media/`, so posters only show in production; see the reference page. Help: `docs/help/events/films.rst`.
- 2026-12-17: Phase 2 built, waiting for review. `/movies/` (`projection/movies.py`, `site_tmpl/films/movies.html`), no login, on the members' layout as `/list` is. Tests in `projection/test_films.py` (`MoviesPageTests`). Checked signed out, light and dark, desktop and phone, on a copy with invented films. The static site's Projection page and site map link to it, on its `claudes-plan` branch (not committed).
- 2026-12-17: Phase 3 built, waiting for review. The bulk movie form finds or makes each week's film, names and attaches its showings (F17), and takes TBD (F18); its week step shows its errors with its layout. *Attach to a film* on any event's page (`film_views.event_film`). Tests in `projection/test_films.py` (`BulkFilmTests`); the old bulk test now looks events up by their new names. Help: the bulk form's and the films page.
- 2026-12-17: from the Phase 3 review: posters are drawn at 11x17 (the shape LNL makes them), the help text asks for 11x17 at 660×1020 px or more (`projection.0010`, words only, no SQL either way), and every new poster and officer photo is shrunk and saved as WebP on upload, so the poster limit is raised from 5 MB to 25 MB; and with `DEBUG` on, the development server serves `media/films/` and `media/officers/` (only those, as private files can share the folder), so posters show locally (`data/images.py`, `CompressedImageField`, no migration). Pictures already uploaded are left as they are. The Phase 2 line's "not committed" is out of date: the website's links are in its 4c945b2.
- 2026-12-17: the bulk movie form after the maintainer tried it: the matinee is gone (a showing at another time is changed on its event), each week has a box for every day from Monday to Sunday with Friday, Saturday and Sunday ticked to start, page two says how to skip a week and what time the showings get, and the last date's calendar opens on the first date's month and can't be before it (`data-not-before` in `lnl.js`, checked on the server too).
- 2026-12-17: the bulk form's weeks each have an × to remove them, and the service is optional for another organization's movies (F23). Phase 4 discussed and written down (F19 to F22); not built.
- 2026-12-17: Phase 4 settled with the maintainer (F24, F25). Not built.
- 2026-12-17: **Phase 4 built, waiting for review.** Step one takes the days (`days`, Friday to Sunday ticked) and the time (`time`, the Movie kind's start), which tick every week's row and time every showing; a showing lasts the Movie kind's start to end. A week left empty makes `Movie TBD #n` placeholders. "Name the showings" (`series`) makes a name-only batch: `CS Social Movie: TBD`, or `CS Social Movie: Jaws` with a title, and no film. Each typed title makes a new film for the run (`films.new_run`, replacing `film_for`), numbered from #1. *Fill in films* (`film_views.fill_in`, under Movies beside *Bulk add movies*) lists the placeholder weeks and fills them (`films.placeholders`, `films.fill_in`). No migration. Tests in `projection/test_films.py` (`BulkFilmTests`) and `projection/tests.py`; the whole suite passes. Pages checked light and dark, desktop and phone, on a copy with invented placeholders. Decided while building, for review:
  - **What a new run copies** from the last run of its title (and year, if typed): the year, blurb, rating and runtime. Not the poster, format or presents line, which are the run's own.
  - **Fill in films lists placeholders from 14 days ago on** (`PLACEHOLDER_DAYS`), so one forgotten on the day is still there, and leaves out any called off, closed or billed. It is a row per group (a week); a placeholder with no group is a row of its own.
  - **It uses the bulk form's permission** (`add_bulk_events`), since it finishes what that form started.
  - **A week's group is renamed with it** when it is filled in: a Movie TBD week's group takes the film's title, as the bulk form names a group for its film, and a name-only week's group `CS Social Movie: Jaws`.
  - **A typed TBD is the same as an empty film** on the bulk form.
  - **A week with no day ticked makes nothing**, as before. F18's "a blank week still makes nothing" no longer holds: a blank week makes placeholders.
  - **The service starts empty** (maintainer's request), rather than as the last bulk showing's; the place still does.
  - **The days on step one sit side by side**, and the weeks' table scrolls inside its own box on a phone (it had ten columns since the day boxes; `formset_crispy_generic.html` now wraps it in `lnl-table-wrap`).
- 2026-12-17: step one split by F26, with `data-shown-for` in `lnl.js` for a box needed by one choice only. Tests in `BulkFilmTests`. Pages checked light and dark, desktop and phone.
- 2026-12-17: step one shows the payer, SGA-funded, the rights and the service only for another organization's movies, and the rights estimate only with *LNL gets the rights* ticked (maintainer's request); the form drops them otherwise. Found on the way: a payer typed before switching to *LNL* was added to every event as its client. `data-shown-for` takes tick boxes and several conditions.
- 2026-12-17: /movies puts the posters first (maintainer's request): the next film as a feature with a 320px poster, the rest coming up as a 200px poster grid with their showings, past terms as a 140px poster wall; the no-poster card is 11x17 to line up. `check_page.py` copies the posters and officer photos into its scratch media so the page can be photographed.
- 2026-12-17: the coming-up grid shows each film's format, rating and runtime, and a showing's check-in link appears only from a week before it (maintainer's request: it's only useful that week).
- 2026-12-17: *Fill in films* folded into Film showings as *Waiting for a title* (F27); its own page and the Movies tab's button are gone, `projection:fill-in` (now `films/fill-in/`) only saves.
- 2026-12-17: the bulk form's step one has a button for the term on now and the next two that fills the first and last dates with its days of classes, from today for the term under way (maintainer's request; `term_buttons`, `data-fill-dates` in `lnl.js`).
- 2026-12-17: a film's format is a Projection service, booked on its showings (F28). Migrations `projection.0011` to `0013` (new field, rows read across, old text dropped) checked forward, back and forward on an empty SQLite database and a copy of the dev database; **MySQL not checked** (no MariaDB on this machine).
