# Access: card access, temp IDs and keys

Status: **Done 2026-12-18.** All six phases are built and reviewed, and the UI pass is built and was reviewed by the maintainer 2026-12-28.

## Goal

The club's card access policy (the constitution's card access chapter) has three access levels in WPI's card access
system: Current Executive Board, Event Card (Loaner) and Office Group. Today one officer keeps who has which in a
spreadsheet by hand, and fills in the Student Activities Office's bulk request form to change it. Key rings in the
lockbox are signed out on paper.

The site should:

- keep who is on each access level, why, and until when (what each level opens is in the wiki)
- write the SAO's bulk request form for the changes waiting to go in, and track them until they are done
- take temp ID requests from crew chiefs, have exec approve them and the advisor put them in, and remind a chief who
  will need one
- keep the physical temp cards, which are still used now and then
- sign key rings out of the lockbox and back, with the box audited each time and the ring's officer told

## Decisions

| # | Decision | Date |
|---|---|---|
| A1 | **Nothing real is seeded.** Levels, reasons, rings and cards are entered in the admin. No migration or fixture holds them; the development data gets invented ones. | 2026-12-18 |
| A2 | **A new app, `access`,** with a tab under Members and a page for each part: Card access, Temp IDs, Keys. | 2026-12-18 |
| A3 | **The control card level is not tracked.** The report lists a fourth level (configuration and special cards); it is left out. | 2026-12-18 |
| A4 | **End dates.** A student's access ends May 31 of their graduation year (their class year), which is also what "no expiration" in the policy means for students, since the SAO requires an end date for them. The advisor's is blank and never ends. Alumni lose their badge at graduation, so they hold no access. Each **reason** (Current Exec, Interim, Facilities Liaison, Advisor, Former Exec, Passed Practical Projectionist, Repeater Manager, Appointed Position, entered in the admin) says how its end date is suggested: graduation, a fixed day the next year (for Current Exec, the last day of February), none, or typed in. The suggestion can always be changed. | 2026-12-18 |
| A5 | **The site doesn't know election dates.** Interim and special elections make any rule wrong, so it only suggests an end date and lists access ending soon. | 2026-12-18 |
| A6 | **Who is told about temp ID requests is set by position**, not by person: an admin settings row lists the positions told of new requests (the President, sometimes the Vice President too) and the positions told of approved ones to put in (the Advisor). Positions move with elections, and an interim officer's position (made in the admin as today, *stands in for* the regular one) is told in its place (`Officer.acting`), with nothing to change in the settings. Anyone on exec may approve, and any officer may mark one done, so no new group is needed; the advisor is in the Officer group with the title Advisor. | 2026-12-18 |
| A7 | **Temp ID dates are suggested wide and never limited**: from a week before the first occurrence of the events it is for (for setup, and the advisor puts requests in twice a week) to two days after the last, which the chief can change. The two numbers are set in Temp ID settings, and the dates are filled into the form as events are ticked (maintainer, after review). A person reviews every request, so there is no limit, and extending one again and again is fine. A request can cover several events. | 2026-12-18 |
| A8 | **New or extension is the site's call**: a request for someone whose temp ID is already active, or already asked for, and ends before the new end date is an extension of it; anything else is new. | 2026-12-18 |
| A9 | **A physical card is a choice on the request**, for alumni without a working badge or access that didn't go through in time. Once approved, the approver hands a card over from where they are stored and records which. | 2026-12-18 |
| A10 | **What is on a ring stays in the wiki.** First built as keys on each ring (code, issue number, what it opens) and a sealed ring's seal number, ticked at check-in; removed after review (maintainer and Ben, 2026-12-18), along with card readers, since the wiki already keeps them and nothing in the site needs them. A ring is a label and its officer. | 2026-12-18 |
| A13 | **A ring missing from the box is told to the President's list**, not only to its owner. The President is in charge of keys and card access. | 2026-12-18, the list 2026-12-25 |
| A14 | **Any Active member or alumnus may ask for a temp ID; only crew chiefs are reminded to.** An alumnus has no working badge, so theirs is always a physical card. | 2026-12-18 |
| A15 | **Current Executive Board and Office Group are added together**: on the Add access screen, which has a row per level, each with its own reasons and end date (the last day of February next year, and graduation). First built as one level *also adding* another; replaced after review, since it was confusing (maintainer 2026-12-18). | 2026-12-18 |
| A16 | **Reminders for things not brought back are set, not written in code.** Each ring has *remind after N days* (blank for never), set by its owner, since each has their own preference: the owner is told who has it after that many days out, and again every that many days until it's back (changed after review from reminding the holder, maintainer 2026-12-18). Nothing is sent while the owner has it, since owners often carry their own ring, and they aren't told when they take it themselves. Physical cards share one setting in the settings row: days after the request's end date. | 2026-12-18 |
| A17 | **Built in Phase 1:** a level *also added* another, set in the admin, rather than the code knowing which level is Current Executive Board (removed after review, A15). *Ended* is shown, not stored: access past its end date, listed with access taken away early (which is only for leaving a position early or misusing access, maintainer 2026-12-18). A blank end date is worked out on save, so there's no script on the form. Officers get seeing, adding and changing access and readers; levels and reasons stay in the admin. Someone held for two reasons is one row with both, ending at the later date. | 2026-12-18 |
| A11 | **The lockbox has no approval step.** Any Active member, officer or alum can take a ring, and a ring is only handed to one of them (alumni added after review, maintainer 2026-12-18); they ask exec first, often in person, so the site tells the ring's owner instead of asking them. Each check out and check in ticks the rings in the box; a hand-off doesn't, since it happens in an event space or outside, away from the box. Everything goes in a log that can't be edited. | 2026-12-18 |
| A12 | **Dillan's spreadsheet is typed back in by hand**, not imported. | 2026-12-18 |

