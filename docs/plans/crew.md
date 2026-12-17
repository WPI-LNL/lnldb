# Crew, revisited

Status: **done: all four phases built on `crew-redesign` (off `events-overhaul`), reviewed by the maintainer 2026-12-16.** See Progress for what differs. Written 2026-12-11 from a proposal by the club's officers and the maintainer's answers. It reopens stage 1.5 (crew and check-in) and part of 2.1 (CC interest) of `events-overhaul.md`. Where the two disagree, this plan wins. It is built on `events-overhaul` before that branch merges (CR15), in a worktree of its own.

## Goal

Make crew on an event match how LNL talks about it: **crew chiefs**, each over one or more departments; **assigned crew** who are expected to show up; and **stagehands** who turn up or say they're coming. Fewer ways onto an event than the overhaul built, and one place to see who was expected and who came.

## Why

The overhaul (1.5 and 2.1, built on `events-overhaul` in f0575eb and later) made every job a `Position`: one row per job, each with one `CrewRole`. A crew chief is a position whose role has `is_lead`. The maintainer's problems with it:

- **Too many ways onto an event.** Lead, named position, walk-up, "I'm coming" sign-up, and asking for an open position are five separate things.
- **No way to keep track of assigned crew who need to show up.** Named positions store a person, a call time and the parts of the event they're called for. But the Crew tab only lists "Checked in now" and "Never checked out". Nothing compares who was expected with who came.
- **No way to capture people who sign up to be stagehands.** "I'm coming" (`CrewSignup`) only opens once the event is Confirmed. It is a small list under the positions table, and it is never compared with who turned up.
- **Crew chiefs are hard to find.** A chief is one row among LD, A1 and the rest. The positions page sits at `/crewchief/<id>/`, but nothing on the page says "crew chief".
- **Chiefs lost their department.** Decision C10 made leads cover the whole event with no category, so nobody can tell the lighting chief from the sound chief.

## How it works today (as built)

