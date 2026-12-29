# Analytics that doesn't wait for the inventory

Status: approved and built 2026-12-27. Dillan will look over the two statements (the maintainer, 2026-12-28). Progress is at the end.

## Goal

`pricing.md` works prices, wear and depreciation out from what LNL's gear is worth. The maintainer wants all of that to come from the inventory in Snipe-IT, linked to LNLDB, and Snipe has to be up to date and accurate first. That is a later release.

This plan is what can go out before then, from data LNLDB already has: charts of services and prices, SGA-funded events beside the rest, what a year would have cost on another price list, money trends for exec, and a profit and loss and a balance sheet without depreciation.

It needs no gear values, no Snipe-IT and no figures typed from the spreadsheets. One phase has a migration, and it comes last, so it can be left out if the deploy is close.

## Decisions

| # | Decision | Date |
|---|---|---|
| S1 | **Everything about gear waits for Snipe-IT:** the rental price list, what each item is worth and how long it lasts, typical pull lists, multipliers, wear, and depreciation. It stays in `pricing.md`. | 2026-12-27 |
| S2 | **Finance or Analytics goes by who it is for.** Finance has what the Treasurer needs to do the books, and statements made from them. Analytics has what exec uses to decide, money trends included. This is P1 of `pricing.md`, built here. | 2026-12-27 |
| S3 | **Analytics may show yearly totals of the ledger** to someone with `finance.view_subledger`. Finance's own functions work them out, and analytics never lists a ledger line. Replaces "never the ledger" (D6 of `event-analytics.md`). This is P2. | 2026-12-27 |
| S4 | **What if starts at the FY26 price list.** It covers events already on a price list, so no old service has to be matched to a new one. | 2026-12-27 |
| S5 | **A profit and loss and a balance sheet are built now, without depreciation, and both say so** at the top of the page, in the download and in a kept copy. | 2026-12-27 |
| S6 | **A yearly spending target is the only addition that stores anything new.** Outside quotes and how long bought gear lasts go in the later plan. | 2026-12-27 |

## Phases

One commit each on `claudes-plan`, with tests, the reference and help pages, and every new page looked at in light and dark.

### 1. Charts of services, and SGA-funded events beside the rest

No migration. A new *Services* tab in Analytics (`analytics/services.py`), in the way the others are built, with four charts:

- **What the value is made of:** each year's work by category, with extras apart.
- **Services booked:** how often each service in a category was booked, by term, with a menu for the category. It shows events moving between small, medium and large.
- **Fees and discounts:** how many events had each one, and how much it added or took off.
- **Prices across lists:** a category's services, each with its price on every price list.

On the *Clients* tab, **SGA-funded beside the rest**, by term, with a menu: declined and canceled, days of notice, or crew-hours for each event. It answers whether LNL treats paying clients better. Declined and canceled events aren't work done, so this chart loads them itself.

How far back they go: fees, discounts and today's service names start with the FY26 list, and SGA-funded events start in FY27. Each chart says where it starts, and shows how many events are behind a figure so a small group isn't read as a trend.

### 2. What if

No migration. A report: pick a year or any dates, a price list, and a percent on top.

- **What each event costs now and would cost,** in totals by client type, SGA-funded or not, category, kind and building, with the change for each.
- **How big the changes are:** how many events fall in each band, and the largest changes, listing only events the reader may see.
- **What it couldn't re-price,** and any service that has a price on one list and $0 on the other.

An event keeps its own services, extras, fees and discounts, at the chosen list's rates. Frozen prices are ignored, since the question is what a different list would charge. Sub-rentals and one-off charges stay as they are, and the rental fee follows the list. The re-pricing goes in `finance/activity.py`, beside the pricing it has to match. A test prices events on the list they are already on and expects no change.

To try next year's prices: duplicate the list in the admin, change it, and run the report before anyone ticks it for new events.

### 3. The split, and money trends

No migration. Three panels leave Finance's dashboard:

| Leaves Finance | Where it is in Analytics |
|---|---|
| Service mix | *Payments by service*, and *What the value is made of* on Services |
| Clients by type, with new and returning clients | *Who we work for* and *New and returning clients*, which are there already, and *Payments by client type* |
| Revenue by client | *Payments by client* |

The *Money* tab gains four charts by year, for people who can see the books: **Income by source**, **Payments by service**, **Payments by client type** and **Payments by client**. The last counts only clients the reader may see, and says how many it left out. Everyone else sees the tab as it is now.

Each side links to the other. The rule (S2, S3) goes in the root `CLAUDE.md`, finance's and analytics' own, `PRODUCT.md`, both reference pages and `maintainer-answers.md`.