## How it works

### Card access

- **Level** (`AccessLevel`): its name as WPI's system shows it. What it opens (the card readers) is in the wiki (A10).
- **Reason** (`AccessReason`): why someone holds a level, and how its end date is suggested (A4).
- **Access** (`Access`): one person, one level, a reason, an end date (blank only where the reason allows) and a status:
  - *to request*, *requested*, *active*
  - *to remove*, *removal requested*, *removed*
  - *ended*, when the end date passes

  Someone can hold a level for two reasons (a former exec member who is also a Passed Practical Projectionist); that is
  one row with both reasons, ending at the later date. Every change is kept in its history (django-reversion).
- The page lists everyone by level and status, filters by reason, and shows what ends in the next two months. The WPI
  ID shows only to those who may manage access.

### The bulk request

The page lists every row *to request* or *to remove*. Tick the ones to send and it writes the SAO's spreadsheet: WPI ID,
first and last name, end date, the level, nothing in the building, floor, room, reader or time period columns, and for a
removal "Please remove this access level" in red in Notes. The ticked rows become *requested* or *removal requested*,
and the file is kept with who made it and when (private storage, since it has WPI IDs). When the SAO says it's done,
*Mark done* makes them *active* or *removed*; a row they refused goes back to *to request* with a note.

### Temp IDs

