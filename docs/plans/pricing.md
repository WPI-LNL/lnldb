# Pricing, wear and depreciation

Status: later. It waits for LNL's inventory in Snipe-IT to be accurate and linked to LNLDB, so it isn't in the coming deploy. What doesn't need the inventory is in `analytics-before-snipe.md`. Nothing is built.

## Goal

The 2024-25 price review worked every service's price out from the gear it wears out, checked the new prices on a real year of events, and checked the year's total against what LNL has to spend. All of it was in spreadsheets, done once. Put that method in the site, where it can be done again each year from the inventory instead of a spreadsheet, and add the charts it was meant to answer. Finance starts keeping depreciation, so the profit and loss and the balance sheet count what LNL's gear is worth.

No real price, gear value or quote is in this file, a test or a commit message. They come from Snipe-IT, or from a file git ignores.

**Changed 2026-12-27: all of this is based on the inventory.** The first version kept a price list of gear in LNLDB, typed in from the spreadsheets. The maintainer wants Snipe-IT to be the one place gear is listed, with what it is worth, when it was bought and how long it should last, and LNLDB to read it from there. Two lists of the same gear would drift apart.

## Everything that was moved here

What the maintainer took out of the coming deploy on 2026-12-27. The phase has the detail.

| Moved here | Phase | Needs Snipe-IT |
|---|---|---|
| Every piece of gear, with what it is worth and how long it lasts | 1 | Yes |
| The rental price list, filling in the prices on a rental | 1 | Yes |
| The gear behind each service: typical pull lists | 2 | Yes |
| Multipliers, and the reason for an odd one | 2 | Yes |
| *Make next year's list*, and price lists from before FY26 | 2 | No |
| Charts of price beside gear cost, multipliers and wear, and the *How prices are set* report | 3 | Yes |
| What if for events from before FY26 | 4 | No |
| Assets and depreciation, and both statements with them | 5 | Yes |
| Outside quotes beside LNL's prices | 6 | No |
| What buying gear saves over its life, and what was hired before and after buying it | 6 | Yes |

The three marked *No* can be built sooner if somebody asks for them.

## What has to be true of Snipe-IT first

- Every piece of gear LNL owns is in it, and what is gone is archived.
- Each has what it cost and the day it was bought.
- Each model has what buying one now would cost, and how many years one lasts.
- Somebody owns keeping it current, and it is checked against the shelves once a year.
- The values come over from the rental spreadsheet once, and are checked on the way. A few of its formulas read the wrong row (the dynamic lighting items, and one Speakon cable), and a row marked `^` is part of the kit above it.
- LNLDB can read it. The client for its API is in `inventory/api.py`; nothing uses it yet.

## Decisions

| # | Decision | Date |
|---|---|---|
| P1 | **Finance or Analytics goes by who it is for.** Finance has what the Treasurer needs to do the books: the ledger, the queue, bills, balances, funding, assets, and the statements made from them. Analytics has what exec uses to decide, money trends included. Changes D6 and D18 of `event-analytics.md`. | 2026-12-27 |
| P2 | **Analytics may show yearly totals of the ledger,** which follows from P1. Finance's own functions work them out, never analytics. A chart of them shows only to someone with `finance.view_subledger`, and analytics never lists a ledger line. Replaces "never the ledger". | 2026-12-27 |
| P3 | **What gear is worth and how long it lasts comes from Snipe-IT.** LNLDB holds only what is about pricing, such as the percentage of its value a week costs. Replaces the first version, a rental price list typed into the admin. | 2026-12-27, changed the same day |
| P4 | **Nothing is hardcoded.** Pull lists, rules, quotes and bands are rows edited in the admin. Any figure still only in a spreadsheet comes from a load command, which never overwrites what somebody changed since. | 2026-12-27 |
| P5 | **Wear is shown both ways,** with a menu: the weekly rate for each event, or a seventh of it for each day. | 2026-12-27 |
| P6 | **What if re-prices old events too.** An admin list says what each old service became, by building where that matters. Where no rule can say (the old *Large Speakers*), a person picks for each event. What still has to be picked is in the deploy notes. | 2026-12-27 |
| P7 | **Depreciation is straight-line, by month,** from each item's cost, date and life in Snipe-IT. How that is matched to the *Equipment - Capital* entries in the ledger isn't decided. | 2026-12-27, changed the same day |
| P8 | **The profit and loss and the balance sheet are built first without depreciation** (`analytics-before-snipe.md`, Phase 4). This plan adds depreciation to both, and an asset schedule. The cash reports stay as they are. | 2026-12-27, changed the same day |
| P9 | **As many charts as are useful, most of them folded.** A folded chart is a title until it is opened, and isn't worked out until then. | 2026-12-27 |
| P10 | **After each phase the maintainer's local database** is backed up, migrated and loaded. | 2026-12-27 |

Three kinds of figure are never added together: what the work was worth (its price), what was billed or paid, and what it wore out.

## Phases

What to build, kept in full so nothing is lost. How each part is built is planned again once Snipe-IT is ready, since that depends on what it holds. P1 and P2 are built by `analytics-before-snipe.md`.

### 1. Gear from Snipe-IT, and rental prices

