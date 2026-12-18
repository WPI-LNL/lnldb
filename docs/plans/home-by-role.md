# Home by officer role

Status: **Done 2026-12-18.** Phases 1 to 5 and 7 built; Phase 6 (role reminders) dropped, Home is the reminder (H19).

## Goal

Home holds, or could hold, a lot that is only for one officer: billing for the Treasurer, requests to answer for the
Vice President, and so on. Shown to everyone allowed, it crowds the page. Instead, each officer position gets its own
part of Home with the work that is theirs, set up in the admin, so whoever holds a position next inherits a working
page. Plain members' Home doesn't change.

## What exists

- Home is built from sections in `events/home.py`, each shown only to people who may act on it (by permission). The
  admin's *Home sections* (`data.HomeSection`) can hide a section, order it in its column, or keep it to some groups.
  `HOME_SECTIONS` in `data/models.py` lists them.
- Quick links (`data.QuickLink`) are edited in the admin and can be kept to groups.
- Officer positions are `accounts.Officer`: a title, who holds it (one position per person, `OneToOneField`), and
  `stands_in_for` for an interim or incoming officer. `Officer.acting()` gives who does the job now, the stand-in first.
- Scheduled jobs already email some of this: `events-with-no-lead` (daily), `missing-payers` and `billing-digest`
  (weekly), `nudge-meeting-notices`.

## Decisions

