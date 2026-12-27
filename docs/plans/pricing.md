# Pricing, wear and depreciation

Status: on hold. The maintainer is going over it with the other developers. Nothing is built.

## Goal

The 2024-25 price review worked every service's price out from the gear it wears out, checked the new prices on a real year of events, and checked the year's total against what LNL has to spend. All of it was in spreadsheets, done once. Put that method in the site, where it can be done again each year, with no spreadsheet needed for the rental price list, and add the charts it was meant to answer. Finance starts keeping depreciation, so a profit and loss and a balance sheet add up. And there is one rule for what is Finance's and what is Analytics'.

No real price, gear value or quote is in this file, a test or a commit message. They are loaded from a file git ignores.

## Decisions

| # | Decision | Date |
|---|---|---|
| P1 | **Finance or Analytics goes by who it is for.** Finance has what the Treasurer needs to do the books: the ledger, the queue, bills, balances, funding, assets, and the statements made from them. Analytics has what exec uses to decide, money trends included. Changes D6 and D18 of `event-analytics.md`. | 2026-12-27 |
| P2 | **Analytics may show yearly totals of the ledger,** which follows from P1. Finance's own functions work them out, never analytics. A chart of them shows only to someone with `finance.view_subledger`, and analytics never lists a ledger line. Replaces "never the ledger". | 2026-12-27 |
| P3 | **The rental price list is kept in the site,** as gear items edited in the admin. It is a price table, not an inventory: no serial numbers, places or check-out. It is in `events`, beside the price lists, so events, finance and analytics can all read it. | 2026-12-27 |
| P4 | **Nothing is hardcoded.** Gear, pull lists, rules, targets, quotes, lives and bands are rows edited in the admin. The spreadsheets' figures come from a load command, which never overwrites what somebody changed since. | 2026-12-27 |
| P5 | **Wear is shown both ways,** with a menu: the weekly rate for each event, or a seventh of it for each day. | 2026-12-27 |
| P6 | **What if re-prices old events too.** An admin list says what each old service became, by building where that matters. Where no rule can say (the old *Large Speakers*), a person picks for each event. What still has to be picked is in the deploy notes. | 2026-12-27 |
| P7 | **Depreciation is straight-line, by month,** on assets made from *Equipment - Capital* entries, and on older gear typed in with its cost and date. | 2026-12-27 |
| P8 | **Finance's new statements are** a profit and loss, a balance sheet and an asset schedule. The cash reports stay as they are. | 2026-12-27 |
| P9 | **As many charts as are useful, most of them folded.** A folded chart is a title until it is opened, and isn't worked out until then. | 2026-12-27 |
| P10 | **After each phase the maintainer's local database** is backed up, migrated and loaded. | 2026-12-27 |

Three kinds of figure are never added together: what the work was worth (its price), what was billed or paid, and what it wore out.

## What moves (P1)

- **Finance's dashboard loses** *Service mix*, *Clients by type* (with new and returning clients) and *Revenue by client*. They become charts by year on Analytics' *Money* tab. What the Treasurer works from stays: money in and out, spending by category, revenue by source, event billing kept, projects, funds, owed, events at a loss, and funding burndown.
- **Analytics keeps** its *Money* tab's name and the *Billed* columns of *Student organizations and departments*.
- Each side links to the other where the same subject goes on.
- The rule goes in the root `CLAUDE.md`, both areas' own, `PRODUCT.md`, both reference pages and `maintainer-answers.md`.

## Phases

One commit each on `claudes-plan`, with its tests, reference pages, help, migrations checked both ways and pages looked at.

