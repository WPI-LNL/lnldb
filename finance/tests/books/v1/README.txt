PRIVATE. This file holds LNL's books: every client's billing, every entry and, unless left out, every receipt. Keep it as private as the books themselves.

lnldb's finance records, as CSV files any spreadsheet can open (UTF-8, one header row). Dates are YYYY-MM-DD, times are in UTC, money is a plain decimal with money going out below zero, yes and no are true and false, and an empty cell means no value.

Rows point at each other by the id column of the file named, reference data by its slug or code, events and clients by their id in events.csv and clients.csv, and people by username (people.csv).

Cells are written exactly as lnldb has them. A cell starting with =, +, - or @ is text, but a spreadsheet may run it as a formula: open the files as text, or import them, rather than double-clicking them.

totals.csv holds figures taken at the export (rows and sums per file, entries by fund, by funding request line and by fiscal year, and the Balances page), which an import checks itself against. manifest.json says which lnldb made the file, and each CSV's SHA-256, so a changed file can be told.

Receipts and kept invoices are under files/, at the names the CSVs give.

settings.csv
  Finance's settings (one row).
  - id: This row's number, which other files use to point at it.
  - fiscal_year_start_month: WPI's runs July–June, so FY26 is Jul 2025 – Jun 2026 and is named for the year it ends in. Changing this re-files every transaction ever recorded into different fiscal years, so change it only if the institution genuinely moves its year.
  - student_org_workday_fund: The Workday fund number that marks a client as a student organization (810 for 810-FD). Everything else billing through Workday is treated as a department. Drives the client-type breakdown on the dashboard.
  - fiscal_years_back: How many previous fiscal years the filter bar offers.
  - fiscal_years_forward: How many upcoming fiscal years to offer, for encumbrances and awards booked ahead of time.
  - digest_client_days: The weekly billing digest lists a bill the client has not answered this many days after it was last emailed, so you can email it again.
  - digest_approval_days: The weekly billing digest lists an ISD still waiting for the client to approve it this many days after it was recorded.

accounts.csv
  Workday accounts (partition codes), such as 226-AG.
  - code: The organisation code as Workday writes it, e.g. 226-AG. A trailing description in the export is ignored when matching.
  - is_projection: Checked: money on this code is Projection spending unless told otherwise. Unchecked: Event Production unless told otherwise. This is the starting position, not a rule -- see the field below.
  - crossing_requires_reason: Off: moving money off this side is allowed and merely shows a warning, which is right for the main account -- a Projection purchase paid out of it and reimbursed by SGA is normal. On: it is still allowed, but the entry cannot be saved without saying why. Turn this on for the account SGA funds for Projection directly.
  - worktag: Which Workday worktag carries this code. Real exports put it in Student Organization, not Ledger Account.
  - notes: Notes.

spend_categories.csv
  Spend categories.
  - slug: Stable key used in links and by the importer. Safe to leave alone; changing it will break saved links and bookmarks.
  - name: Name.
  - sort_order: Lower numbers appear first in dropdowns.
  - is_active: Uncheck to retire an option. Existing records keep it; it just stops being offered for new ones.
  - color: Used for this category everywhere it appears in a chart.
  - description: Description.
  - is_event_passthrough: The category an expense gets when it names the event it was incurred for, such as a sub-rental hired for one show and passed straight through. Filled in automatically so the Treasurer does not have to pick a category that says nothing the linked event does not.

funds.csv
  Funds: where money is charged to.
  - slug: Stable key used in links and by the importer. Safe to leave alone; changing it will break saved links and bookmarks.
  - name: Name.
  - sort_order: Lower numbers appear first in dropdowns.
  - is_active: Uncheck to retire an option. Existing records keep it; it just stops being offered for new ones.
  - description: Description.
  - workday_fund_codes: Comma-separated Fund codes from the export that mean this bucket and only this bucket. A line whose Fund matches is filled in automatically, so only list a code when it genuinely identifies this fund. 810-FD is on all of LNL's spending and says nothing about whose money it was. Leave blank and this fund is never chosen for you.
  - draws_on: Money SGA grants line by line has to burn down one of those lines, or the balance silently drifts. Spending from a fund set to funding requests can't be saved without a funding request line, and spending from one set to budgets without a budget line; no other fund may name either. SGA's own payments into and out of the fund name the request or budget they're for.
  - is_default: The fund an expense is filled in with when neither the memo nor the Fund worktag identifies one. This is a stated default, not a reading of the export, and the queue labels it as such -- but leaving the one required box on every row blank is what made settling a typing job. Tick it on exactly one fund.
  - behaviour: What happens to this money on June 30. Legacy and the Projection mandatory transfer carry forward; the SGA budget's unspent balance goes back to SGA; a funding request is reimbursed after the spending, so its balance runs negative until SGA pays.
  - account: The Workday account this money sits in. The carry-forward fund held in an account is that account's own money: a line nothing else identifies is settled to it, and it absorbs the account's opening balance. (a code in accounts.csv)
  - workday_tracking_values: Comma-separated values of the Tracking worktag that mean this fund, e.g. "SGA Funding Request". Exports from FY27 on carry it, and a line whose Tracking matches has this fund filled in.

