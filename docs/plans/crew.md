# Crew, revisited

Status: **plan only, nothing built.** Written 2026-12-11 from a proposal by the club's officers and the maintainer's answers. It reopens stage 1.5 (crew and check-in) and part of 2.1 (CC interest) of `events-overhaul.md`. Where the two disagree, this plan wins. A few questions are still open (see "Open questions"); settle them before Phase 1.

## Goal

Make crew on an event match how LNL talks about it: **crew chiefs**, each over one or more departments, with a lead per department; **named crew** who are expected to show up; and **stagehands** who turn up or say they're coming. Fewer ways onto an event than the overhaul built, and one place to see who was expected and who came.

## Why

The overhaul (1.5 and 2.1, built on `events-overhaul` in f0575eb and later) made every job a `Position`: one row per job, each with one `CrewRole`. A crew chief is a position whose role has `is_lead`. The maintainer's problems with it:

- **Too many ways onto an event.** Lead, named position, walk-up, "I'm coming" sign-up, and asking for an open position are five separate things.
- **No way to keep track of named crew who need to show up.** Named positions store a person, a call time and the parts of the event they're called for. But the Crew tab only lists "Checked in now" and "Never checked out". Nothing compares who was expected with who came.
- **No way to capture people who sign up to be stagehands.** "I'm coming" (`CrewSignup`) only opens once the event is Confirmed. It is a small list under the positions table, and it is never compared with who turned up.
- **Crew chiefs are hard to find.** A chief is one row among LD, A1 and the rest. The positions page sits at `/crewchief/<id>/`, but nothing on the page says "crew chief".
- **Chiefs lost their department.** Decision C10 made leads cover the whole event with no category, so nobody can tell the lighting chief from the sound chief.

## How it works today (as built)

| | Model | Who | Rights and duties |
|---|---|---|---|
| Lead | `Position`, role with `is_lead` (seeded "Crew chief") | Must be active, or a reason is given | Everything in `CrewChiefPermLogic` (`events/perms.py`): edit text, times, files, hours, charges, payer; assign positions. Owes a CC report. Gets the work order email and invite (`events/signals.py`). |
| Named position | `Position`, any other role (LD, A1, Spot op…) | Anyone | Sees the event; edits notes and files for its role's category ("My area", `events/views/crew.py`, `my_area`). Gets a short message. |
| Walk-up | none | Anyone who can see the event | Checks in and out; hours are written at check-out (`events/crew.py`). |
| Sign-up | `CrewSignup` | Anyone who can see a Confirmed event | Not binding. Shown under the positions table. |
| Interest | `PositionInterest` on an open `Position` | Members | The Open positions page and board (`events/interest.py`). |

Also tied to `Position`: `Hours.position`, `CrewAttendanceRecord.position`, positions on a Group copied onto its events (`from_group`), the daily no-lead email (`events/jobs.py`, `no_lead`), "Needs a chief" (`events/lists.py`, `needs_chief`; `events/progress.py`, `chiefs_missing`), who owes a report (`events/reports.py`), copying (`events/copying.py`), search (`data/search.py`), Slack (`slack/views.py`) and profiles (`accounts`).

Migration 0036 turned every old `EventCCInstance` into a "Crew chief" position with the old category's name as its note, so old events still show one chief per category.

## The new model

Three tiers. Each person appears once per event.

| Tier | Who | Departments | Roles | Lead | Owes a CC report | Rights |
|---|---|---|---|---|---|---|
| **Crew chief** | Active member (anyone else needs a reason) | One or more | Optional, several | A tick per department | Yes, every chief | Today's lead rights |
| **Named crew** | Anyone | One or more | Optional, several | No | No | See the event; their departments' notes and files |
| **Stagehand** | Anyone who can see the event | None (they pick at check-out, as walk-ups do today) | None | No | No | See the event |