1. **The rental price list.** `GearItem`: name, model, category, replacement value, weekly percent, a typed weekly price for the odd one, the kit it is part of, life in years, a vendor's weekly rate, the day the value was checked, whether it is offered. Admin list that edits in place, with search, filters and a CSV download. On a rental's *Gear and prices* page an item can be picked, which fills in its weekly price; what is typed still wins, and a line keeps its price when the list changes. The load command, with `--dry-run` and a list of what it couldn't match.
2. **Price lists by year.** A price list gets a fiscal year, a note, and *only for history* (never offered to an event), so the lists from before FY26 can be kept for comparing. *Make next year's list* in the admin: type a percent and where it is from, see old, new and the change for every price, then save. It isn't used until ticked. Typical pull lists: one or more for each service or extra, each of gear items or a typed weekly figure, averaged by weight. A price can carry the reason for its multiplier, asked for when it is outside a band set in the admin, never required.
3. **Analytics' Pricing tab.** Open: *Price and gear cost* (each service's price beside its weekly gear), *Price history* (a line for each service across the lists), *Worth, wear and target* (each year). Folded: *Multipliers*, *Who the wear was for* (client type or funding), *Wear by category*, *What the value is made of* (services by category, extras apart), *Services booked* (each category's tiers by year or term), *Fees and discounts* (how often and how much). A report, *How prices are set*: every service with its price, gear, multiplier, reason and pull list, what has no pull list, and gear re-valued since the list was made.
4. **What if.** A report: any year or dates, on any price list, with a percent on top; old and new totals by client type, funding, category, kind and building; how much each event would change, in bands; the largest changes; what couldn't be re-priced. *Keep a copy* already saves a run. Two charts on the Pricing tab. The admin list of what old services became, and a page to pick by hand the ones no rule decides.
5. **Assets and depreciation.** `AssetClass` (a name and a usual life) and `Asset` (name, class, side, in use from, life, salvage value, typed cost for older gear, sold or retired on). An entry names its asset. An *Assets* page: what each cost, has depreciated and is worth, with *Equipment - Capital* entries not in an asset yet at the top, to put in a new asset or an existing one. Reports: *Asset schedule*, *Profit and loss* and *Balance sheet*. A year's profit is checked to be the change in what LNL is worth, and the page says so when it isn't. A spend category's own box says it is capital. The books file carries it all.
6. **The split, and money trends.** What moves, above. A spending target for each year by spend category, typed in the admin. Analytics' Money tab gains, for people who may see the books: *Spending against target*, *Income by source*, *Payments by service*, *Payments by client type*, *Payments by client*, *Gear bought and depreciation*. The first on the Pricing tab gets its target line. Folded: *Value and planned buying*, each category's share of the value beside its share of the target's gear.
7. **Outside quotes, buying, and even-handedness.** Example events (a set of services in a room) priced on any list, beside outside quotes typed in the admin. *Buy or rent* gains a life and what buying saves over it, and *Before and after buying* shows what was hired each year around the day an asset was bought. *By funding*, folded on Clients: declined, canceled, notice given and crew-hours for each event, for SGA-funded events beside the rest.
8. **Finish.** The whole suite, on MySQL too, every new page in light and dark, the 2024-25 review's own totals compared with the what-if (told to the maintainer, not written here), and the deploy notes.

## How the statements add up

- **Profit and loss** is a fiscal year, for the whole club. Income is what came in, plus the change in what clients and SGA owe. Costs are spending by category without capital gear, plus depreciation and the book value of gear sold or retired. Lines not settled yet are a row of their own.
- **Balance sheet** is the last day of a year, or today. It has cash in each Workday account, what clients and SGA owe, and gear at cost less depreciation; against it, budget money that goes back to SGA. What is left is what LNL is worth, with the part that is gear shown apart.
- Capital purchases not in an asset yet are at cost, not depreciated, and both reports warn with a link.
- Finance's cash figures don't change. Depreciation is never an entry in the ledger.
- Closing a year doesn't freeze depreciation. An asset changed later changes past years, so a statement that was handed over is kept with *Keep a copy*.

## Left out on purpose

- An "open to all undergraduates" box on an event, and a check of who should be SGA-funded. The site already warns when the tick and the client's category disagree.
- Per-day pricing for multi-day productions.
- Files attached to outside quotes. The source is typed.
- The website's price table. The rental list and price lists download as CSV.
- Any change to a price. Exec sets prices.

## For the deploy

Copied to `deploy.md` as each phase is built.

- Take the figures file to the server, run the load command with `--dry-run`, read what it couldn't match, then run it.
- Pick by hand what each event's old *Large Speakers* became, and any other old service no rule decides.
- Put the *Equipment - Capital* entries into assets, and type in older gear still in use with its cost and date.
- Type in the new year's spending target.
- Check in the admin any service whose price is $0 on the list in use but wasn't on the one before.

## Progress

- 2026-12-27: planned, from the maintainer's answers to four rounds of questions.
- 2026-12-27: approved, then put on hold the same day for review with the other developers. A start on Phase 1 was removed before anything was committed.
