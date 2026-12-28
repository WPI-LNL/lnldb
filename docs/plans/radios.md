# LNL radios: checkout from the charger, and a Radios tab

Asked 2026-12-20. Status: **Phases 1 to 3 done (c12817ba, d364ee75, d2d5c054, 85dd3d14); Phase 4 built. Done, reviewed by the maintainer 2026-12-28.**

## Goal

LNL's own radios that are marked for it can be checked out of the multi unit charger (MUC) and back, with the charger checked each time, as key rings are in the lockbox. The Repeater Manager looks after the radios and sees them at a glance on Home. The MDC tab becomes Radios, with the radio IDs and the checkout as its two views.

Asked next, 2026-12-21: the paper repeater forms move online. New members agree to the LNL Repeater Guidelines (on the wiki, `https://wiki.lnl.wpi.edu/policies/radios`) as an onboarding step, the agreement is stored with the person, and the Repeater Manager sees who hasn't agreed and who agreed but has no MDC. Members add their own radios themselves (manufacturer, model, serial, whether they need help programming it), which the Repeater Manager approves, and can retire them or transfer them to another member, with a note on any of it.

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

| R10 | **The agreement is stored with the person**: agreed (with the date), agreed on paper, not now, or not asked. One agreement, never asked again when the guidelines change; the Repeater Manager can change it on the person's profile. | 2026-12-21 |
| R11 | **Members who already have an MDC count as agreed on paper.** Nobody already here is asked. | 2026-12-21 |
| R12 | **The onboarding step can be skipped** ("Not now"). Someone can agree later on the agreement page, linked from Checkout and (Phase 4) from adding a radio. | 2026-12-21 |
| R13 | **Checking out an LNL radio, or being handed one, needs the agreement** as well as being Active, an officer or an alum. | 2026-12-21 |
| R14 | **One list of radios.** Every radio has a manufacturer, model and serial; one with no owner is LNL's and sends its own MDC, a member's sends its owner's. LNL's radios stay as they are. (Phase 4) | 2026-12-21 |
| R15 | **Members add their radios themselves, and the Repeater Manager approves each.** An owner retires their own radio at once; a transfer to another member waits for the Repeater Manager, since the radio is reprogrammed with the new owner's MDC. Any of these takes a note. (Phase 4) | 2026-12-21 |
| R16 | **The owner is told** when their radio or transfer is approved or turned down, by their notification preferences. (Phase 4) | 2026-12-21 |
| R17 | **Anyone in LNL still "Not asked" is prompted on Home at every visit** until they agree or choose Not now. This changes R11 and R12 for people already here with no MDC, and for new members who leave onboarding early. | 2026-12-21 |

Decided while building:

- **A radio with a log, or one that's out, can't be removed** on the Edit radios page; untick *Can be checked out* instead, so the log keeps what happened to it.
- **The Home box is a tally**, four counts each linking to its view, in the side column: radios out, missing from the charger, radio IDs two share, and members with no radio ID. Like the other count sections, it uses the shared tally piece. It also needs `accounts.edit_mdc`, as every Home section needs its page's permission.
- **The Radios box became a Repeater Manager block at the top of Home**, like an officer's, at the maintainer's ask after Phase 4: Home sections got *Role groups* (data 0030), a section's block headed with the group's name, and data 0031 moved the Radios section there. This changes R8's side column placement.
- **The group tie is its own migration** (`data` 0029, after 0028 adds the key), since MySQL can't roll back a migration that changes both a table and rows.
- **A missing radio is told once**: only the first check that finds it missing sends, so a loaner lost for weeks doesn't send a message at every checkout. The ways are the *News about events you crew* choice (`events.tell.tell_always`, as the lockbox and card access do), and email when someone ticked neither; Preferences has no row of its own for radios.
- **One check can move an MDC between radios, or swap two**: Edit radios compares the radios as the table will be saved, and frees the changing MDCs before saving.
- **Members' radios are rows of `Radio` with an owner**, and `Radio.objects.lnl()` keeps everything that means LNL's radios (the MDC page and files, Edit radios, Checkout) to the rest. A member's radio has no MDC, so the MDC column became nullable; rolling back migration 0031 fails once one is saved.
- **Adding a radio records the agreement** for someone who hadn't given it, since its acknowledgment is the paper form's, which includes the guidelines.
- **Retiring needs no approval and is the owner's**; a radio waiting for approval can be retired too, which withdraws it. Turned down and retired radios stay on My radios, grayed, with their history.
- **The decision page shows the owner's MDC, or that they have none yet**, so the Repeater Manager knows whether to give one first.
- **The code stays in `accounts`** with `Radio` (`accounts/radios.py`, like `access/lockbox.py`), and the Radios tab stays in People where MDC was.

## Phases

1. **Checkout and the Radios tab.** `Radio.checkout`, `holder` and `since`; `RadioMove` (the log) and `accounts.use_radio` (migration 0027, with the grants and the Repeater Manager group, and `fixtures/groups.json`); `accounts/radios.py`; the Checkout view with its log; the tab renamed with its two views; tests, the accounts reference and help.
2. **The Repeater Manager's Home box**: radios out (who and since when), missing at the last charger check, radio IDs two share, and members with no radio ID, with a Home section limited to the group (seeded by a migration).

3. **The repeater agreement.** The agreement fields on `User` (migration, then a data migration marking MDC holders as agreed on paper), the onboarding step, the agreement page, the Repeater Manager's field on the profile, checkout needing it, and on Home and Radio IDs: who hasn't agreed and who agreed with no MDC.
4. **Members' radios.** Owner, manufacturer, model, serial and status on `Radio`; a log of requests, approvals, retirements and transfers with notes; a *My radios* page to add, retire and transfer; the Repeater Manager's queue to approve or turn down; the owner and the Repeater Manager told; counts on Home. The MDC files and Checkout keep to LNL's radios.

## Progress

- 2026-12-20: plan written with the maintainer's answers (R1, R3 to R5, R7, R8 asked; R2 and R6 from the request). Phase 1 built and committed (c12817ba).
- 2026-12-20: Phase 2 built: the Radios section on Home (`events/home.py`), its key (`data` 0028) and its tie to the group (`data` 0029). `accounts.views.members_without_mdc` is shared by Radio IDs and Home.
- 2026-12-20: asked after review: MDCs can move between radios in one save, and the Repeater Manager group is told of newly missing radios (R9).
- 2026-12-21: the Radios box moved to a Repeater Manager block at the top of Home (role groups on Home sections, data 0030 and 0031).
- 2026-12-21: Phase 4 built: owners, details, status and a transfer waiting on `Radio`, and `RadioChange` (accounts 0031); *My radios* with Add, Retire and Transfer; the Repeater Manager's *Requests* with Approve and Turn down; the Repeater Manager and owners told; the count on Home.
- 2026-12-21: Phase 3 built: `User.repeater_agreement` and `repeater_agreed_on` (accounts 0029, then 0030 marking MDC holders agreed on paper), the onboarding step, the agreement page, the profile field for `edit_mdc`, checkout and hand-offs needing it, and the two lists on Radio IDs and Home. The guidelines' address is the `REPEATER_GUIDELINES_URL` setting. The agreement's wording drops the paper form's email address (the wiki link replaces it) and its "information provided above" line, which returns with Phase 4's radio form.