### 4. Profit and loss, and balance sheet

No migration. Two reports in Finance, for the whole club.

- **Profit and loss,** for a fiscal year, beside the year before. Income is what came in, plus the change in what clients and SGA owe, less the change in budget money that goes back to SGA. Costs are all spending by category. Lines not settled yet are a row of their own.
- **Balance sheet,** on the last day of a year or today. It has the cash in each Workday account, what clients owe on bills and what SGA owes on funding requests, less budget money that goes back to SGA. What is left is what LNL has, apart from its gear.

**Without depreciation.** Gear is a cost in the year it was bought, all of it, so a year with a big purchase looks worse than it was and the years after look better. What LNL's gear is worth isn't on the balance sheet at all. Both reports open with a notice that says this, not a note at the bottom:

> Without depreciation. Gear counts as a cost in the year it was bought, and what LNL's gear is worth isn't included.

The two have to agree: a year's profit is the change in what LNL has. The report checks it and warns with the difference when it isn't, which also happens when lines are missing. A Workday balance that was never entered shows as not known (`?`), and so does every total that needs it.

The Treasurer looks over both before the phase is called done, since they are the Treasurer's statements.

### 5. Spending target

The one migration: a `SpendingTarget` in finance, with a fiscal year, a spend category, an amount and a note, edited in the admin, and Officer permissions in `fixtures/groups.json` and a data migration. It gets its place in the books file (`finance/books/format.py`).

The *Money* tab gains **Spending against target**: each category's spending beside its target, for one year, for people who can see the books. A year with no target shows only the spending.

It is a goal somebody typed. It forecasts nothing, holds no money back and stops nobody spending. The forecast and the draft budget stay removed.

## Left for later

`pricing.md` keeps everything that was moved out of this plan, in a table at its top: gear values and rental prices, the gear behind each service, multipliers and wear, depreciation, outside quotes, what buying gear saves, *Make next year's list*, and re-pricing events from before FY26.

## To settle first

- Whether this goes in the coming deploy to `master` or right after it. Phases 1 to 4 change no table. Phase 5 adds one, `finance_spendingtarget`.
- Who types the spending target each year.
- Whether a service with a price on the FY26 list and $0 on FY27 is meant to be free. Phase 2 would show it as a drop.

## Progress

- 2026-12-27: planned, from the maintainer's answers. `pricing.md` keeps what needs the inventory. Approved the same day.
- 2026-12-27: phase 1 built. What each discount and fee came to is recorded where the price is worked out (`Work.adjustments` in `finance/activity.py`), so the chart can't disagree with the price. The original 15% discount has a row of its own, since it is older than the discounts on a price list.
- 2026-12-27: phase 2 built (`analytics/what_if.py`). It compares LNL's own part of a price, service value and the rental fee, and leaves out sub-rentals and one-off charges, which would only make a change look smaller. What the list has no price for keeps the price it had and is listed. An event is priced on the other list by the code that priced it the first time, and tests hold it to the events app both ways.
- 2026-12-27: phase 3 built (`analytics/payments.py`). Payments count in the year they reached Workday, not the event's, and a year from before the books start has no figure. *Payments by client type* uses finance's groups, so outside clients are with the departments. The dashboard's list of this year's new clients by name went with its panel: *New and returning clients* has the counts, and the *Clients* report has each client's events by year, which shows who started when. `ServiceColor` in finance has no reader now, and is kept until the maintainer says to drop it.
- 2026-12-27: phase 4 built (`profit_and_loss` and `balance_sheet` in `finance/reports.py`), and waiting for the Treasurer to look both over. The notice is a new part of a report that goes in its download and its kept copies. A year's profit equals the change in what LNL has by arithmetic, so the two can only differ over lines on no account LNLDB knows, and missing lines show up as a Workday balance that disagrees instead. When SGA has paid back more than was spent, LNL owes the difference: on books with old spending still in the queue that can be a large figure until the spending is settled.
- 2026-12-27: phase 5 built (finance 0031 and 0032, `against_target` in `analytics/payments.py`). A target is for the whole club, so the chart leaves it out when the page is narrowed to Projection or Event Production. The books file gained `spending_targets.csv`, matched by year and category on import; the format stays at version 1, since an older file without it still loads.
- 2026-12-27: reviewed after it was built. *Payments by service* shares a payment by what each service cost on the event, where it went by the service's base price, which is $0 for many services on a price list. *Change for clients* in What if leaves out LNL's own events, which nobody pays for. A kept copy's figures show in the admin only to someone who can see the books.
