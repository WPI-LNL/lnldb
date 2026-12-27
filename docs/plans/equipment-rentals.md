# Renting LNL's equipment out

Status: done. All three phases built 2026-12-16 and reviewed: phase 1 in da2bdfd7, phases 2 and 3 in 2b3a5aa9, on `events-overhaul`.

## Goal

A few times a year LNL rents its own gear to another organization. Today such an event is the *Rental* kind, which is
priced like a show: services, extras and the services page, none of which fit. Make a rental work for just that: no
services, and a quote made item by item from the gear that goes out, priced from the club's rental spreadsheet (which
works a rental price out from what each item cost to buy). The gear list on the event is also what is checked out and
back in.

Not this: *sub-rentals*, the gear LNL hires in from a rental house for its own shows (the `Rental` model, the Billing
tab's *Edit rentals*). They stay as they are, except for their name on screen (R7). The events overhaul plan's line
"Sub-rentals matter most here" for the Rental kind was wrong: sub-rentals are for shows that need more than LNL owns.

## Decisions

| # | Decision | Date |
|---|---|---|
| R1 | A new box on `EventKind`, *priced item by item from its gear list* (name decided in phase 1), ticked by a migration on the seeded Rental kind. Code reads the box, never the kind's name. A kind with it has no services: no services page, no Services tab, and New goes on to the gear list instead of the services page. | 2026-12-16 |
| R2 | One list. The gear for a rental is the event's pull list (`PullItem`): what is quoted is what is pulled, so the quote and the pull sheet can't disagree. On a kind with the R1 box the pull list's lines carry a price; on any other event they don't, and the pull list works as it does now. | 2026-12-16 |
| R3 | Pricing is generic: a priced line has a unit price, what the price is per, and how many of those it is charged for. `per` is week, day or the whole rental; the spreadsheet's prices are per week, so week is the default. The number of periods is filled in from the event's dates (whole weeks, rounded up) and can be changed on the line. The line's total is quantity x periods x unit price. `per` is a fixed list in code, like the statuses, because the arithmetic depends on it. | 2026-12-16 |
| R4 | Prices are typed on each line for now, copied from the spreadsheet. Later, either a rental price list in the admin (rentable items with prices, imported from the spreadsheet) that fills in the price as an item is picked, or prices worked out from Snipe-IT's purchase costs with the spreadsheet's formula (`inventory/api.py` is kept for this). R3's fields are chosen so either can fill them without a change to the lines. | 2026-12-16 |
| R5 | A rental's bill is its gear and, sometimes, one-off charges. Gear lines take no discounts, fees or rental fee, and the price list doesn't touch them. An SGA-funded event doesn't pay for them, as it doesn't pay for LNL's services (changed on review: first planned as still paying). | 2026-12-16 |
| R6 | Checking out ticks *Out* on each line (today's *Pulled*), and checking in ticks a second box, *Back*, rather than unticking *Out*. Unticking would lose what went out, which is what matters when something comes back damaged or not at all. The event page then shows what is still out. | 2026-12-16 |
| R7 | On screen, the gear LNL hires in is called *sub-rentals* (the Billing tab's button, its page, the price breakdown, quotes and bills), so "rental" only means LNL's gear going out. The `Rental` model keeps its name. | 2026-12-16 |
| R8 | Setting a line's price takes `adjust_event_charges` on the event, as every charge does. Whoever may edit the pull list today still adds and ticks lines; on a priced line they see the price but can't change it, or the quantity, or remove the line (2026-12-21). Once the rental is confirmed, moving its dates takes `adjust_event_charges` too, since R3 makes them the price. A closed event refuses, as every edit does. | 2026-12-16 |
| R9 | A rental has no crew chiefs. The Rental kind is seeded with no crew wanted and no report owed, and stays that way; phase 1 checks that nothing on a rental's page asks for a chief. | 2026-12-16 |
| R11 | A rental's page has only Detail, Schedule, Gear, Billing and History: no Crew, Reports, Resources (files) or Survey tab, and no post-event survey is sent. The pull list, ticked as gear goes out, is on the Gear tab. Read from the R1 box. | 2026-12-16 |
| R12 | A kind can carry its own terms, printed under the total on its estimates, quotes and bills (`EventKind.quote_terms`, edited in the admin). The Rental kind is seeded with a line saying the renter answers for lost, stolen or damaged gear. | 2026-12-16 |
| R10 | A rental's pick-up and return are the event's start and end. Its quote, estimate and bill say so in those words, and the number of weeks (R3) comes from them. No new date fields. | 2026-12-16 |

## Phases

1. **Priced gear lines.** The R1 box (schema migration, then a rows migration ticking it on the kind whose purpose or
   seed is Rental; checked on MySQL and rolled back). `PullItem` gets the unit price, `per` and periods (R3), nullable,
   so every existing line is unpriced. The pull list page shows them on a kind with the box, with R8's permissions. The
   price: a gear total on `Event2019`, inside `cost_total` like one-offs (R5), ported to `finance/activity.py` per
   `events/CLAUDE.md`, with `events.tests.test_pricing` and `finance.tests.test_activity`; the price breakdown, quotes,
   estimates and bills list the gear lines; frozen prices are not needed (the price is typed on the line, as for
   one-offs). Read `docs/plans/events-overhaul-dependencies.md` before touching the pricing. The services page and tab
   go away on these kinds, and New goes to the pull list. Tests, the reference page, help.
2. **Out and back (R6).** *Back* on each line, ticked at check-in; the event page and the rental's
   lists show what is still out, and a returned rental with something not back says so. Tests, docs.
3. **Sub-rentals on screen (R7).** Labels only. Small, and can go first if wanted.

Later: R4's prices, read from Snipe-IT (`pricing.md`, Phase 1).

## Open questions

None. The R1 box is *Rents out LNL's gear* in the admin (migration 0090, 2026-12-16). Back on a closed rental stays
refused like any other edit (decided 2026-12-16): reopen it to tick something back.

## Progress

- 2026-12-16: sub-rentals no longer record which company they come from: `Rental.vendor` and the `Vendor` list are
  removed (events migration 0084, checked forward and back on SQLite; MySQL not run). Not part of a phase.
- 2026-12-16: **phase 1 built, waiting for review.** `EventKind.priced_by_gear` (admin name "Priced item by item", which
  answers the first open question unless changed) and `PullItem.unit_price`, `per`, `periods` (migration 0085), ticked
  on the Rental kind by name (0086); both checked forward and back on SQLite, MySQL not run. `Event2019.gear_total` is in
  `cost_total` like one-offs, ported to `finance/activity.py` (`event_price`, `Work.gear_cost`, the `pull_list`
  prefetches). The pull list page is `Gear and prices` on these kinds, with the price columns disabled without
  `adjust_event_charges`; `crew.on_crew` now lets that permission keep any pull list. The event page has a Gear tab
  instead of Services, the services page redirects to the pull list, New goes on to it, Confirm lists the gear. Price
  breakdown, quote snapshot (a *Gear* section) and the 2025 bill list the lines; the bill says Pick-up and Return.
  One change from the plan: freezing fills in an empty `periods`, so moving the dates after a quote doesn't change what
  was quoted. Copying a pull list drops prices onto a kind that isn't priced, and always empties `periods`. Tests in
  `events/tests/test_rentals.py` and `finance/tests/test_activity.py`. Not done: the old (pre-2025) bill template has no
  gear section, since every event made since the switch uses the 2025 one; the Crew and Reports tabs still show on a
  rental (R9 holds because the Rental kind has `needs_crew` and `needs_cc_report` off, so nothing asks for a chief).
- 2026-12-16: **after review of phase 1:** an SGA-funded rental doesn't pay for gear (R5 changed; model, finance's copy,
  breakdown, quote snapshot and bill). A rental's page loses its Crew, Reports, Resources and Survey tabs and gets the
  pull list on its Gear tab, and no survey goes out for one (R11). Kinds get terms on quotes and bills, seeded on Rental
  with the loss-and-damage line (R12; migrations 0087 and 0088, since 0085 and 0086 were already applied to a local
  database). The box and the terms are on the admin's Event kinds page (they were missing from its fieldsets). All four
  migrations checked forward and back on SQLite; MySQL not run.
- 2026-12-16: phase 1 and the review changes committed (da2bdfd7).
- 2026-12-16: **phase 3 built, waiting for review.** The gear LNL hires in is *sub-rentals* on screen: the Billing
  tab's button and stat, its page and messages, the price breakdown, the quote snapshot, the 2025 bill, the multi-bill
  invoice and the Billing page's SGA tag, with the fee called the *sub-rental fee*. The `Rental` model, its URLs and the
  Treasurer's own words for suppliers ("rental house", "rental invoice") are unchanged, as is the multi-bill charge
  kind "Rental" (renaming its label would need a finance migration; left for the Treasurer to decide). Renamed *Sub-rental* on 2026-12-16 (maintainer), with the add-the-fee box and the SGA-funded wording (`finance.0015`).
- 2026-12-16: **phase 2 built, waiting for review.** `PullItem.returned` (*Back*, migration 0089, checked forward and
  back on SQLite; MySQL not run). On a rental the pull list's tick is *Out* and each line has a *Back* button
  (`files.mark_pulled` takes `returned`, refused on any other kind); *Back* doesn't untick *Out*. The Gear tab shows
  what is out now, and once the end has passed a "N not back" tab flag (`progress.tab_flags`, `crew.still_out`) and a
  warning, until the event is closed. A new event list, *Gear still out* (`gear-out`), lists rentals with something out.
  The Gear and prices page has Out and Back columns. Copies start neither out nor back. The Billing tab's note says
  "gear" on a rental. Not done: ticking Back on a closed event is refused, as every edit is; reopen it first.