| | Model | Who | Rights and duties |
|---|---|---|---|
| Lead | `Position`, role with `is_lead` (seeded "Crew chief") | Must be active, or a reason is given | Everything in `CrewChiefPermLogic` (`events/perms.py`): edit text, times, files, hours, charges, payer; assign positions. Owes a CC report. Gets the work order email and invite (`events/signals.py`). |
| Named position | `Position`, any other role (LD, A1, Spot op…) | Anyone | Sees the event and keeps the pull list. Gets a short message. ("My area", a page for its own departments' notes and files, was built and then removed on 2026-12-15.) |
| Walk-up | none | Anyone who can see the event | Checks in and out; hours are written at check-out (`events/crew.py`). |
| Sign-up | `CrewSignup` | Anyone who can see a Confirmed event | Not binding. Shown under the positions table. |
| Interest | `PositionInterest` on an open `Position` | Members | The Open positions page and board (`events/interest.py`). |

Also tied to `Position`: `Hours.position`, `CrewAttendanceRecord.position`, positions on a Group copied onto its events (`from_group`), the daily no-lead email (`events/jobs.py`, `no_lead`), "Needs a chief" (`events/lists.py`, `needs_chief`; `events/progress.py`, `chiefs_missing`), who owes a report (`events/reports.py`), copying (`events/copying.py`), search (`data/search.py`), Slack (`slack/views.py`) and profiles (`accounts`).

Migration 0036 turned every old `EventCCInstance` into a "Crew chief" position with the old category's name as its note, so old events still show one chief per category.

## The new model

Three tiers. Each person appears once per department of an event, one row per department (CR19, replacing CR8).

| Tier | Who | Departments | Roles | Lead | Owes a CC report | Rights |
|---|---|---|---|---|---|---|
| **Crew chief** | Active member (anyone else needs a reason) | One per row | Optional, free text | Optional tick, a label only | Yes, every chief | Today's lead rights, on the whole event |
| **Assigned crew** | Anyone | One per row | Optional, free text | No | No | See the event; their departments' notes and files |
| **Stagehand** | Anyone who can see the event | None (they pick at check-out, as walk-ups do today) | None | No | No | See the event |

- **Departments.** Every chief and every assigned crew member covers at least one department (CR10, CR11). A role belongs to a department (LD and Spot op are Lighting, A1 and Monitors are Sound, from `CrewRole.category` in the admin), so picking a role ticks its department, and a row's roles are offered from its departments. "Crew chief" stops being a role: it is the tier.
- **Lead is a label** (CR3, CR9). A chief can be ticked as lead of any department they cover, to tell people who is in charge of it. It is optional and changes nothing else: not the rights, not the report, not the daily email. It is shown on the Crew tab, the event list and the work order. Above the chiefs is the event's LNL Contact, as today.
- **No limit on leads** (CR4). Saving warns, and never refuses, when a department has more than one lead. That is the only warning about leads (CR12).
- **Every chief owes a CC report and has chief rights** (CR2), on the whole event, lead or not. Any chief can add, change or remove any crew on the event, in any department, as officers can (CR17).
- **Wanted rows** (CR5). A chief or assigned crew row can have no person yet, shown as **Wanted** ("Wanted: crew chief, Sound"). Members can still say they're interested, from the event or the Open positions page. Giving the row to someone ends the other interest, as today.
- **Stagehands are the old "I'm coming"** (CR6), renamed. Signing up opens as soon as the person can see the event (Members or Public, or Involved for those who can see it), not only once it is Confirmed. Stagehands have their own list on the Crew tab, and anyone can still just turn up and check in without signing up.
- **Who came** (CR7). The Crew tab shows every chief, assigned crew member and stagehand with where they are: not here yet, checked in, done (hours filed), or didn't check in once the event's check-in window has closed. It is worked out from the check-in records and hours, never stored, and nobody marks a no-show as excused (CR16). Walk-ups who checked in without signing up are listed too, so the chiefs see everyone.
- **Needs a chief** (CR13). An event needs a chief when it has none, or when a department it books (has services in) is covered by no chief, or when it has a Wanted chief row. The daily email to the VP list (the Head Projectionist's for projection-only events) lists the confirmed events in the next week that need one, and says which departments: "Spring Concert: no Sound chief". The "Needs a chief" list and the event page use the same rule.
- **Telling people** (CR14). Chiefs and assigned crew alike get the work order PDF and a calendar invite, by email, Slack or both as their preferences say, since both are expected to show up.

Example of the Crew tab:

> **Crew chiefs**
> Sam Rivera · Lighting (lead), Sound · LD, A1 · checked in 6:02 PM
> Wanted · Projection
>
> **Assigned crew**
> Jordan Lee · Sound · A2 · call 5:30 PM · not here yet
>
> **Stagehands** (3 coming)
> Priya Shah · Setup, Strike · done, 4.5 hours
> Alex Chen · didn't check in
> Riley Park (walked up) · checked in 6:40 PM

## Decisions

| # | Decision | Date |
|---|---|---|
| CR1 | Three tiers: crew chief (must be active), assigned crew (anyone), stagehand (anyone; the old walk-up and "I'm coming"). Open positions and interest stay only as Wanted rows of the first two. | 2026-12-11 |
| CR2 | Every crew chief owes a CC report and has chief rights on the whole event. Lead or not makes no difference to either. | 2026-12-11 |
| CR3 | Lead is per department: a tick on each department a chief covers. | 2026-12-11 |
| CR4 | No limit on leads. Saving warns when a department has more than one lead. | 2026-12-11 |
| CR5 | Chiefs and assigned crew can be Wanted (no person yet), and members can ask for them. | 2026-12-11 |
| CR6 | "I'm coming" becomes the stagehand sign-up, open once the person can see the event, with its own list showing who turned up. | 2026-12-11 |
| CR7 | The Crew tab shows who was expected and who came, worked out from check-ins and hours. | 2026-12-11 |
| CR8 | *Replaced by CR19 on 2026-12-15.* One row per person per event (was CQ1). Departments are a small list on the row, each with its lead tick; call time, roles, note and who came are stored once. | 2026-12-11 |
| CR9 | Lead is an optional label to tell people who is in charge. It changes no rights, reports, emails or lists; it is shown on the Crew tab, the event list and the work order. | 2026-12-11 |
| CR10 | Every crew chief covers at least one department (was CQ3). | 2026-12-11 |
| CR11 | Every assigned crew member covers at least one department; picking a role ticks its department. | 2026-12-11 |
| CR12 | The only warning about leads is more than one lead in a department (was CQ2). A booked department with no lead is fine. | 2026-12-11 |
| CR13 | The daily VP (or HP) email lists the confirmed events in the next week missing a chief: no chief at all, or a booked department no chief covers, or a Wanted chief. "Needs a chief" uses the same rule (was CQ4). | 2026-12-11 |
| CR14 | Assigned crew get the work order and a calendar invite like chiefs, by their preferences (was CQ7). | 2026-12-11 |
| CR15 | Built on `events-overhaul` before it merges, in a worktree of its own, so production goes straight from the old crew chief rows to the new model and never runs with `Position` (was CQ6). | 2026-12-11 |
| CR16 | "Didn't check in" is worked out, never stored, and can't be excused (was CQ8). | 2026-12-11 |
| CR17 | Any chief can edit all the crew on the event, in any department; officers too. | 2026-12-11 |
| CR18 | Old crew chiefs become chiefs over their old category, not ticked as lead (was CQ5). | 2026-12-11 |
| CR19 | One row per person **per department**, replacing CR8: a row has one department, picked from a dropdown, and one Lead tick. Someone in two departments, which is rare, has two rows. Several departments on one row made the Edit crew page confusing. Existing rows with several departments are split, one row per department. | 2026-12-15 |
| CR20 | The role is free text. The crew roles in the admin become suggestions, offered for the row's department (their training was dropped by CR23; the suggestions themselves by CR26). | 2026-12-15 |
| CR21 | A new row on the Edit crew page starts as Crew chief, not Assigned crew. | 2026-12-15 |
| CR22 | A crew chief must be in the Active, Alumni or Officer group, the same groups the crew chief picker on `master` allows. There is no override and no reason to give: anyone else is refused, on the Edit crew page, when giving a wanted row, and when a copy keeps the person. | 2026-12-15 |
| CR23 | Nothing checks a role against trainings, since roles are free text: `CrewRole.required_training` is gone, and with it the "reason, if asked" box (`Position.override_reason`). The crew row's note (`Position.note`) is gone too; existing notes and reasons were dropped. | 2026-12-15 |
| CR24 | Named crew is renamed **assigned crew**, on every page and in the code: the tier stored on a row is `assigned` (migrations 0064 and 0065). | 2026-12-15 |
| CR25 | A stagehand can say how long they can stay, replacing reacting to the call for crew in Slack's #work-announcements: the whole time, late, leaving early, or both, with the times (`CrewSignup.arrives` and `leaves`). Only for stagehands, since assigned crew are there the whole time. A time outside the event warns and is kept; nobody is told when it changes; hours still come from check-in. One window per sign-up: a multi-day event is to be several events. | 2026-12-15 |
| CR26 | The role box offers no suggestions: `CrewRole` is dropped (migrations 0074 and 0075), so a role never picks a department; every row picks its own. | 2026-12-15 |

Kept from the overhaul: hours one row per person, event and category (C12); check-in on the event, by anyone who can see it (C7, V1b); typed hours marked as typed (C6); forgotten check-outs closed by the job and fixable by the person or a chief; a missing training warns (C8, since replaced by CR23); a Group can hold crew that its events copy (G5); one person can't be in two places at once, warned (C2). Replaced: C3 and C10 (by CR1 to CR4 and CR9), and C4 stays (exec and the event's chiefs fill crew).

## Data model

- `CrewMember`: `event` or `group` (one of the two, as `Position` today), `tier` (chief or named, fixed in code like statuses, since the permissions and reports depend on exactly these), `person` (empty while Wanted), `roles` (many `CrewRole`), `note`, `call_time`, `occurrences`, `override_reason`, `from_group`.
- `CrewArea`: `member`, `category`, `is_lead`. Unique on member and category. A chief or assigned crew row has at least one, checked by the form, since the database can't.
- `CrewRole` loses `is_lead` and `requires_active`; those belong to the tier now. The seeded "Crew chief" role is retired (`active` off), not deleted, so a rollback has it.
- `CrewSignup` stays as the stagehand sign-up (its name in code can stay). `PositionInterest` points at a `CrewMember`.
- `Hours.position` and `CrewAttendanceRecord.position` point at a `CrewMember`.

Everything that reads the tier or the lead tick asks the model, never a role's name: `event.chiefs`, `crew.chief_of(user, event)`, `crew.uncovered(event)` (the booked departments no chief covers).

## Migration from today's rows

New migrations only. 0035 and later are committed (f0575eb and after) and are never edited.

1. Make one `CrewMember` per event (or group) and person from their `Position` rows: chief if any of their positions had a lead role, otherwise named. Each open position becomes its own Wanted row.
2. Departments: a role's category for named roles; for migrated old chiefs, the category named in the note, not ticked as lead (CR18); for a lead position with neither, the event's first service category, as the old sync rule did. A named row whose roles have no category (Stage manager) gets the event's first service category, and the rehearsal counts them.
3. Point `Hours`, `CrewAttendanceRecord` and `PositionInterest` at the new rows, and keep `from_group` links.
4. Drop `Position` in a later migration, once every reader has moved.
5. Rolling back makes one `Position` per row and role (a chief with no role gets "Crew chief"). Departments with no role are lost on the way back; the rehearsal counts them.

Rehearse with `tools/checks/check_migration.py` (SQLite, a copy of real rows, MySQL), forward and back, and write the counts here.

## What else changes

- **Permissions** (`events/perms.py`): the chief rules read the chief tier instead of `role__is_lead`, with `assign_positions` on the whole event (CR17). Assigned crew get their departments' notes and files, read from `CrewArea` instead of the role.
- **Reports and the Hall of Shame** (`events/reports.py`, `accounts`): every chief owes a report, as today's leads do.
- **"Needs a chief"** (`events/lists.py`, `events/progress.py`, `events/jobs.py`): the CR13 rule, in one function that all three read.
- **Check-out** (`events/crew.py`, `categories_on`, `suggested_split`): the split offers the person's departments; stagehands pick, as walk-ups do.
- **Notices** (`events/signals.py`, `events/tell.py`): the work order and invite to chiefs and assigned crew (CR14); Cancel and Reopen still tell everyone on the crew and the stagehands.
- **Pages:** the Crew tab (three lists and who came), an "Edit crew" page replacing "Edit positions" (with the URL and name changed from `chiefs`), the Open positions page and board listing Wanted rows, a Group's crew, "My calls", and the lead label on the event list and the work order.
- **Copying** (`events/copying.py`): rows copied as Wanted or with their people, as positions are today.
- **Docs:** `docs/reference/events.rst`, `docs/help/events/` (including `whats-new.rst`), `events/CLAUDE.md` (the `Position` rule), and `events-overhaul.md` stage 1.5.

## Phases

1. **Model and migration.** `CrewMember` and `CrewArea`, the data moved, every reader in Python moved off `Position` (permissions, reports, lists, jobs, check-out, copying, search, Slack, profiles). Pages keep working with the least change. Rehearsed both ways.
2. **Pages.** The Crew tab with chiefs, assigned crew, stagehands and who came; the Edit crew page with departments, lead ticks, roles and the CR4 warning; the Group's crew page; the lead label on the event list and work order.
3. **Stagehands, Wanted and notices.** Sign-up opens with visibility (CR6); the Open positions page and board list Wanted rows; the CR13 email; the work order and invite to assigned crew (CR14).
4. **Clean-up.** Drop `Position`, retire the "Crew chief" role and the role flags that moved to the tier, and update the docs and help pages.

Each phase stops for the maintainer's review.

## Progress

- 2026-12-11: plan written from the officers' proposal and the maintainer's answers (CR1 to CR7), committed as 35adc00.
- 2026-12-11: the open questions decided with the maintainer (CR8 to CR18). Lead became a label only; the daily email asks for a chief in every booked department instead. Ready for Phase 1. Nothing built.
- 2026-12-11: all four phases built in a worktree on `crew-redesign`, off `events-overhaul`. The maintainer asked for them in order with one review at the end. Call times are optional (they already were; a test keeps it so).

### Built, and what differs

- **The row is still called `Position`** in code, not `CrewMember`, and its departments are `PositionArea`, not `CrewArea`. About sixty files, the hours, the check-ins and the interest all point at `Position`, so reshaping it kept every link where it was and needed no copy between tables. So Phase 4 drops no table: it drops `Position.role` and the role's lead and active-member boxes instead.
- **Migrations 0055 to 0059.** 0055 adds the tier, the roles and the departments; 0056 moves the data and merges each person's positions on one event or group into one row; 0057 adds the one-row-per-person rules; 0058 retires the "Crew chief" role (unticked, kept for a rollback); 0059 drops the old columns. 0058 and 0059 are separate because MySQL can't undo a table change if the rows half fails.
- **Old chiefs' notes** read "Sound, setup in Office" (0046 added the setup place after the category). 0056 takes the department from before the comma and leaves "setup in Office" as the note. On a copy of real rows every one of the 5,039 rows got a department.
- **Rolling back** makes one position per row and role again, but doesn't split a merged row back into one per category (5,160 positions became 5,039 and stay 5,039 going back). On MySQL, going back also leaves the event and group columns indexed under Django's index names instead of MySQL's own: the same indexes, different names.
- **Phases 1 to 3 went in together**, because the pages, the sign-ups and the notices read the same new rows. They are one commit; the docs (Phase 4) are another.
- **The lead label** shows on the Crew tab, the event list, the public event list, the meeting page and the workorder. A chief's email names their departments, leads marked.
- **The Edit crew page** lays each row's departments, leads and roles out in two columns, so a row isn't a long list of boxes.
- **Assigned crew's Slack notice** leaves off the "Submit CC Report" button, and their email says to check in instead, since only chiefs write reports.
- **Signing up as a stagehand** goes back to the event's Crew tab afterwards, since *My calls* still lists sign-ups only on confirmed events.
- **"Didn't check in"** shows on old events too, for chiefs who never checked in and have no hours. It is the rule (CR16), but old events show many.

Checked: the events, accounts, data, meetings, slack, projection, pdfs and emails suites (the same four Windows failures as a clean checkout); `check_migration.py` on an empty SQLite, a copy of real rows, an empty MySQL and a MySQL copy of production; `check_page.py` on the event's Crew tab, the Edit crew page and Open positions, light and dark, desktop and phone. Not checked: real email and Slack, WeasyPrint (the workorder's crew page), and CI.