- LNLDB reads the gear from Snipe-IT and keeps a copy, so a page never waits for it, and says when it was last read.
- For each model: name, category, what one costs to buy now and the day that was checked, life in years, the kit it is part of, a vendor's weekly rate if there is one, and whether LNL rents it out.
- **The rental price list** is worked out from it: a percentage of the value for a week, or a typed weekly price for the odd one. It has search, filters and a CSV download.
- On a rental's *Gear and prices* page an item can be picked, which fills in its weekly price. What is typed still wins, and a line keeps its price when the value changes.

### 2. The gear behind each service, and price lists by year

- **Typical pull lists:** one or more for each service and extra, each of gear from Phase 1 or a typed weekly figure, averaged by weight.
- **Multipliers:** a service's price over its weekly gear cost. A price can carry the reason for its multiplier, asked for when it is outside a band set in the admin, never required.
- **A price list gets** a fiscal year, a note, and *only for history* (never offered to an event), so lists from before FY26 can be kept to compare with.
- ***Make next year's list*** in the admin: type a percent and where it is from, see old, new and the change for every price, then save. New events don't use it until it is ticked.

### 3. Prices, gear and wear in Analytics

A *Pricing* tab. The first three charts are open and the rest folded (P9).

- *Price and gear cost:* each service's price beside its weekly gear.
- *Price history:* a line for each service across every list, once the older ones are in.
- *Worth, wear and target:* each year, with the spending target from `analytics-before-snipe.md`.
- *Multipliers,* *Who the wear was for* (client type or funding) and *Wear by category*.
- *Value and planned buying:* each category's share of the value beside its share of the target's gear.
- A report, *How prices are set*: every service with its price, gear, multiplier, reason and pull list, what has no pull list, and gear whose value changed since the list was made.

### 4. What if, for older events

- The admin list of what each old service became, by building where that matters, and a page to pick by hand the ones no rule decides (P6).
- Two charts of the last run on the *Pricing* tab.
- The 2024-25 review's own totals compared with what the site gets for the same year. The answer is told to the maintainer, not written here.

### 5. Assets and depreciation

- **An asset has** a name, a class with a usual life, a side (Event Production or Projection), the day it came into use, its cost, its life, what it would sell for at the end, and the day it was sold or retired.
- **An entry names its asset.** An *Assets* page in Finance shows what each cost, has depreciated and is worth, with *Equipment - Capital* entries not matched to one yet at the top. A box on a spend category says it is capital.
- **Older gear** still in use, bought before the books start, counts from its cost and date in Snipe-IT.
- **Reports:** a new *Asset schedule*, and depreciation in *Profit and loss* and *Balance sheet*. Until then both say they are without it.
- **A chart** on Analytics' *Money* tab for people who can see the books: *Gear bought and depreciation*, by year.
- The books file carries it all.

### 6. Outside quotes and buying

- **Outside quotes:** example events (a set of services in a room) priced on any list, beside quotes from other vendors typed in the admin with where each is from.
- ***Buy or rent*** gains how long each type of gear lasts, and what buying saves over that time.
- ***Before and after buying:*** what was hired each year around the day the gear was bought.

### 7. Finish

The whole suite, on MySQL too, every new page in light and dark, and the deploy steps below copied to `deploy.md`.

## How depreciation changes the statements

- Gear bought stops being a cost all at once. Each year has its share, plus the book value of what was sold or retired.
- A capital purchase not matched to an asset yet stays at cost, and both reports warn with a link.
- The balance sheet gains gear at cost less depreciation, shown apart from cash and what is owed.
- A year's profit is still the change in what LNL has.
- Depreciation is never an entry in the ledger, and closing a year doesn't freeze it. A statement that was handed over is kept with *Keep a copy*.
- The years before are worked out again with it, so the page says which figures changed and why.

## Left out on purpose

- An "open to all undergraduates" box on an event, and a check of who should be SGA-funded. The site already warns when the tick and the client's category disagree.
- Per-day pricing for multi-day productions.
- Files attached to outside quotes. The source is typed.
- The website's price table.
- Any change to a price. Exec sets prices.

## To settle first

- Whether Snipe-IT or LNLDB holds a weekly price that doesn't follow the percentage.
- How a capital purchase in the ledger is matched to the items it bought.
- What to do with gear bought before anyone kept its cost.

## For its deploy

- Check in Snipe-IT that nothing LNL uses is missing a value, a date or a life, then read it into LNLDB.
- Pick by hand what each event's old *Large Speakers* became, and any other old service no rule decides.
- Match the *Equipment - Capital* entries to their assets.
- Compare both statements before and after, since depreciation changes past years.

## Progress

- 2026-12-27: planned, from the maintainer's answers to four rounds of questions.
- 2026-12-27: approved, then put on hold the same day for review with the other developers. A start on Phase 1 was removed before anything was committed.
- 2026-12-27: split in two. What doesn't need the inventory went to `analytics-before-snipe.md`, and this one now waits for Snipe-IT. The rental price list typed into the site is dropped.
- 2026-12-27: everything moved out of the coming deploy is listed at the top, with the detail of the first version put back in the phases.