1. An Active member or alumnus (usually a crew chief), or an officer for them, asks: dates (suggested from the events' occurrences, A7), the events, why, and *I need a physical card*.
2. The positions in the settings (A6) are told. Someone on exec approves or declines, with a reason the chief sees.
3. **Virtual:** the Advisor's position is told, and the Temp IDs page lists approved requests waiting, each marked
   *new* or *extend to <date>* (A8). Whoever puts it in marks it done, which makes or extends the person's Event Card
   access row.
4. **Physical:** the approver hands over a card and records which (below).

### Reminders

When someone is made crew chief of an event, the site checks whether they hold Current Executive Board through the
event, or a temp ID (active, waiting or asked for) covering it. If not, they are told to request one, with the dates
filled in, and whether it would be new or an extension. If they hold Office Group, the message says so, since some
events only need the office.

The Temp IDs page lists the chiefs of coming events with no cover, whether each has Office Group, and *Request for
them*, which fills in the form for an officer.

### Physical temp cards

**Card** (`TempCard`): a label, its 5-digit card number (officers only), added in the admin, and its state, *stored*, *out* (to whom, since when, for which request) or *lost*. Marking
one lost says to email campus card access to deactivate it, and marking it found again to ask for it back. Each change is
logged.

### Keys

- **Ring** (`KeyRing`): a label, its owner (a person) and its order, set in the admin. Its keys and seal are in the
  wiki (A10).
- **Box log** (`BoxEvent`): check out, check in, or hand off one ring, who, to whom and when, with the rings ticked as
  in the box at that moment for a check out or in. A ring that should be in the box and wasn't ticked is flagged on the
  page, and the President's list is told (`events.tell.tell_president`).
- The owner is told when their ring is checked out or handed off, by email or Slack as they prefer (`events.tell`).
- The page shows each ring and where it is now (in the box, or with whom); the log is filtered by ring and person.

## Phases

1. **Card access.** The app and its tab, levels, readers and the report upload, reasons, access rows with their
   statuses, end date suggestions, the list and *ending soon*, permissions, history, reference and help docs.
2. **The bulk request.** The file in the SAO's format, kept files, *Mark done* and refusals.
3. **Temp IDs.** Request, approve, the settings row and who is told, the advisor's queue, new or extension, done makes
   the access row.
4. **Reminders.** The check when a chief is assigned, and the list of chiefs with no cover.
5. **Physical temp cards**, with the reminder for cards not returned in the scheduled jobs.
6. **Keys and the lockbox**, with each ring's reminder in the scheduled jobs.

## Open

Nothing.

## Progress

- 2026-12-18: plan written from the maintainer's draft, the card access policy, the SAO's bulk request form, the card
  access report and the current spreadsheet (looked at, not kept; none of it is in the repository). Phase 1 is next.
- 2026-12-18: **Phase 1 built.** The `access` app: `AccessLevel`, `Reader`, `AccessReason`, `Access` (`0001`), the Officer permissions (`0002`, and `fixtures/groups.json`), the Access tab under People (Card access, with a Show switch for current, ending soon and ended, Readers, and *Add access*), the add and change form with suggested end dates and *also adds*, the report upload (`readers.py`), the admin, tests (`access/tests.py`), `docs/reference/access.rst` and `docs/help/access/card-access.rst`. Migrations checked forward and back on SQLite, a copy and MariaDB 10.5. Nothing seeded.
- 2026-12-18: Phase 1 reviewed by the maintainer, with two changes: current, ending soon and ended are a Show switch on Card access rather than views of their own, and access past its end date leaves Current for Ended, since taking access away is only for leaving a position early or misusing it. Committed 0bca7f21.
- 2026-12-18: **Phase 2 built.** `AccessRequest` and `RequestLine` (`0003`, checked forward and back on SQLite, a copy and MariaDB 10.5), `access/bulk.py` (what is waiting, the SAO's spreadsheet, making a request, settling a line), the Requests page and a request's page with the file download (`access.change_access`, since the file holds WPI IDs), the request file in the private store (`data/tests/test_private_files.py`, `data/storage.py` and `deploy.rst` list it), tests, the reference and help pages. Decided while building: the end date sent is kept on the line; refusing needs a reason, which goes into the access's note; a row changed by hand after it was sent is never moved by marking the request; no new permissions.
- 2026-12-18: Phase 2 reviewed and committed (bea45c55).
- 2026-12-18: **Phase 3 built.** `TempIDSettings` and `TempIDRequest` (`0004`), the Officer permissions to approve and put in (`0005`, and `fixtures/groups.json`), checked forward and back on SQLite, a copy and MariaDB 10.5. `access/tempids.py` (who may ask, the suggested dates from the events' occurrences, new, extend or already covered, approve, decline, put in, and who is told through `events.tell`), the Temp IDs page, asking, a request's page with Approve, Decline, Mark put in and Withdraw, *Ask for a temp ID* on the Access tab, tests, reference and help. Decided while building: alumni wait for Phase 5, since theirs are always physical cards, so Phase 3 lets Active members and officers ask; the access a temp ID makes has no start date (WPI's system has it), only the end; putting one in never shortens access and restarts access that had ended; the asker or the person can withdraw until it is put in.
- 2026-12-18: Phase 3 reviewed and committed (28ddcec7).
- 2026-12-18: **Phase 4 built.** `TempIDSettings.covering` and `office` (`0006`, checked forward and back on SQLite, a copy and MariaDB 10.5). `access/reminders.py` (covered, the reminder, the uncovered list), `access/signals.py` on a new crew chief, the *Crew chiefs with no temp ID* list on the Temp IDs page with *Ask for them*, tests, reference and help. Decided while building: the reminder goes once, when someone is made chief, riding on the crew notice's check that the person is new to the event, rather than on a schedule; the list on the page catches the rest without a scheduled job. Access counts as cover while it waits to go in, not while it waits to come off. Covering levels and the office level are settings, not names in code. Office Group is mentioned rather than counted as cover, since only the chief knows whether the event needs more than the office.
- 2026-12-18: Phase 4 reviewed and committed (88f283ce).
- 2026-12-18: **Phase 5 built.** *I need a physical card* on the request, `TempCard` and its log `TempCardLog`, and the card reminder setting (`0007`); the Officer card permissions (`0008`, and `fixtures/groups.json`); both checked forward and back on SQLite, a copy and MariaDB 10.5. Alumni may now ask, and theirs is always a card. Approving a card tells only the person and lists it under *Physical cards to hand over*; *Hand over a card* picks a stored card and finishes the request. The Temp cards page (Returned, Lost, Found, add a card), the `remind-temp-cards` daily job, tests, reference, help and the jobs table. Decided while building: a handed-over card makes no access row, since the card is the access; an alumnus who is also Active or an officer isn't forced to a card; cards are added on the Temp cards page by officers rather than only in the admin; the card reminder repeats every that many days, as a ring's will; Lost and Found only say to email campus card access, the site doesn't send it.
- 2026-12-18: Phase 5 reviewed and committed (bb3ef17c).
- 2026-12-18: **Phase 6 built.** `KeyRing`, `Key` and `BoxEvent` (`0009`); `access.use_keyring` for Active and Officer, and editing rings and keys for Officer (`0010`, and `fixtures/groups.json`); both checked forward and back on SQLite, a copy and MariaDB 10.5. `access/lockbox.py` (check out, check in, hand off, the box check, who is told), the Keys page with the lockbox log, a ring's reminder set by its officer, the `remind-key-rings` daily job, tests, reference, help and the jobs table. Decided while building: rings and keys are entered in the admin, where who has a ring is read-only so every move is logged; the log can't be edited even by superusers; the rings to tick start unticked, so each is looked for; a ring not ticked shows *Missing* until a later check ticks it; a seal that wasn't there is told to exec along with missing rings; the officer isn't told of a move they made or a ring handed to them; a hand-off keeps the date the ring left the box, so reminders carry on to the new holder; only the ring's acting officer, or whoever can change rings, sets its reminder.
- 2026-12-18: Phase 6 reviewed and committed (378f9fec).
- 2026-12-18: **After review, readers are typed in** (maintainer): WPI's card access report has no fixed format, so the upload (`access/readers.py`) is gone; *Add a reader* and *Change* on the Readers page take its code, where it is, building, schedule and the levels that open it, ticked. Same permission as before, `access.change_reader`.
- 2026-12-18: **After review, temp cards changed** (maintainer): each card has its 5-digit card number (`TempCard.number`, `0011`), shown only to officers, on the Temp cards page and in the Lost and Found messages, not on a request's page; cards are now added in the admin like key rings, replacing the box on the Temp cards page, and the admin can't change where a card is, so every change is logged.
- 2026-12-18: After-review changes committed (6b105e7f).
- 2026-12-18: **Readers, keys and seals removed** (maintainer and Ben): they stay in the wiki (A10). `Reader`, `Key`, `KeyRing.sealed` and `seal`, and `BoxEvent.seal_there` are dropped (`0012`), with the Readers page, the Keys column, the seal tick at check-in and the officers' reader and key permissions in `fixtures/groups.json`. Migrations `0002` and `0010` still make those permissions on a new database, since committed migrations aren't edited; they open nothing.
- 2026-12-18: **Rings changed after review** (maintainer): a ring belongs to a person (`KeyRing.owner`, copied from whoever held the officer position it had) rather than a position, and has an order set in the admin, used everywhere rings are listed; a hand-off asks only who to, with no box check, and doesn't clear a *Missing* flag; the reminder goes to the owner, naming who has the ring, not to the holder. In `0012` with the removals, the owner copied in `0013` and the position dropped in `0014`, kept apart so MySQL can undo each.
- 2026-12-18: **Lockbox users and the box check on a phone** (maintainer): Alumni may use the lockbox too (`0015`, and `fixtures/groups.json`), and a hand-off only goes to an Active member, officer or alum (`lockbox.GROUPS`, checked in `lockbox.move` and on the form). The rings to tick are tiles big enough to tap (`lnl-tick-tiles`, a new shared class in `lnl-theme.css`).
- 2026-12-18: Ring changes committed (374de474).
- 2026-12-18: **Temp ID form after review** (maintainer): the days before and after the events are set in Temp ID settings (`days_before`, `days_after`, `0016`, starting at 7 and 2); the suggested dates are filled into From and To as events are ticked (`EventTicks` carries each event's dates, `static/js/temp-id-dates.js` fills them, leaving a typed date alone) and are already there when the form is opened from a reminder, replacing the help text that said to leave them blank; *I need a physical card* says it is for alumni without a WPI ID; the Temp IDs page's *Yours* is *Your requests*.
- 2026-12-18: Temp ID form changes committed (5c4c09f2).
- 2026-12-18: **Add access after review** (maintainer): reasons stay, and the form is now whose first, then a row per level with a tick, several reasons and an end date, with a button under each date for each reason that suggests one for that person (reusing `lnl.js` `data-fill-dates`); *also adds* (`AccessLevel.also_adds`, `also_reason`) is dropped (`0017`). Changing a row keeps its own form.
- 2026-12-18: Add access committed (7db31370). After review (maintainer): Add access leaves out the temp ID level, which should only go through the Temp IDs workflow.
- 2026-12-18: After review (maintainer): the bulk request file copies the look of the SAO's form (widths, gray and blue heading row, red required marks, `mm-dd-yy` dates, the WPI ID as a number), since the SAO would query a file that looks different.
- 2026-12-18: Bulk file look committed (8294e61a). The maintainer calls access done except UI work, left as a to-do under Open.
- 2026-12-18: **UI pass built** (the maintainer's to-do). Keys, for the lockbox on a phone: rings out come first, then any missing, then the rest; each ring is one short card with its buttons at the right (`lnl-stack-side-actions`, a new option on the shared stacked table) and its reminder only when set; the log's times use `when`; the check-out form asks first ("Tick each ring you can see in the box") and asks nothing when every other ring is out. Every stacked row's buttons are 2.75rem tall on a touch screen, site-wide. Card access, Requests, a request and the temp ID lists stack on a phone instead of scrolling sideways. Temp IDs runs in the order a request goes (approval, put in, cards to hand over, chiefs with no cover, yours), empty lists are one line, and *Ask for a temp ID* sits in its section's heading. A temp ID's details are a facts table, and a tag starting a page's subtitle no longer sits indented, site-wide. Checked in light and dark at desktop and phone width; 3,541 tests.
- 2026-12-18: **Changing access made plain** (maintainer: changing a level was confusing). Change no longer shows the status. A new end date on active access asks whether to send it to WPI on the next request (the default) or only record it, because WPI's system already has it; *Remove access* in the header asks why and queues the removal, or drops access never sent, and *Keep it* undoes a queued removal. A removed row is given back in the admin for now. On the bulk file, a removal's end date is the day the request is made (maintainer). Each row keeps WPI's own end date (`in_wpi`, `wpi_ends`, `0018` and `0019`, checked forward and back on SQLite, a copy and MariaDB 10.5) beside the date asked for, so a refused new date goes back to active with WPI's date and a note, rather than losing it (maintainer's choice of the two ways). A refused line is marked *Refused, send again* or *Refused, drop it* on the request page (maintainer): dropping puts the access back to what WPI's system has, which is also how a whole request that never reached WPI is called off.
- 2026-12-18: **A temp card's 9-digit WPI ID** (`TempCard.wpi_id`, `0020`, checked forward and back on SQLite, a copy and MariaDB 10.5) is kept beside its 5-digit card number (maintainer), entered in the admin and shown only to officers: on the Temp cards page and in the Lost and Found messages.
- 2026-12-27: **Temp cards are called physical temp IDs** (maintainer): every page, menu, email, reminder, admin label and help page, the page at `/db/members/access/physical-temp-ids/` (the old address is gone) and the `remind-physical-temp-ids` job. The `TempCard` model, its table and its permissions keep their names. Words-only migrations access 0024 and data 0041.
