# Trainings cleanup

Branch: `trainings-cleanup` (worktree `.claude/worktrees/trainings-cleanup`, from `claudes-plan` at 0e4ef4e). Started 2026-12-09. Status: **done**, commits f252d43, 72d0e73 and 6f03cb87, merged into `claudes-plan`.

## What was asked
Trainings are "scuffed": clean them up. Two examples given: expiring one person's training must not expire everyone else trained in the same session, and records must be editable in the site itself instead of in the Django admin.

## What was wrong (2026-12-09)
- **Expiry lives on the session.** `Training.expiration_date` is the only expiry, so the people trained together all expire together; there is no way to expire, or extend, one person.
- **Nothing can be edited after it is recorded** except a person's notes, and those only while the session hasn't expired. The type, date, trainer, expiry and who attended need the admin. There is no page for a session at all.
- **Revoke is permanent and takes no reason**, against "hard to get wrong, never impossible".
- **A hardcoded vocabulary:** the CPD authorization page finds the rigging-trained by `training_type__name__contains="Batten"`.
- **Code:** the two list views are copies of each other with a hard-to-follow "which record counts" loop and a query per person per type; the models are not registered with django-reversion, so there is no history; the self-training message says "his/herself"; the help page describes buttons that no longer exist.

## Decisions (user, 2026-12-09)
- **Expiry is per person.** `Trainee` gets its own `expiration_date`; a data migration copies the session's date onto every person in it. The session's date stays only as the default filled in for people recorded or added to it. Each person's own date is the one that counts everywhere (valid, expired, lists, authorization).
- **Revoke asks for a reason, and can be undone.** The reason is recorded. A deliberate Restore, with its own confirmation and reason, undoes it.
- **Above-stage authorization is a flag on the training type** (`TrainingType.authorizes_above_stage`, editable in the admin), not a name match. A data migration turns it on for any type whose name contains "Batten", which is exactly today's behaviour.
- **Full in-app editing:** a page for each session (edit type, date, trainer, notes and default expiry; add and remove people; delete a mistaken entry) and a per-person edit (expiry, notes, Expire now, revoke and restore) reached from the profile and from the session page. The admin is no longer needed for day-to-day work.

