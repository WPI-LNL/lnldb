# WPI terms

Status: **done**, built on `events-overhaul`, reviewed by the maintainer 2026-12-16. Finance's side was built on 2026-12-16 (T7).

## Goal

LNL names events with the term in them ("Kilroy B26") to tell years and terms apart. The site should know WPI's terms
itself: show them on the calendars, tag each event with the term it counts in, filter the event list by term, and give
reports one term for every day, so names can stop carrying it.

## Decisions

| # | Decision | Date |
|---|---|---|
| T1 | Terms are `Term` rows typed into the admin from WPI's academic calendar each year: A, B, C, D, and E-Term 1 and 2 kept apart. Officers can edit them. | 2026-12-15 |
| T2 | A row holds WPI's first and last day of classes. Grades-due dates are left out. | 2026-12-15 |
| T3 | Every day counts in exactly one term. A break stays with the term that just ended, except the days before A, which are A from the day after E-Term 2 ends (orientation), and C, which counts from January 1 (December after B is B, so holiday socials are B; early January is C). `counts_from` overrides that for one year. | 2026-12-15 |
| T4 | An event's term comes from its start date, never stored, so it can't go stale. A day no row covers has no term: nothing is guessed (the maintainer turned down fixed fallback dates, which could be wrong). A term whose next term isn't typed in yet ends on its last day of classes, and A with no E-Term 2 before it counts from its first day of classes unless `counts_from` is set. | 2026-12-15 |
| T5 | The calendars draw each term's begin and end and the breaks between them from the rows; nothing is typed twice. The days that change classes (holidays, wellness days, alternate schedules, advising, showcase, commencement) are calendar notes. | 2026-12-15 |
| T6 | Codes are LNL's: letter and the year of the classes (A26, B26, C27), with E-Terms as E1-27 and E2-27. | 2026-12-15 |
| T7 | Finance's term over term report moves onto the database's terms, decided by Dillan, and finance's memo matching reads a term code's days from them where the term is typed in. Built 2026-12-16 with [event-analytics.md](event-analytics.md); the past terms, from A16, were loaded the same day (see Progress). | 2026-12-16 |

## Progress

- Built: `Term` and its admin (migration 0078); 2026 to 2027 seeded from WPI's calendar, with its 21 academic days as public calendar notes and officers allowed to edit terms (0079); `events/terms.py` (which term a day counts in, the fallback, the calendar entries); terms and breaks on every calendar and feed; a term tag on the event page, with "before classes" or "after classes" for a break day; a Term column and filter on the event list (`?term=B26`); Home's "This term".
- Checked: the events, data, finance, api, pdfs, accounts and meetings suites; `check_migration.py` on an empty SQLite and a copy of real rows; the calendar in October and December 2026, the event page, the list and Home in both themes. **Not checked: MySQL.**
- Built after: office hours by term (`OfficeHour.term`, migrations 0080 and 0081, `events/office_hours.py`): each of A to D has its own set, only people on exec show, and the `office-hours-reminders` job asks exec to set theirs on the first day of classes and a week later. The reference page has the rules.
- Built 2026-12-16: finance's *Event activity* report and memo matching read these terms (T7), and finance's fixed term dates are gone.
- Built 2026-12-16: the past terms, from A16 (further back than the fall 2019 the analytics plan asked for) to E2-28, in `events/data/wpi_terms.csv`, and 2027 to 2028's academic days in `wpi_days.csv`, from WPI's calendars the maintainer collected; `manage.py load_terms` adds them (reference data out of migrations, `deploy.md`). They include E-Term 2 of 2026, so orientation in August 2026 counts as A26. Dates to check, each with a note in the file: the 2020 to 2021 terms (WPI's revised calendar), A21 and B21 (WPI's updated 2021 to 2022 calendar), and E1-28 (June 20 in the calendar's list, June 27 in its table).
