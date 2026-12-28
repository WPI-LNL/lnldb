# The Django admin

**Status:** done. Every phase built 2026-12-25 and 26, and merged into `claudes-plan` on 2026-12-26. Reviewed by the maintainer 2026-12-28.

## Goal

Someone who opens `/admin/` finds the thing they came to change without knowing which app holds it, changes it in a few clicks, and can take it back. Nothing there quietly deletes history or changes a bill already sent.

## What was found

- The front page listed about 95 tables by app. Price lists were far down it, and several names meant nothing ("Hourss", "Mtg attachments").
- About a third of the lists showed one column, and more than half had no search.
- People and events were typed as id numbers, or picked from a menu of every account.
- Most lists people edit had no history to go back to.
- Officers couldn't change several things the help pages said they could.
- Deleting a fee or a discount changed the total of events already billed.

## Decisions (2026-12-25, the maintainer's)

- **A1. The front page is grouped by job,** not by app, with clearer names.
- **A2. Officers can edit everything the AVP can.** There is nothing the AVP can edit in the admin that officers can't.
- **A3. Bills and fund transfers are read-only,** with a link to the finance page, for everyone but superusers. A superuser can still repair one.
- **A4. Logs, raw rows and lists left from 2012** go in one section at the bottom, "Logs and old records": searchable, and nobody edits them there.
- **A5. Seeded data stays in the migrations for now.** Taking it out is the long-term plan before the merge, but first the fixtures have to be worked out: their format (perhaps JSON, as production's were), how they are filled, and how to keep sensitive rows apart (perhaps two or three sets by how sensitive they are). This work removes no seed. A new list still gets its seed in a migration.
- **A6. The admin controls everything.** Nothing people may want to change is written in code unless there is a very good reason, and each thing left in code has its reason in this plan.
- **A7. Officers are trusted** (2026-12-26). They can edit everything in the admin except what could break the site, which only superusers change. The AVP can edit everything officers can that is about events. What stays with superusers is under "What only superusers change".
- **A8. Club details and Event rules are for any officer** (2026-12-26).
- **A9. Key rings and radios go by permission,** whatever group someone is in (2026-12-26).

## Choices made while planning and building (open to change)

- A person with crew history can't be deleted, only deactivated. Neither can an event with crew, hours, a report, a quote or a bill, a client with events, nor anything else that would take records along (`docs/reference/events.rst`, "What the admin won't delete").
- People, events and clients are picked by typing a name.
- Records that have only their own page on the site (one-off charges, multi-bills, encumbrances, purchase orders) get no admin page.
- An event's status is only shown. It changes on the event's page, which checks the move and tells people.
- A new event added in the admin gets the same start as one made on the site (`events/making.py`). The site's own New page is still the better way in.
- Next year's price list is made from this year's with one action, and has to be ticked to be used. Making it changes no event.
- No icon beside a picker deletes what is picked. The other icons (change, add, view) stay on forms, and none show in a list.
- The `admin/doc/` link goes: nobody can use it to do anything here.
- Only `ModelAdmin` options, one `AdminSite` subclass, `site_tmpl/admin/base_site.html` with `static/css/admin.css`, and a small `pagination.html` for the site's pager. Django's admin templates are never copied.

## Phases

1. **Front page and safety net.** `lnldb/admin_site.py`: sections by job, "Everything else" for a model nobody placed. Shared pieces in `helpers/admin.py` (read-only list, one-row settings, order-and-active list, bulk action that keeps history). One test opens every list and add page and checks every model has a section. "View on site" stays on this site.
2. **Lists.** Columns, search and filters for the bare ones; order and active edited in the list; every row says what it is; bulk actions leave history.
3. **Pickers.** `autocomplete_fields` for people, events, clients, meetings and groups.
4. **Records and history.** History on prices, kinds and finance's lists, tested by counting rows after an undo. Logs read-only. Bills and fund transfers as A3. Crew in an event's form read-only with a link to its crew page. Fees and discounts can't be deleted while an event has them. The "in use" switch planned here wasn't needed: forms offer only what an event's price list has, so leaving one off the next list retires it.
5. **Prices.** The price list opens on names and prices without a menu per row; a service shows its price on each list and links there; Base cost says what it is for.
6. **Long forms.** Event, client, person and service grouped under headings, with Save at the top too, and flags no one sets hidden.
7. **Permissions.** Officer gets every permission AVP holds (data migration and `fixtures/groups.json`), a test that keeps it so, and the permission whose name was changed in code gets it in existing databases.
8. **Look and docs.** The site's colors through Django's own variables, light and dark; a plain "no" in gray; help and reference pages.

**Added 2026-12-25, for A6** (from a survey of everything still written in code):

9. **Guards.** A settings page can't be deleted. A row the site finds by its purpose, a PIT level or meeting type that a setting names, and a project with money on it can't be deleted either: the page says why, and what to do instead.
10. **Rows found by what they are for, not by their name.** Group roles (Active, Officer and the rest, with the Campus Police lists), service categories, PIT levels, LNL's own client. After this, renaming any of them changes nothing else. Every old event's total is compared before and after.
11. **Settings that need a code push today.** Two new one-row pages, *Club details* (addresses, phone, links) and *Event rules* (survey and report timing, check-in, quotes); Workday's funds as a list; notice hours on the meeting type; the graduation date on the access reason; two encumbrance limits on *Finance configuration*. Letters fill in the membership numbers by themselves.

## What stays in code, and why

| What | Why |
|---|---|
| The front page's sections and which list is in which | They name models, which only code can add. A test fails when one isn't placed |
| What each group role, category purpose and level purpose means | Code acts on them. Which row has one is set in the admin |
| The old 15% discount and the three service slots of a 2012 event | They price events billed long ago, which must not change |
| The shapes of worktags, ISD, PO and funding request numbers | Workday's and SGA's |
| Statuses, kinds of record, and the reasons an event needs no bill | Code follows each one |
| How far finance's matching looks, its tolerances and its bands | They work together, and one changed alone would spoil the suggestions. How near and how far over an encumbrance can be are settings |
| When each scheduled notice goes out | Tied to when the jobs run on the server |
| Quorum | The bylaws set it |
| The From addresses and `WEBMASTER_EMAIL` | The mail server only sends from addresses set up for it, and error mail has to go out when the database is down |
| `500.html` | It shows when nothing else works |
| WPI's and the radios' column names in imported files | Theirs, not ours. Workday's can be given other names in the admin |
| Upload sizes and sign-in limits | Safety limits |
| Menus and search words | They name pages, which only code can add |
| The site's address in Slack messages | Slack is only connected to the live site |
| The names a film not chosen yet has | Films already booked have them |


## What only superusers change

`SUPERUSERS` in `data/tests/test_admin_site.py` is this list, and a test fails when an officer can edit less than the rest or any of these.

| What | Why |
|---|---|
| Groups, group roles, superusers and officer positions | They decide who may do what. The maintainer kept officer positions here (2026-12-26); officers set someone's title on their profile |
| The site's own address (*Sites*) | A wrong one breaks the links in password emails |
| Bills, multi-bills, transfers, ledger entries, funding requests, checkpoints, closed years and books files | Their finance pages keep the figures in step, and the admin's copy is for repairs |
| Card access requests and temp ID requests | Their own pages keep them in step with what WPI was sent. The admin's copy is for repairs |
| Deleting a radio | Its log goes with it. An officer marks it retired |

## Progress

- **2026-12-25, phases 1, 7 and 9** (a1d8278c): the front page by job with a search box, settings pages, old records and logs read-only, rows the site needs kept, officers given what the AVP has.
- **2026-12-25, people, meetings, projection, access, laptops and Home** (f4f2232a; phases 2 to 6 for those apps).
- **2026-12-25, phase 10** (18549cdd, 47f9a7ff): group roles, and purposes on service categories and PIT levels.
- **2026-12-25, finance** (406d2a17; phases 2 to 5 for it, and the funds and encumbrance settings of phase 11).
- **2026-12-25, phase 11** (f97e3570): *Club details* and *Event rules*.
- **2026-12-26, events, prices, clients and places** (phases 2 to 6 for them), and plain names:
  - Every list has columns that say what a row is, a search and filters, and asks the database no more as it grows.
  - The event form has headings, and people, clients, places and groups are picked by typing. Crew are listed with a link to the crew page.
  - A price list shows every price on one page, by category. *Start next year's list from this one* copies them all. A service, extra, fee or discount shows its price on each list.
  - What events, bills and reports still use can't be deleted, and the page says what to do instead. For fees and discounts the database refuses too (events 0108, which changes nothing in the database).
  - Model names are in sentence case everywhere (accounts 0040, events 0108, finance 0028).

- **2026-12-26, who edits what** (A7 to A9; `data/0033` and `fixtures/groups.json`): officers got the lists they lacked, the AVP those about events, and the permission to add an officer position went. A new install's officers also get the analytics lists, redirects, training types and report suggestions, which only existing databases had.
- **2026-12-26, asked for by the maintainer on the preview**: *Duplicate* on most lists (it replaces *Start next year's list from this one*), *Import terms* from WPI's calendar page or a file, the side menu keeps its place, "locations" and never "places" on the admin's pages, and a line on what a group role is. Then: *Access and keys* apart from *Equipment*, a building's locations edited on its page, filters that hide, and *Event programs* beside *Event groups* (events 0109, which changes nothing in the database).
- **2026-12-26, the site's look** (asked for by the maintainer): the site's bar, pager, buttons, boxes and tables, an amber strip that says this is the admin, *Changed most* as a row of *Shortcuts*, and one light or dark choice for both.
- **2026-12-27, the bar** (4560ef0b): an *Admin* tag and its warning in the bar, in place of the strip and the site's areas.

### Before merging

- Migrations came in on this branch in accounts, access, data, emails, events, finance, meetings and projection. Migration data 0032 reads the server's own settings, so they must still hold its addresses when it runs (`deploy.md`).