| # | Decision | Date |
|---|---|---|
| H1 | **Roles set Home, in the admin.** Each position's sections are set up there; people don't arrange their own Home. | 2026-12-18 |
| H2 | **Holder and stand-ins both get a role's sections** (an elect shadows before hand-over, an interim covers a gap). Reminders go to whoever is acting, stand-in first, as new events already do. | 2026-12-18 |
| H3 | **One position per person stays.** No one covers two positions at once. | 2026-12-18 |
| H4 | **A role's sections are hidden from other roles**, even officers whose permissions allow the page. The pages themselves stay open to them. A section still needs its page's permission as well as the role. | 2026-12-18 |
| H5 | **First roles and their sections:** | 2026-12-18 |
|  | *President:* card access waiting to go to the SAO, and temp ID requests waiting for approval. | |
|  | *Vice President:* requests to answer (today's *Requests waiting for an answer*), events with no lead, crew gaps. | |
|  | *Treasurer:* billing and money (today's section), missing payers, unpaid and overdue bills, this term's money. | |
|  | *Head Projectionist:* films needing details, projectionists needed, film nights this week, films not yet advertised. | |
|  | *Secretary:* the next meeting's notice, attendance to record, minutes to write, members' active status changes. | |
| H6 | **Role reminders** are wanted alongside the role sections. Which ones is open. | 2026-12-18 |
| H7 | Home's *Edit links* button (to the admin's quick links) is removed; links are edited in the admin only. | 2026-12-18 |
| H8 | **Sections are tied to officer positions** in the admin (a *Positions* box on each Home section), not groups, so a hand-over or a new stand-in needs no other change. | 2026-12-18 |
| H9 | **A role's sections are their own block at the top of Home**, headed with the role, above the person's own events. | 2026-12-18 |
| H10 | **Nothing changes for other officers and members**, apart from losing the sections that moved to a role. | 2026-12-18 |
| H11 | **Role reminders are decided later**, after Home by role is built. | 2026-12-18 |
| H12 | **Positions are matched by exact title in migrations**: one ties *Requests waiting for an answer* to Vice President and *Billing and money* to Treasurer, and one sets *Stands in for* on each "Interim X" and "X-Elect" to "X" where it is empty. A position not found is skipped; the admin can change both after. | 2026-12-18 |
| H13 | **Only the role sees its block**, superusers included. | 2026-12-18 |
| H14 | **The VP watches for a missing chief, not a missing lead**, since not every event needs a lead: *Missing a chief this week*, the next seven days of *Needs a chief* (which stays for everyone, three weeks out). | 2026-12-18 |
| H15 | **The VP's sections leave out films by their kind**, so an Event that books a projection service (a movie on the quad with a 16mm preview) stays the VP's. *Crew wanted* is the wanted crew rows from Open positions, less missing chiefs. The President's *Card access* counts access to send and temp IDs to approve. | 2026-12-18 |
| H16 | **The Treasurer's unpaid bills** are a count and total of every unpaid bill with the five owed longest, and **the year** is the fiscal year to date: billed, received against bills (billed less still owed, so the three add up) and still owed. | 2026-12-18 |
| H17 | **The Head Projectionist's films needing details** are the weeks waiting for a title and the coming advertised film showings with no poster, release year, runtime or rating (not the blurb). **Projectionists needed** looks three weeks ahead, like *Needs a chief*. **Not advertised yet** only counts a showing with a Public night, so members-only screenings aren't listed. | 2026-12-18 |
| H18 | **The Secretary's attendance and minutes** look at meetings of a type that needs notice (General and Exec) from the last 30 days; **meeting notices** look a week ahead by the nudge email's rule; **active status changes** are counts only, linking to the Secretary dashboard. | 2026-12-18 |
| H19 | **No role reminders.** Each officer's box on Home is the reminder, so Phase 6 is dropped. The existing emails stay as they are, to the role mailing lists: *Missing payers* stays with the VP (who sets up events with clients and fixes the payer) though *No payer yet* on Home is the Treasurer's; the billing digest stays the Treasurer's and *Events with no lead* the VP's and Head Projectionist's. If reminders come back, they go to the role's mailing list, not the people holding it, and stay separate from those emails. | 2026-12-18 |
| H20 | **The other positions get a box too**: the Advisor *Temp IDs to put in* (the Advisor's queue from the Temp IDs page), the Technical Director *Trainings expiring in the next month* (by the record that counts) and the Webmaster *Scheduled jobs* and *Members missing details* (no WPI ID, name or email). | 2026-12-18 |

## How it works

- A Home section can be tied to positions (a `positions` field on `HomeSection`, beside `groups`, H8). Tied, it shows
  only to the holders and stand-ins of those positions, and only if they have the page's permission too. Untied, it
  works as today.
- A role's sections sit in a block of their own at the top of Home, headed with the position's title (H9). A stand-in
  sees the block of the position they stand in for.
- Which position is which is set in the admin, never by title in code, since titles change.
- New sections are code in `events/home.py`, one per row of H5, each linking to the page where the work is done.

## Phases

1. **Roles on Home:** `HomeSection.positions`, who holds or stands in for what, and moving *Requests waiting for an
   answer* and *Billing and money* to their roles.
2. **Vice President and President** sections.
3. **Treasurer** sections.
4. **Head Projectionist** sections.
5. **Secretary** sections.
6. ~~**Role reminders**~~: dropped (H19).
7. **Advisor, Technical Director and Webmaster** sections (H20).

## Open

- *Needs a chief* shows to everyone who may chief, not a role: it stays as it is unless decided otherwise.

## Progress

- 2026-12-18: Plan started from the maintainer's answers (H1 to H6, H8 to H11). Home's *Edit links* button removed (H7).
- 2026-12-18: **Phase 1 built.** `HomeSection.positions` (`data` `0015`); `events.home.position_of` and `roles_of` (the position held, and the one it stands in for); a section tied to positions shows only to them, in the role block (`.lnl-role`, headed with the person's position title), tally sections included through `partials/_home_tally.html`, now shared with the side column. Migrations `accounts` `0024` (stand-in links by title) and `data` `0016` (the two ties), H12. Checked: 3,520 tests, the migrations forward and back on SQLite, a copy and MariaDB 10.5 (on the copy all 14 Interim and -Elect positions were linked), and Home photographed as the Vice President and the Treasurer.
- 2026-12-18: Phase 1 committed (bab7fe25).
- 2026-12-18: **Phase 2 built.** Sections `chief-week` (*Missing a chief this week*), `crew` (*Crew wanted*) and `access` (*Card access*) in `events/home.py` and `HOME_SECTIONS` (`data` `0017`), tied to Vice President and President by `data` `0018` (H14, H15). Checked: 3,524 tests, the migrations forward and back on SQLite, a copy and MariaDB 10.5, and Home photographed as the Vice President and the President.
- 2026-12-18: Phase 2 committed (d74539f3).
- 2026-12-18: **Phase 3 built.** Sections `payers` (*No payer yet*, the weekly email's rule moved into `events.jobs.without_payer` so both share it), `unpaid` (*Unpaid bills*) and `year` (*This fiscal year*, money figures in the tally through `Section.money`) in `events/home.py` and `HOME_SECTIONS` (`data` `0019`), tied to Treasurer by `data` `0020` (H16). First built, the year's received money didn't add up with billed and owed, since some events received more than they were billed; it is now received against bills. Checked: 3,529 tests, the migrations forward and back on SQLite, a copy and MariaDB 10.5, and Home photographed as the Treasurer.
- 2026-12-18: Phase 3 committed (4440ca61).
- 2026-12-18: **Phase 4 built.** Sections `film-details` (*Films needing details*), `projectionists` (*Projectionists needed in the next three weeks*), `film-week` (*Film nights this week*) and `unadvertised` (*Not on the films page yet*) in `events/home.py` and `HOME_SECTIONS` (`data` `0021`), tied to Head Projectionist by `data` `0022` (H17). Checked: 3,535 tests, the migrations forward and back on SQLite, a copy and MariaDB 10.5, and Home photographed as the Head Projectionist.
- 2026-12-18: Phase 4 committed (90da5ab7).
- 2026-12-18: **Phase 5 built.** Sections `notices` (*Meeting notices to write*), `attendance` (*Attendance to record*), `minutes` (*Minutes to write*) and `membership` (*Active status changes*) in `events/home.py` and `HOME_SECTIONS` (`data` `0023`), tied to Secretary by `data` `0024` (H18). The Secretary dashboard's suggestions moved into `accounts.views.membership_changes`, which the dashboard and Home share. Checked: 3,540 tests, the migrations forward and back on SQLite, a copy and MariaDB 10.5, and Home photographed as the Secretary.
- 2026-12-18: Phase 5 committed (afbd6b75).
- 2026-12-18: **Phase 6 dropped** (H19). The plan is done.
- 2026-12-18: **Phase 7 built** (H20). Sections `put-in`, `trainings`, `jobs` and `member-details` in `events/home.py` and `HOME_SECTIONS` (`data` `0026`), tied to Advisor, Technical Director and Webmaster by `data` `0027`, sharing one plain row in `partials/_home_section.html`. Checked: 3,556 tests, the migrations forward and back on SQLite, a copy and MariaDB 10.5, and Home photographed as each of the three. Committed as ed2ec3c7.