revenue_sources.csv
  Kinds of income that is not for an event.
  - slug: Stable key used in links and by the importer. Safe to leave alone; changing it will break saved links and bookmarks.
  - name: Name.
  - sort_order: Lower numbers appear first in dropdowns.
  - is_active: Uncheck to retire an option. Existing records keep it; it just stops being offered for new ones.
  - description: Description.
  - credits_fund: The fund this kind of income always adds to. Picking the source fills it in, and putting the money anywhere else is refused. When the fund draws on funding requests, the income has to name the request it reimburses. Leave blank for income that is simply the account's own money. (a slug in funds.csv)

service_colours.csv
  The colour each service category has on finance's charts.
  - category: The events app's service category, by name.
  - color: Hex, e.g. #4E79A7.

column_aliases.csv
  Other names a Workday export's columns go by.
  - alias: The column heading as Workday now writes it. Case, punctuation and extra spaces are ignored when matching.
  - canonical: The name the importer knows the column by, e.g. student_organization. Pick from the list on the Workday transaction admin if unsure.
  - notes: Notes.

suggestion_rules.csv
  The rules that suggest a spend category in the queue.
  - id: This row's number, which other files use to point at it.
  - match_field: Which part of the imported line to look at.
  - match_mode: Exact and starts-with count as lookups: what they find is filled into the queue's form, because the export itself said it. Contains counts as a guess and is only ever offered as a chip to click.
  - pattern: Text to look for. Case-insensitive; surrounding spaces are ignored.
  - spend_category: The category to suggest when this rule matches. (a slug in spend_categories.csv)
  - confidence: Confidence.
  - priority: Lower numbers are checked first. Put specific rules above general ones.
  - is_active: Is active.
  - notes: Notes.

projects.csv
  Projects, each under its parent. A parent comes before its children.
  - id: This row's number, which other files use to point at it.
  - name: Name.
  - parent: Leave blank to create a top-level project. (the id of a row in projects.csv)
  - description: Description.
  - is_projection: Projects belonging to the Projection partition.
  - archived: Archived.
  - created_on: Created on.

funding_requests.csv
  SGA funding requests and budgets.
  - id: This row's number, which other files use to point at it.
  - kind: A funding request is for one purpose and paid back after the spending; a budget covers the whole fiscal year and is deposited at its start.
  - name: Name.
  - reference: As SGA numbers it: the body that approved it (A for Appropriations Committee, F for Financial Board, S for Senate, E for Exec), the fiscal year, and the request's number -- e.g. A.27.16. When SGA's number came with ? for the letter, enter it that way.
  - fiscal_year: Fiscal year.
  - date_submitted: Date submitted.
  - date_approved: Date approved.
  - is_projection: Projection request.
  - closed: Closed requests are hidden from the dashboard burndown.
  - notes: Notes.
  - owed_at_books_start: Only for a request whose spending began before the subledger's books start: what SGA still owed LNL for it on that day, spent and not yet reimbursed. A negative figure is what SGA had overpaid. Leave at zero when every charge against the request is in the ledger.
  - created_on: Created on.

budget_categories.csv
  The headings a budget's lines are grouped under.
  - id: This row's number, which other files use to point at it.
  - funding_request: Funding request. (the id of a row in funding_requests.csv)
  - name: Name.
  - sort_order: Order.

funding_request_lines.csv
  The lines of each funding request and budget.
  - id: This row's number, which other files use to point at it.
  - funding_request: Funding request. (the id of a row in funding_requests.csv)
  - number: A budget line's four-digit Request ID, as SGA gives it. Workday memos quote it: Velcro restock, consumables, (4521).
  - name: Name.
  - description: What this line covers, in the words used on the SGA request.
  - amount_requested: What LNL asked SGA for on this line.
  - amount_awarded: What SGA approved. Leave blank while the line is pending SGA approval; enter 0 if SGA denied it.
  - spend_category: Expected spend category. (a slug in spend_categories.csv)
  - sort_order: Sort order.
  - is_projection: A budget line's side. A funding request's lines are on its request's side.
  - budget_category: The category a budget line is nested under. (the id of a row in budget_categories.csv)
  - undergraduates: SGA's Budget Report Form asks for it for each line.