- **Lead is per department** (decided 2026-12-11). A chief over Lighting and Sound can be the lead for Lighting only. "Lead" says who is in charge of that department on this event, nothing else. Above the chiefs is the event's LNL Contact, as today.
- **No limit on leads** (decided 2026-12-11). On saving, the page warns when a department has more than one lead, since the usual is one per department. It never refuses.
- **Every chief owes a CC report and gets chief rights** (decided 2026-12-11), lead or not, as before the overhaul. The lead tick changes neither.
- **A role belongs to a department.** LD and Spot op are Lighting, A1 and Monitors are Sound, and so on, from `CrewRole.category` in the admin. A row's roles are picked from its departments, so a role never needs its own lead tick or department. "Crew chief" stops being a role: it is the tier.
- **Wanted rows** (decided 2026-12-11). A chief or named crew row can have no person yet, shown as **Wanted** ("Wanted: crew chief, Sound"). Members can still say they're interested, from the event or the Open positions page. Giving the row to someone ends the other interest, as today.
- **Stagehands are the old "I'm coming"** (decided 2026-12-11), renamed. Signing up opens as soon as the person can see the event (Members or Public, or Involved for those who can see it), not only once it is Confirmed. Stagehands have their own list on the Crew tab, and anyone can still just turn up and check in without signing up.
- **Who came** (new). The Crew tab shows every chief, named crew member and stagehand with where they are: not here yet, checked in, done (hours filed), or didn't check in once the event's check-in window has closed. It is worked out from the check-in records and hours, not stored. Walk-ups who checked in without signing up are listed too, so the leads see everyone.

Example of the Crew tab:

> **Crew chiefs**
> Sam Rivera · Lighting (lead), Sound · LD, A1 · checked in 6:02 PM
> Wanted · Projection (lead)
>
> **Named crew**
> Jordan Lee · Sound · A2 · call 5:30 PM · not here yet
>
> **Stagehands** (3 coming)
> Priya Shah · Setup, Strike · done, 4.5 hours
> Alex Chen · didn't check in
> Riley Park (walked up) · checked in 6:40 PM

## Decisions

| # | Decision | Date |
|---|---|---|
| CR1 | Three tiers: crew chief (must be active), named crew (anyone), stagehand (anyone; the old walk-up and "I'm coming"). Open positions and interest stay only as Wanted rows of the first two. | 2026-12-11 |
| CR2 | Every crew chief owes a CC report and gets chief rights. Lead or not makes no difference to either. | 2026-12-11 |
| CR3 | Lead is per department: a tick on each department a chief covers. | 2026-12-11 |
| CR4 | No limit on leads. Saving warns when a department has more than one lead. | 2026-12-11 |
| CR5 | Chiefs and named crew can be Wanted (no person yet), and members can ask for them. | 2026-12-11 |
| CR6 | "I'm coming" becomes the stagehand sign-up, open once the person can see the event, with its own list showing who turned up. | 2026-12-11 |
| CR7 | The Crew tab shows who was expected and who came, worked out from check-ins and hours. | 2026-12-11 |

Kept from the overhaul: hours one row per person, event and category (C12); check-in on the event, by anyone who can see it (C7, V1b); typed hours marked as typed (C6); forgotten check-outs closed by the job and fixable by the person or a lead; a missing training warns (C8); a Group can hold crew that its events copy (G5); one person can't be in two places at once, warned (C2). Replaced: C3 and C10 (by CR1 to CR4), and C4 stays (exec and the event's chiefs fill crew).

## Open questions

| # | Question | Recommendation |
|---|---|---|
| CQ1 | **Row shape.** One row per person per event, with a small table of the departments it covers and a lead tick on each; or one row per person, event and department, grouped by person on the page. | One row per person, with a department table. Call time, roles, notes and the "who came" state belong to the person, not to each department, so one row keeps them in one place. "Who leads Sound?" is still a single query on the department table. |
| CQ2 | **Read of CR4.** The maintainer said "no limit but warn if it's one per department upon saving the change". This plan reads it as: warn when a department has more than one lead. Should it also warn when a booked department (the event has services in it) has no lead? | Warn for both: more than one lead, and a booked department with no lead. Both are warnings that can be saved past. |
| CQ3 | **Must a chief have a department?** The old `EventCCInstance` required one. | Yes, at least one. A chief with no department is the LNL Contact's job. |
| CQ4 | **The daily no-lead email.** Today it lists confirmed events in the next week with no lead at all. | List events where a booked department has no lead, by department ("Spring Concert: no Sound lead"). Projection-only events still go to the Head Projectionist. |
| CQ5 | **Old chiefs.** Migrated chiefs carry their old category as the note. | Each becomes a chief over that category, ticked as its lead, since the old rule was one chief per category. Old events then show leads by department. |
| CQ6 | **Where it is built.** `events-overhaul` hasn't merged, so production has never run 0035. | Build it on `events-overhaul` before it merges, so production goes straight from `EventCCInstance` to the new model and never sees `Position`. Its migrations are still new ones: 0035 onward are committed and are never edited. |
| CQ7 | **Named crew notices.** Today a named position gets a short message, and a lead gets the work order email and invite. | Named crew get the work order and invite too, since they are expected to show up, by their preference. |
| CQ8 | **Didn't check in.** Should a chief be able to mark a no-show as excused, or is the computed state enough? | Computed only, for now. Add an excuse later if the Hall of Shame or activation ever reads it. |

