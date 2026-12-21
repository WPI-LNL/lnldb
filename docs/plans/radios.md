# LNL radios: checkout from the charger, and a Radios tab

Asked 2026-12-20. Status: **Phase 1 in c12817ba; Phase 2 built, waiting for review.**

## Goal

LNL's own radios that are marked for it can be checked out of the multi unit charger (MUC) and back, with the charger checked each time, as key rings are in the lockbox. The Repeater Manager looks after the radios and sees them at a glance on Home. The MDC tab becomes Radios, with the radio IDs and the checkout as its two views.

## What exists

- `accounts.models.Radio`: a radio LNL owns that isn't any one member's, with its name, MDC (the ID it sends) and notes. Edited on the *LNL radios* page (`accounts.views.radios`) with `accounts.edit_mdc`, listed on the MDC page and in both radio files after the members.
- The lockbox (`access/lockbox.py`, `docs/plans/access.md` A11): key rings checked out, in or handed off, each check out and check in ticking the rings in the box, with a log nobody can edit.
- *Repeater Manager* is a group on production, made in the admin, with `accounts.edit_mdc`, `view_member`, `add_user` and `change_user`. No migration or fixture makes it.
- Home sections can already be limited to groups (`HomeSection.groups`); role sections are tied to officer positions (`home-by-role.md`, H8).

## Decisions

| # | Decision | Date |
|---|---|---|
| R1 | **Who may check a radio out: Active members, officers and alumni**, as with key rings, and a radio is only handed off to one of them. A new permission, `accounts.use_radio`, granted to those groups and to Repeater Manager. | 2026-12-20 |
| R2 | **Only radios ticked *Can be checked out* can be.** The others stay on the Radio IDs view and in the radio files as now. | 2026-12-20 |
| R3 | **No owners, no reminders, no emails.** A radio has no owner to tell, and nothing happens however long it's out. A radio not ticked at a charger check shows *Missing* on the Checkout view, and in Phase 2 on the Repeater Manager's Home box, until a later check ticks it. | 2026-12-20 |
| R4 | **The charger check ticks LNL's radios only**: the ones that can be checked out and should be in the charger. Nothing else is recorded. | 2026-12-20 |
| R5 | **Check out, check in and hand off**, as with key rings. A hand-off happens away from the charger, so it checks nothing. The log can't be edited. | 2026-12-20 |
| R6 | **The Repeater Manager edits the radios** (`accounts.edit_mdc`, which the group has). A migration makes the group if a database has none and gives it `edit_mdc`, `view_member` and `use_radio`. | 2026-12-20 |
| R7 | **MDC becomes Radios**, with two views: *Radio IDs* (the MDC page as it is) and *Checkout*. Adding and editing radios is an *Edit radios* button on Checkout (the existing page), with a *Can be checked out* box on each radio. | 2026-12-20 |
| R8 | **The Repeater Manager's Radios box on Home** is a Home section limited to the Repeater Manager group (Phase 2). | 2026-12-20 |
| R9 | **The Repeater Manager group is told of radios missing from the charger**, each in the ways they chose in Preferences, as the lockbox tells exec. This changes R3 for missing radios only: moves and time out still send nothing. | 2026-12-20 |

Decided while building:

- **A radio with a log, or one that's out, can't be removed** on the Edit radios page; untick *Can be checked out* instead, so the log keeps what happened to it.
- **The Home box is a tally**, four counts each linking to its view, in the side column: radios out, missing from the charger, radio IDs two share, and members with no radio ID. Like the other count sections, it uses the shared tally piece. It also needs `accounts.edit_mdc`, as every Home section needs its page's permission.
- **The group tie is its own migration** (`data` 0029, after 0028 adds the key), since MySQL can't roll back a migration that changes both a table and rows.
- **A missing radio is told once**: only the first check that finds it missing sends, so a loaner lost for weeks doesn't send a message at every checkout. The ways are the *News about events you crew* choice (`events.tell.tell_always`, as the lockbox and card access do), and email when someone ticked neither; Preferences has no row of its own for radios.
- **One check can move an MDC between radios, or swap two**: Edit radios compares the radios as the table will be saved, and frees the changing MDCs before saving.
- **The code stays in `accounts`** with `Radio` (`accounts/radios.py`, like `access/lockbox.py`), and the Radios tab stays in People where MDC was.

## Phases

1. **Checkout and the Radios tab.** `Radio.checkout`, `holder` and `since`; `RadioMove` (the log) and `accounts.use_radio` (migration 0027, with the grants and the Repeater Manager group, and `fixtures/groups.json`); `accounts/radios.py`; the Checkout view with its log; the tab renamed with its two views; tests, the accounts reference and help.
2. **The Repeater Manager's Home box**: radios out (who and since when), missing at the last charger check, radio IDs two share, and members with no radio ID, with a Home section limited to the group (seeded by a migration).

## Progress

- 2026-12-20: plan written with the maintainer's answers (R1, R3 to R5, R7, R8 asked; R2 and R6 from the request). Phase 1 built and committed (c12817ba).
- 2026-12-20: Phase 2 built: the Radios section on Home (`events/home.py`), its key (`data` 0028) and its tie to the group (`data` 0029). `accounts.views.members_without_mdc` is shared by Radio IDs and Home.
- 2026-12-20: asked after review: MDCs can move between radios in one save, and the Repeater Manager group is told of newly missing radios (R9).