## Claude's calls (change any at review)
- **The session's expiry is kept as a column** (`Training.expiration_date`, relabelled "Default expiry") rather than dropped, so the migration is additive and rolls back cleanly.
- **Restore keeps a trail in the record itself:** revoking fills `revoked_by`, `revoked_on` and `revoked_reason`; restoring clears them and appends one line to the person's notes ("Revoked <date> by <name>: <reason>. Restored <date> by <name>: <reason>."), so the history is visible on the page and not only in reversion.
- **"Expire now"** sets the person's expiry to yesterday, so the record reads Expired straight away. It is separate from revoke: expiry is routine (lapsed, retraining due), revoke is for a safety problem.
- **Which record counts** when someone has several of one type: a valid one beats an invalid one; among valid ones, no expiry beats the latest expiry; among invalid ones, the most recent session. Same as today's loop, written once as `Trainee.objects.current_for(...)`-style code shared by every page.
- **The trainer check** (trainer must have held the training on the day) stays a hard rule for recording, but gains a "Record anyway" checkbox for the unusual case (first session of a new type, a trainer from outside whose record isn't in the database).

## Phases (one at a time, stop for review after each)
1. **Models, migrations and logic.** `Trainee.expiration_date`, `Trainee.revoked_reason`, `TrainingType.authorizes_above_stage`; schema migration 0006 and data migration 0007 (copy expiries, set the flag), both reversible. `is_valid`, `was_valid_on` and `is_expired` read the person's date. One shared "current standing" function replaces both list loops; the authorization page uses the flag. All three models registered with reversion. Recording a session copies its expiry onto each person. The profile shows the person's own expiry. Admin: the person inline shows expiry and reason; the type shows the flag. Tests for all of it.
2. **Editing in the site.** A list of sessions; a session page (details, people with their standing, edit, add and remove people, delete); a per-person edit (expiry, notes, Expire now); revoke with a reason and Restore; the profile's training cards link to both. Menu entries in `data/navigation.py` with the pages' own permissions. Trainer check overridable.
3. **Lists and docs.** The two matrix pages become one view with an Active-only filter, few queries, and the expiry date in each cell; profile cards ordered by type. `docs/help/training/training-records.rst` rewritten for the new pages; `docs/reference/members.rst` gets a short "how trainings work" section.

## Boundaries
Projection (PIT) training is a separate system and is not touched. No change to who can see or record trainings (existing permissions kept; Restore uses `revoke_training`). No real member data in tests, docs or screenshots.

## Progress
- 2026-12-09: survey done, decisions taken, plan written, worktree and branch created.
- 2026-12-09, phase 1 built (not committed):
  - `members/models.py`: `Trainee.expiration_date` (the one that counts), `Trainee.revoked_reason`, `TrainingType.authorizes_above_stage`; `Training.expiration_date` relabelled "Default expiry". `Training.is_expired` removed; `Trainee.is_expired`, `is_valid` and `was_valid_on` read the person's own date (`was_valid_on` no longer crashes on a revoked record with no revoked date). `standing_key` and `current_standing` decide which record counts. All three models registered with reversion (`Training` follows its trainees).
  - Migrations 0006 (schema) and 0007 (copy each session's expiry onto its people; flag types named like "Batten"; backward puts a date shared by everyone in a session back onto the session). Checked forward, back and forward again on a SQLite copy and on MariaDB 10.5 with a copy of production data: 520 people all got their session's date, one type flagged, a whole-session change survives rollback.
  - Views: both lists share `_training_table` (8 queries instead of one per person per type); recording copies the expiry onto each person; the authorization page uses the flag and lists each person once. Notes still can't be edited on an expired record (phase 2 replaces that page).
  - Profile cards show the person's own expiry and the revoke reason; admin shows the new fields; the self-training message no longer says "his/herself".
  - Tests: expiry per person, expiry copied on record, which record counts, authorization by flag (members: 10 tests pass). `docs/reference/members.rst` has a "How trainings work" section.
- 2026-12-09: phase 1 committed as f252d43 at the user's request; phase 2 started.
- 2026-12-09, phase 2 built (not committed):
  - Pages: Sessions list (`training_sessions.html`, newest first, find box, people count), session page (`training_session.html`: facts, people with standing, expiry, notes and actions), delete confirmation; edit session, add people, edit one person, revoke and restore through `form_crispy.html`. Menu: "Sessions" view on the Training tab.
  - Permissions: Django's own, as the pages check them: `change_training` (edit session, add or remove people), `delete_training`, `change_trainee` (one person's expiry, Expire now), `edit_trainee_notes` (notes, now editable on expired records too), `revoke_training` (revoke and restore). Officers get the three new ones in `fixtures/groups.json` and through migration 0008 (production's Officer group turned out to hold them already; checked on the MariaDB copy).
  - Forms: `TrainerCheckMixin` shows "Record anyway" only after the trainer check fails, on both Record and Edit; editing a session's default expiry can pass it on to the people who still had the old one (people changed on their own keep theirs); adding people refuses the trainer and anyone already in the session.
  - Restore writes "Revoked <date> by <name>: <reason>. Restored <date> by <name>: <reason>." into the person's notes and clears the revoked fields.
  - Profile cards link to the session and use the same standing tag and action buttons as the session page (`partials/_training_standing.html`, `partials/_trainee_actions.html`); actions return to the page they came from (`next`, same-site only).
  - `Training.__str__` uses the site's date format ("Lift Training on Sep 4, 2019"). The sessions list orders explicitly, because an aggregate query drops `Meta.ordering` (found in the screenshot check; test added).
  - Checked: members tests 19 pass, members + data + accounts only the known Windows failure; every new page 200 on the database copy in 6 to 12 queries; session page and edit form screenshotted light and dark.
  - Left for phase 3: the help page still describes the old flow (revoke "cannot be undone"); the profile page runs about 90 queries for someone with many trainings.
- 2026-12-09: phase 2 committed as 72d0e73 at the user's request; phase 3 started.
- 2026-12-09, phase 3 built, committed at the user's request:
  - One list view (`training_list`, `traininglist.html`) with `?who=active` (default) or `?who=all`; the menu's "Active members" and "Everyone trained" are query views of it, and `/listall/` redirects. The two old templates are deleted. Each cell shows the standing tag, the person's own expiry ("to …" or "ended …") and links to the session; no record is a grey dash; the header counts the people. 8 queries for either view (a hover title briefly made it one query per cell; `select_related('training__training_type')` fixed it).
  - Profile: the accounts view hands over the person's trainings ordered by type, newest first, with everything the cards read already loaded. The profile's remaining query count is the crew-chief report check in `accounts/views.py`, not trainings; left alone.
  - `docs/help/training/training-records.rst` rewritten: how records work (per-person expiry, valid/expired/revoked, which record counts), the views, recording (Record anyway), changing a session, and one person's Edit, Expire now, Revoke and Restore with the permission each needs.
  - Checked: members + data + accounts only the known Windows failure; the merged list screenshotted on the database copy.
  - Not done, could be next: the CPD authorization page still runs about 70 queries (group look-ups per person in its template), and its wording is unchanged.
- 2026-12-15: the menu's "Active members" and "Everyone trained" became one entry, "Who is trained", with a switch above the table (Active members / Everyone trained, each with its count) that keeps `?who=active` and `?who=all`.