### Changed after review (2026-12-15)

The maintainer found several departments on one row confusing, since one person rarely works two. CR19 to CR21 decided and built on `events-overhaul`:
- **Model.** `Position.role` is free text (64 characters) in place of the `roles` list. A row keeps its department in `PositionArea`, now exactly one, so the database can't hold "one row per person per department": the form refuses the same person twice in a department, and `crew.on_in_department`, `interest.assign` and `crew.copy_to_event` check before adding. `position.department` and `position.is_lead` read it. The two one-row-per-person rules are dropped.
- **Migrations 0060 to 0062.** 0060 adds the role and drops the two rules; 0061 splits each row with several departments into one per department (first department, in the categories' order, keeps the hours, check-ins and interest; a group's split rows keep their copies pointing at the group row of the same department) and writes the role names of each department into its role; 0062 drops the roles list. Going back merges each person's rows again and gives back the roles whose names match a suggestion. On a copy of real rows, 5,044 rows became 5,144; rolling back restores them, and the four role links come back with new ids only.
- **Edit crew page.** A Department dropdown, a Role box with suggestions (`static/js/crew-form.js` offers the row's department's suggestions, and those for every department), one Lead tick, greyed out on assigned crew, and new rows starting as Crew chief. A typed role that matches a suggestion fills in an empty department.
- **Readers.** The crew notice is sent once per person, not once per row; Home joins a person's jobs on one event; copying, groups and wanted rows work per department. The Crew tab lists each row, so someone in two departments appears twice, once per department.
- Checked: the events suite (518 tests), and the accounts, data, meetings, slack, projection, pdfs, emails, api and members suites (one failure, `slack.tests.SlackViews.test_event_edited_message`, which fails the same way without this change); `check_migration.py` on an empty SQLite and a copy of real rows; `check_page.py` on the Edit crew page and the event page. **Not checked: MySQL** (no MariaDB on the machine it was built on), and the suggestions and Lead box in a real browser, which `check_page.py` doesn't click.
- **Then CR22 and CR23.** `crew.may_be_chief` (Active, Alumni or Officer) refuses anyone else as a chief, with no override: the Edit crew form, choosing who gets a wanted row (someone who can't is marked and not offered), and copies, which leave such a chief's row wanted. `crew.assignment_cautions` and `crew.suggested_role` are gone; a typed role matching a suggestion still fills in an empty department. Migration 0063 drops `Position.note`, `Position.override_reason` and `CrewRole.required_training`, and every page, email and the crew sheet stopped showing the note. A stagehand's sign-up note and the note on asking for a wanted row stay.
- **Then CR24.** Named crew became assigned crew everywhere: labels, docs, `Position.ASSIGNED`, and the stored tier, renamed by migrations 0064 and 0065.
- **Then CR25.** The I'm coming page asks how long they can stay, with time boxes only for the choice that needs them (`static/js/signup-times.js`); migration 0066 adds the two times. They show on the Crew tab, in My calls ("Be there at", "leaving at") and as the calendar entry's start and end.
- **Then CR26.** The crew role suggestions are gone: the model, its admin, the page's list of suggestions and the script that filled it. 0074 is the rows half, putting the seeded roles back on a rollback, and 0075 drops the table, split for MySQL.