## Data model (proposal, for review with CQ1)

- `CrewMember`: `event` or `group` (one of the two, as `Position` today), `tier` (chief or named, fixed in code like statuses, since the permissions and reports depend on exactly these), `person` (empty while Wanted), `roles` (many `CrewRole`), `note`, `call_time`, `occurrences`, `override_reason`, `from_group`.
- `CrewArea`: `member`, `category`, `is_lead`. Unique on member and category.
- `CrewRole` loses `is_lead` and `requires_active`; those belong to the tier now. The seeded "Crew chief" role is retired (`active` off), not deleted, so a rollback has it.
- `CrewSignup` stays as the stagehand sign-up (its name in code can stay). `PositionInterest` points at a `CrewMember`.
- `Hours.position` and `CrewAttendanceRecord.position` point at a `CrewMember`.

Everything that reads the tier or the lead tick asks the model, never a role's name: `event.chiefs`, `event.leads_of(category)`, `crew.chief_of(user, event)`.

## Migration from today's rows

New migrations only. 0035 and later are committed (f0575eb and after) and are never edited.

1. Make one `CrewMember` per event (or group) and person from their `Position` rows: chief if any of their positions had a lead role, otherwise named. Each open position becomes its own Wanted row.
2. Departments: a role's category for named roles; for migrated old chiefs, the category named in the note (CQ5); for a lead position with neither, the event's first service category, as the old sync rule did.
3. Point `Hours`, `CrewAttendanceRecord` and `PositionInterest` at the new rows, and keep `from_group` links.
4. Drop `Position` in a later migration, once every reader has moved.
5. Rolling back makes one `Position` per row and role (a chief with no role gets "Crew chief"). Departments with no role are lost on the way back; the rehearsal counts them.

Rehearse with `tools/checks/check_migration.py` (SQLite, a copy of real rows, MySQL), forward and back, and write the counts here.

## What else changes

- **Permissions** (`events/perms.py`): the chief rules read the chief tier instead of `role__is_lead`. Named crew get their departments' notes and files, read from `CrewArea` instead of the role.
- **Reports and the Hall of Shame** (`events/reports.py`, `accounts`): every chief owes a report, as today's leads do.
- **"Needs a chief"** (`events/lists.py`, `events/progress.py`): an event with no chief, a Wanted chief, or (with CQ2) a booked department with no lead.
- **Check-out** (`events/crew.py`, `categories_on`, `suggested_split`): the split offers the person's departments; stagehands pick, as walk-ups do.
- **Notices** (`events/signals.py`, `events/tell.py`): chiefs as today; named crew per CQ7; Cancel and Reopen still tell everyone on the crew and the stagehands.
- **Pages:** the Crew tab (three lists and who came), an "Edit crew" page replacing "Edit positions" (with the URL and name changed from `chiefs`), the Open positions page and board listing Wanted rows, a Group's crew, "My calls".
- **Copying** (`events/copying.py`): rows copied as Wanted or with their people, as positions are today.
- **Docs:** `docs/reference/events.rst`, `docs/help/events/` (including `whats-new.rst`), `events/CLAUDE.md` (the `Position` rule), and `events-overhaul.md` stage 1.5.

## Phases

1. **Model and migration.** `CrewMember` and `CrewArea`, the data moved, every reader in Python moved off `Position` (permissions, reports, lists, jobs, check-out, copying, search, Slack, profiles). Pages keep working with the least change. Rehearsed both ways.
2. **Pages.** The Crew tab with chiefs, named crew, stagehands and who came; the Edit crew page with departments, lead ticks, roles and the save warnings (CR4, CQ2); the Group's crew page.
3. **Stagehands and Wanted.** Sign-up opens with visibility (CR6); the Open positions page and board list Wanted rows; the no-lead email by department (CQ4); notices (CQ7).
4. **Clean-up.** Drop `Position`, retire the "Crew chief" role and the role flags that moved to the tier, and update the docs and help pages.

Each phase stops for the maintainer's review.

## Progress

- 2026-12-11: plan written from the officers' proposal and the maintainer's answers (CR1 to CR7). Open: CQ1 to CQ8. Nothing built.