workday_lines.csv
  Lines imported from Workday, as Workday had them.
  - id: This row's number, which other files use to point at it.
  - operational_transaction: Workday's reference for the document this line belongs to. One invoice covers many lines, and journal entries carry none at all, so this is a grouping label -- not an identifier.
  - accounting_date: Accounting date.
  - net_amount: Workday 'Credit Minus Debit'. Positive = revenue, negative = expense.
  - supplier: Supplier.
  - employee: Employee.
  - memo: Journal Line Memo + Header Memo, concatenated.
  - worktags: Remaining Workday columns (fund, cost center, ledger account, spend category, program...) kept verbatim for auto-suggest and audit.
  - fingerprint: Content hash of the exported line: date, amount, payee, memo and worktags.
  - fingerprint_ordinal: Which occurrence of an otherwise identical line this is. Two genuinely separate charges that Workday exports identically are occurrence 1 and 2.
  - imported_on: Imported on.
  - imported_by: Imported by. (a username)
  - source_file: Source file.

purchase_orders.csv
  Purchase orders, from Workday's PO report.
  - id: This row's number, which other files use to point at it.
  - number: Workday's number, e.g. 26100578-PO.
  - supplier: Supplier.
  - requester: Requester.
  - document_date: The day the PO was raised: when the money was committed.
  - status: Workday's PO Status: Issued, Closed….
  - total: Total PO amount.
  - first_seen_on: First seen on.
  - last_seen_on: The last upload of the report that listed it.
  - last_seen_by: Last seen by. (a username)
  - source_file: Source file.

purchase_order_lines.csv
  The lines of each purchase order.
  - id: This row's number, which other files use to point at it.
  - purchase_order: Purchase order. (the id of a row in purchase_orders.csv)
  - line_number: Line number.
  - item: Item description.
  - memo: Line memo.
  - workday_spend_category: Workday spend category.
  - extended: The goods.
  - freight: This line's share of the PO's freight, by size.
  - tax: Tax.
  - other: Other charges.
  - obligation: Goods, freight, tax and other charges: what Workday will charge for the line.
  - invoiced: Invoiced PO amount.
  - workday_remaining: Obligation amount remaining.
  - last_obligation: The obligation amount the upload before the last one showed, to tell a changed line.
  - receipt_status: Receipt status.
  - payment_status: Payment status.
  - invoices: Every supplier invoice on the line: [{"kind", "number", "amount"}].
  - worktags: The Worktags column (Tracking, Student Organization…), verbatim.

encumbrances.csv
  Encumbrances. Their amounts are the pending entries that point at them.
  - id: This row's number, which other files use to point at it.
  - description: What the purchase is.
  - receipt_file: Receipt or quote. (a file under files/)
  - created_on: Created on.
  - created_by: Created by. (a username)
  - purchase_order: The Workday purchase order this encumbrance is for. (the id of a row in purchase_orders.csv)

entries.csv
  Entries: what each Workday line was settled into. Money going out is below zero.
  - id: This row's number, which other files use to point at it.
  - workday_line: The Workday line it settles. Empty for a pending entry (an encumbrance's). (the id of a row in workday_lines.csv)
  - amount: Positive = money in, negative = money out. Must be non-zero.
  - status: Status.
  - is_projection: Which activity the money was for, which is not always which account paid. Starts from the org code on the bank line and from the funding request, and can be changed.
  - effective_date: Effective date.
  - description: Description.
  - audit_explanation: Why this money moved. Shown to auditors.
  - receipt_file: Receipt. (a file under files/)
  - event: Linked event. (an id in events.csv)
  - multibill: A payment for a multi-bill. Each of its events is credited with its share, by price, as the bill is split. (the id of a row in multibills.csv)
  - revenue_source: Non-event revenue type. (a slug in revenue_sources.csv)
  - fund: The pot this money came out of, or, for money coming in, the pot it adds to. (a slug in funds.csv)
  - spend_category: LNL spend category. (a slug in spend_categories.csv)
  - funding_request_line: Funding request line. (the id of a row in funding_request_lines.csv)
  - funding_request: SGA's own payment for a funding request: the request a reimbursement repays, or the one SGA took money back for. Spending against a request names one of its lines instead. (the id of a row in funding_requests.csv)
  - refund_of: The original purchase this credit reverses. (the id of a row in entries.csv)
  - project: Project tag. (the id of a row in projects.csv)
  - encumbrance: The encumbrance this entry was written as a line of. (the id of a row in encumbrances.csv)
  - purchase_order_line: The Workday purchase order line this was encumbered for. (the id of a row in purchase_order_lines.csv)
  - held_before_match: What this encumbrance line held just before the charge that finished it, which is what undoing that charge puts back.
  - returned_to_encumbrance: What this credit put back on the encumbrance its purchase was drawn from, which undoing the credit takes off again.
  - created_on: Created on.
  - updated_on: Updated on.
  - created_by: Created by. (a username)

checkpoints.csv
  Balances as Workday showed them on a day.
  - id: This row's number, which other files use to point at it.
  - account: Account. (a code in accounts.csv)
  - as_of: The day Workday's figure is for. Lines dated that day are counted in it.
  - balance: The account's balance exactly as Workday shows it.
  - note: Where the figure came from, if that is worth saying.
  - entered_by: Entered by. (a username)
  - entered_on: Entered on.

year_closes.csv
  Fiscal years closed.
  - id: This row's number, which other files use to point at it.
  - fiscal_year: Fiscal year.
  - closed_on: Closed on.
  - closed_by: Closed by. (a username)
  - snapshot: The figures at the close, by account code and fund name (no row numbers).
  - notes: Notes.

transfers.csv
  Transfers between funds.
  - id: This row's number, which other files use to point at it.
  - account: Account. (a code in accounts.csv)
  - date: Date.
  - amount: Amount.
  - from_fund: From. (a slug in funds.csv)
  - to_fund: To. (a slug in funds.csv)
  - kind: Kind.
  - description: Why the money moved. Shown to auditors.
  - year_close: The close that wrote this, which takes it away again if reopened. (the id of a row in year_closes.csv)
  - created_by: Created by. (a username)
  - created_on: Created on.

bills.csv
  Bills for one event. A second bill for an event is a correction.
  - id: This row's number, which other files use to point at it.
  - event: Event. (an id in events.csv)
  - date_billed: Date billed.
  - amount: Amount.
  - date_paid: Date paid.
  - paid_note: How it was paid, when no payment received in Workday covers it: cash, a check, or a bill from before the books start.
  - sent_on: When the bill reached the client some other way than its email from lnldb.
  - sent_note: How the bill reached the client, such as handed over at a meeting.
  - worktag_charged: The worktag the ISD charges, such as 1234-CC.
  - fund_charged: The Workday fund the ISD charges, such as 110.
  - worktag_entered_on: When the Treasurer recorded the worktag, for a client who sent it by email rather than through the bill's form.
  - isd_number: The number Workday gave the Internal Service Delivery, such as 25090179-ISD.
  - isd_amount: What the ISD charges.
  - isd_entered_on: ISD entered on.
  - isd_entered_by: ISD entered by. (a username)

multibills.csv
  Multi-bills: one bill for several events.
  - id: This row's number, which other files use to point at it.
  - name: What the bill is for, such as "Fall films". Shown on the invoice and in the email's subject.
  - description: Shown on the invoice under the name.
  - client: Bill to. (an id in clients.csv)
  - attach_event_invoices: Follow the bill's invoice with each event's own itemized invoice. The download and every email get the same document.
  - date_billed: Date billed.
  - amount: Amount.
  - date_paid: Date paid.
  - paid_note: How it was paid, when no payment received in Workday covers it: cash, a check, or a bill from before the books start.
  - sent_on: When the bill reached the client some other way than its email from lnldb.
  - sent_note: How the bill reached the client, such as handed over at a meeting.
  - worktag_charged: The worktag the ISD charges, such as 1234-CC.
  - fund_charged: The Workday fund the ISD charges, such as 110.
  - worktag_entered_on: When the Treasurer recorded the worktag, for a client who sent it by email rather than through the bill's form.
  - isd_number: The number Workday gave the Internal Service Delivery, such as 25090179-ISD.
  - isd_amount: What the ISD charges.
  - isd_entered_on: ISD entered on.
  - isd_entered_by: ISD entered by. (a username)

multibill_events.csv
  Which events each multi-bill covers.
  - multibill: Multibilling. (the id of a row in multibills.csv)
  - event: Baseevent. (an id in events.csv)

multibill_charges.csv
  The charges on a multi-bill besides its events.
  - id: This row's number, which other files use to point at it.
  - multibill: Multibilling. (the id of a row in multibills.csv)
  - kind: Kind.
  - description: Description.
  - quantity: Quantity.
  - unit_price: Negative for a credit.
  - rental_fee_percent: The sub-rental fee added to a sub-rental, fixed when the fee was added so a later change to the default pricelist does not reprice the bill.
  - percent: Of the events' total. Negative for a discount.

bill_emails.csv
  Emails that sent a bill.
  - id: This row's number, which other files use to point at it.
  - bill: Billing. (the id of a row in bills.csv)
  - subject: Subject.
  - message: Message.
  - sent_at: Sent at.

bill_email_people.csv
  Who each bill's email went to.
  - bill_email: Billingemail. (the id of a row in bill_emails.csv)
  - person: User. (a username)

bill_email_clients.csv
  Which clients each bill's email went to.
  - bill_email: Billingemail. (the id of a row in bill_emails.csv)
  - client: Organization. (an id in clients.csv)

multibill_emails.csv
  Emails that sent a multi-bill.
  - id: This row's number, which other files use to point at it.
  - multibill: Multibilling. (the id of a row in multibills.csv)
  - subject: Subject.
  - message: Message.
  - sent_at: Sent at.
  - invoice: The invoice as it was sent, kept with the email. (a file under files/)

multibill_email_people.csv
  Who each multi-bill's email went to.
  - multibill_email: Multibillingemail. (the id of a row in multibill_emails.csv)
  - person: User. (a username)

multibill_email_clients.csv
  Which clients each multi-bill's email went to.
  - multibill_email: Multibillingemail. (the id of a row in multibill_emails.csv)
  - client: Organization. (an id in clients.csv)

no_bill_needed.csv
  Events marked No bill needed.
  - id: This row's number, which other files use to point at it.
  - event: Event. (an id in events.csv)
  - reason: Reason.
  - note: Why, in a sentence. Needed when the reason is Other.
  - decided_by: Decided by. (a username)
  - decided_on: Decided on.
  - automatic: Recorded by the site, not chosen by the Treasurer.

overrides.csv
  Checks saved past, with the reason given.
  - id: This row's number, which other files use to point at it.
  - record_file: Which file the record is in (or app.model for one outside the books).
  - record_id: The record's id in that file.
  - rule: Which check, as finance.checks.RULES names it.
  - message: What the page said when it was overridden.
  - fingerprint: The value the check was about. A different value asks again.
  - reason: Why it was saved anyway, in the words of whoever did.
  - created_by: Created by. (a username)
  - created_on: Created on.
  - cleared_on: When a later save stopped tripping the check, so the override was no longer needed. Blank while it is in effect.

event_billing.csv
  For each event the books mention, what billing reads and writes on it.
  - event:  (an id in events.csv)
  - status: The event's status (Closed, Billed and so on), by its code.
  - closed_on: When it was last closed, from its status log.
  - closed_by: Who closed it. (a username)
  - worktag: The client's worktag, as billing confirmed it.
  - workday_fund: The client's Workday fund, as billing confirmed it.
  - workday_form_comments: What the client wrote on the Workday form.
  - workday_entered_by: Who filled in the Workday form. (a username)
  - entered_into_workday: The Treasurer has entered the ISD in Workday.
  - lnl_own: LNL's own event: nobody is billed.
  - is_sga_funded: Fully funded by SGA.
  - prices_frozen_on: When its prices were frozen, by a quote sent or a bill.
  - frozen_rental_fee_percent: The rental fee frozen with the prices.

event_frozen_prices.csv
  The frozen prices of each event in event_billing.csv whose prices are frozen.
  - event:  (an id in events.csv)
  - kind: service, extra, fee or discount.
  - line_id: The line's number in lnldb.
  - what: The service, extra, fee or discount, by name.
  - quantity: How many, for an extra.
  - frozen: The frozen unit price, or for a fee or discount its frozen percentage.

events.csv
  Every event the books mention, so the import can check each link points at the same event.
  - id: The event's number in lnldb.
  - name: 
  - start: When it starts, in UTC.
  - payer: Who pays, by its id in clients.csv. (an id in clients.csv)
  - target_id: Empty. Fill in the event's number in the database being imported into, when the import cannot find it.

clients.csv
  Every client the books mention.
  - id: The client's number in lnldb.
  - name: 
  - target_id: Empty, as in events.csv.

people.csv
  Every person the books mention, by username only.
  - username: 
