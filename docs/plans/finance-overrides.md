# Plan: unnumbered funding requests, and overrides for edge cases

Asked 2026-12-01. Status: **done**: all five phases built 2026-12-01/02 and committed as d443c68 (finance suite 2193 OK; Phases 2 to 5 also clicked through in headless Chrome on a DB copy). Migrations 0010 and 0011; Phase 5 needs none.

Phase 5 as built: `finance/corrections.py` (`LineRemoval`/`remove_workday_line`, `SideMove`/`move_side`) and `finance/views/corrections.py` (`remove_line` at `finance:txn-remove`, `move_to_other_side` at `fr-move-side` / `fr-line-move-side`), templates `remove_line.html` and `move_side.html`. Remove this line needs `import_workdaytransaction` + `edit_subledger` (+ settle for settled entries), withdraws entries as Remove entry does, is refused while a refund on another line points at it, records `line-removed` (own section on the Overrides report). Move side re-saves each entry so it re-reads its side; entries that then cross the partition on an account needing a reason get the move's reason as `audit_explanation` plus a `partition-crossed` override; `side-moved` is one-off. Fixed-rule refusals now name their way through (settle mismatch, refund too big, SGA payment on an encumbrance, side lock, Workday line delete). `test_odd_data.py` (one of every override's odd data, every page/report/CSV/PDF/admin list) and `test_corrections.py`. Help page `docs/help/finance/when-things-go-differently.rst` added to the user-guides toctree; reference doc has a *Ways through* section.

Phase 4 as built: billing checks in `billing_forms.py` (`worktag-format`, `isd-format`, `isd-twice`, `isd-after-today`, `sent-after-today`, `sent-before-billed`, `paid-after-today`, `percent-range`, `rental-credit`; raised from `clean_<field>` with `_raise_check`); `mixed-clients` recorded via `note_override` (in `TICKED_RULES`); `transfer-fund-elsewhere` in `FundTransferForm`. Migration `0011_isd_not_unique` drops `unique` and the format validator on `isd_number` (keeps an index). `suggest_bill_by_isd` returns `shared` bills, and the queue then fills no bill, event or multi-bill and warns (`_shared_isd_warning`). `checks.py` gained `record_overrides(rules=...)` (a page clears only the checks it asks), `clear_overrides` (ISD removed, marked unpaid or not sent, charge deleted), `inherit_overrides` (an entry drawn from an encumbrance line carries the line's overrides, original reason and author; used in `draw_from_encumbrance`), `stopped_page`, `saved_past`. The encumbrance page has the box and the note. Fixed rules: deleting a paid bill or multi-bill now redirects with "Mark it unpaid first" (was a 403); the paid-bill Workday message says the same. Overrides report labels bills, charges and transfers, and counts an override whose record is deleted as no longer needed. A 0% charge stays refused. PO review page unchanged (approved lines only). Tests: `finance/tests/test_checks_billing.py`.

Phase 3 as built: six entry checks in `ParsedTransaction.clean` (`source-fund`, `sga-money-unnamed`, `sga-spending-no-line`, `line-not-approved`, `payment-wrong-fund`, `line-wrong-fund`), the form copies in `_check_fund_and_fr_line` using the same codes. `note_override` records the three older boxes (`cross-year`, `partition-crossed`, `po-double-count`; `TICKED_RULES`); `ONE_OFF_RULES` (`line-not-approved`, `po-double-count`) are never cleared by a later save. Queue row: JSON `checks` (`checks_payload`) drawn by `queue.js` `showChecks` inside the row form. Split page and entry page use the shared box; the line page lists entries' overrides with "Entry #n". Bulk bars refuse with `bulk_refusal` / `BULK_CHECK_HINT`. **Behaviour change the plan didn't spell out:** line pickers (`open_fr_lines`) now offer lines pending SGA approval or denied, labelled ("pending SGA approval", "denied by SGA"), or the line-not-approved check could never be reached; suggestions still never fill them, and the PO review keeps approved-only (`_not_offered`). `line_charge_problem` now says "normally names". Encumbrance forms still refuse these checks without a box (Phase 4).

Phase 2 as built: `finance/checks.py` (`RULES`, `Check`, `check`/`check_form`/`trip`, `acknowledge`, `take_checks`, `OverrideForm`, `record_overrides`, `overrides_for`); `RuleOverride` + migration `0010_rule_overrides`; amber box `partials/_override_box.html` on the funding form; "Saved despite" `partials/_overrides_note.html` on request and budget pages; `overrides` report ('today'); read-only admin. Reader audit: `budgets_for_year` (was `budget_for_year`) and the queue's budget spending/deposit suggestions fill nothing with two budgets in a year or a Request ID on two lines; the BRF zip names a duplicate apart. Tests in `finance/tests/test_checks.py`. Deviations from the plan text: `RuleOverride` is not registered with django-reversion (it is its own log); checks show only in the amber box, not again in red beside the field; the old "a year has one budget" alert became a plain link to the existing budget.

Phase 1 as built: `reference_key`, `reference_number`, `UNKNOWN_PARTS`, `FundingRequest.is_unnumbered` (models); `requests_numbered` used by every memo match (suggestions), so a number shared by several requests fills nothing and the row's warning names them; the model field's help text was left alone to avoid a migration (the form's help text says it).

## What was asked

1. SGA never gave one funding request a number. The treasurer must be able to write `?` for the letter and for the number. LNL's own documentation writes the missing number as `X`.
2. More broadly, nearly every rule in finance needs an override for when things don't go the normal way. The treasurer must be able to keep using finance without a code change being pushed to production.

## What's there today

- `FundingRequest.reference` is a free-text box. `FundingRequest.clean()` checks it against `SGA_REFERENCE = ^([AEFS?])\.(\d{2})\.(\d+)$` (finance/models.py:1669, 1833–1846). `?` as the letter was added on 2026-10-26. The number has to be digits, so `?.25.X` and `?.25.?` are both refused.
  - A blank reference does save. But blank means "not filled in yet", and the FR Report Form warns that it's missing.
- The charges for that request have blank memos, so no Workday line quotes a number for it yet.
- There are 61 places in finance that refuse a save: `models.py` 17, `forms.py` 23 and `billing_forms.py` 21. There are about 25 more refusals in the views.
- Four rules already have an override. Each was built on its own, worded its own way, and none is recorded in a shared place:
  - **Charge a different fiscal year:** an entry charged to an FR line from another year.
  - **Settle anyway:** the PO double-count guard.
  - **Bill these together:** a multi-bill for mixed clients.
  - **The reason box** (`audit_explanation`): Projection money counted as Event Production.

---

## Phase 1: unnumbered funding requests (no migration)

**Proposed:** `?` or `X` is accepted in the letter place and in the number place, so `?.25.X`, `?.25.?`, `F.25.X` and `X.25.X` all save. lnldb keeps what was typed, in upper case, and treats `?` and `X` as the same when comparing. The year stays as two digits and must still match the request's fiscal year. The year is always known, because Fiscal year is its own required box.

| File | Change |
|---|---|
| `finance/models.py` | Widen `SGA_REFERENCE`. Add `reference_key()`, which turns any unknown part into `?` for comparing, and an `is_numbered` property. `approving_body` gives `''` for an unknown letter. Update the error message and help text. |
| `finance/suggestions.py` | `FR_REFERENCE` reads `?` and `X` in memos. It needs a lookahead in place of `\b`, because `\b` can't follow `?`; the existing lookbehind still stops "Box.25.3". `suggest_funding_request` compares by key. If two open requests share a key (two unnumbered FY25 requests), it fills neither, and the caption names both. |
| `finance/suggestions.py` | `near_miss_funding_request` skips any reference whose number is unknown. Without this, the wider pattern would reach `int('X')` and crash the queue. |
| `finance/frrf.py` | `unsettled_lines` compares by key. |
| `finance/reports.py` | On the FR Report Form, an unnumbered request gets its own warning: "SGA never gave this request a number, so the form says ?.25.X." The general "has no SGA reference number" warning is not shown for it. Under Request ID it says "Not numbered by SGA". |
| `finance/forms.py` | Help text. |
| Docs | `docs/help/finance/funding-requests.rst`, and the SGA numbers section of `docs/reference/finance.rst`. |
| Tests | Which references are accepted and refused. Memo reading: `?.25.X` and `f.25.x` are read; "Box.25.X" and "Paid?.25.X" are not. A memo quoting a `?.25.X` request causes no near-miss crash. Two unnumbered requests in one year fill nothing. The FRRF warning. |

---

## Phase 2: the override mechanism, starting with the SGA Funding pages

### Three kinds of rule

| Kind | What it is | What happens |
|---|---|---|
| **Check** | "This isn't how it normally goes": a typo guard, or an SGA or LNL habit | Can be overridden. The treasurer ticks **Save anyway** and says why in one line. The save goes through and the override is recorded. |
| **Fixed rule** | Breaking it would make lnldb's own figures contradict each other, e.g. entries that don't add up to their Workday line | Stays. The refusal must name a way to record the odd case without breaking the rule, and that way must exist in the UI (Phase 5). |
| **Missing input** | A box left empty ("Enter how many") | Nothing to override. Stays as it is. |

**Standing rule for all future finance code** (to go in `docs/reference/finance.rst` and memory): a new refusal is a check, unless it is a fixed rule. A fixed rule ships with its way through.

### How it works

- **`finance/checks.py`.** Rules are written inside `clean()` as `check(errors, instance, code, field, message, fingerprint)`. A check is skipped in two cases:
  - this save acknowledged its code, or
  - the record already holds an override with the same code and the same **fingerprint**. The fingerprint is the value the treasurer chose, such as the reference text.

  So editing the notes of a `?.25.X` request later doesn't ask again, but changing its number does.
- **New `RuleOverride` model**, migration `0010_rule_overrides`. It stores:
  - the record (content type and id)
  - the rule code
  - the message as it was shown
  - the fingerprint
  - the reason
  - who and when
  - `cleared_on`, set when a later save no longer trips the check

  It is registered with django-reversion.
- **`OverridableFormMixin`** in `finance/forms.py`. When the only errors are checks, the form comes back with an amber box above the fields (alert icon). The box lists each check's message, a **Save anyway** tick and a **Why** box.
  - A hidden field lists the codes that were shown, and the tick covers only those. A new check that appears on the next try is asked about too.
  - Missing input and fixed-rule errors show as they do today. Save anyway doesn't appear until they are fixed.
- **The record's page** shows "Saved despite: <message> — <reason> (name, date)".
- **An Overrides report** on the Reports tab lists every override: the record (linked), the rule, the reason, who and when, and whether it is still in effect. It has a CSV download like the other reports.
- **The admin** runs the same `clean()`, so it respects overrides already stored. It doesn't offer Save anyway itself.
- **The four existing overrides** keep the controls the treasurer knows. From Phase 3 on, they are also recorded as overrides and listed on the report.

### Rules converted in this phase

Only the SGA Funding pages, so the mechanism is proven on one form before it spreads.

| Rule | Where | After |
|---|---|---|
| Reference not in SGA's format | `FundingRequest.clean` | Check |
| The reference's year ≠ the request's FY | same | Check |
| A budget's name must name its year | `_clean_budget` | Check |
| One budget per fiscal year | `_clean_budget` | Check. Audit every place that looks a budget up by year, so two budgets in one year work. |
| Approved lowered below what's spent | `FRLineItemForm.clean` | Check. It is just overspent, which lnldb already shows. |
| A charged line put back to Pending SGA Approval | `FRLineItemForm.clean` | Check. Audit the readers of a pending line that has spending. |
| Two budget lines with the same Request ID | `check_request_ids` | Check. Memo matching then fills neither. |
| Type locked once money depends on it | `FundingRequest.clean` | **Fixed.** Every entry would sit on a fund that draws on the other type. Way through: move the entries off first (already possible). |
| Side locked once money depends on it (request or line) | `FundingRequest.clean`, `FRLineItem.clean` | **Fixed.** Way through: Phase 5 candidate 2. |
| A line with entries can't be deleted | line formset (PROTECT) | **Fixed.** Move the entries first. |
| A budget category with no name, or a duplicate name | category formset | Missing input. Stays. |

**Every conversion includes a reader audit.** Once a check can be overridden, data that breaks it can exist. So find every piece of code that reads that data, make sure it copes, and add a test that saves the odd data and opens the pages that show it.

---

## Phase 3: entries (queue rows, the split page, the entry form, the bulk bar)

**Become checks:**
- Income whose source pays into a different fund (`source.credits_fund` disagrees), e.g. SGA paid into the wrong account.
- Money into the SGA FR or Budget fund that doesn't name the request or budget, e.g. SGA paid two requests in one deposit and didn't say how much was for each.
- Spending from the SGA FR or Budget fund that doesn't name a line, e.g. charged to a request lnldb doesn't have yet.
- A charge to a line that is Pending SGA Approval or Denied.
- A request or budget named as SGA's payment, on a fund that doesn't draw on it.
- An FR line charged on a fund that doesn't draw on requests. After this override, the request's figures and the fund's figures disagree by that amount, and the Overrides report says so.

**Already have an override, now also recorded:** Charge a different fiscal year, Settle anyway, and the Projection reason box (which keeps `audit_explanation` as its reason).

**Stay fixed.** Each refusal message names its way through:

| Rule | Way through |
|---|---|
| Entries must add up to the Workday line before it settles | Put the difference on an entry of its own (e.g. Adjustments) |
| An entry can't be $0 (DB constraint) | Nothing to record |
| An entry is income or spending, not both (DB) | Split into two entries |
| An entry links to an event or a multi-bill, not both | It would be counted twice. Pick one. |
| A refund must reverse spending, can't be a refund of itself, and can't be more than was spent | Record the part over what was spent as income, on its own entry |
| SGA's payment can't be an encumbrance | Wait for the Workday line |
| A Workday line can't be changed | Phase 5 candidate 1 |

**The queue:** `static/js/queue.js` learns a `checks` error (the queue already uses 400 JSON for Settle anyway) and shows the amber box inside the row.

**The bulk bar:** rows that trip a check are not saved and are named, with "do these one at a time". There is no bulk override, so one reason never covers rows nobody looked at. (Decision 4.)

---

## Phase 4: billing, transfers and encumbrances

**Become checks:**
- Worktag format (`1234-CC`, `123-AG`), in case Workday issues a new shape.
- ISD number format.
- An ISD already recorded on another bill (one ISD paying two bills). This needs migration `0011` to drop `unique=True` on `isd_number` for Billing and MultiBilling. When two bills share an ISD, the queue's ISD matching fills neither.
- A bill sent after today or before its bill date. A bill paid after today. An ISD created after today.
- A multi-bill percentage outside −100 to 100. A rental entered as a credit.
- A fund transfer naming a fund that isn't held in that account.
- Bill these together (mixed clients) is now also recorded.

**Stay fixed.** The way through already exists, and the refusal says it:

| Refused | Way through |
|---|---|
| An event on a multi-bill can't be billed on its own | Take it off the multi-bill |
| A multi-bill with payments can't be deleted | Link the payments to its events first |
| A paid bill can't change | Mark it unpaid first |
| An event marked No bill needed can't be billed | Undo No bill needed |
| A transfer made by Opening balances or a year-end close can't be changed here | Change it on that page |
| A transfer dated before the books start | Opening balances |
| A transfer from a fund to the same fund | Nothing to record |
| Bulk close while money is still owed | Close from the event's own page |

**Out of scope:** refusals that belong to the events app, such as a closed event. Finance doesn't change the events app without a reason recorded in the plan.

---

## Phase 5: ways through, and an odd-data test

- Go through every fixed rule and check two things: the refusal names its way through, and that way exists in the UI. Two dead ends were found where today the only way through is a shell on the server:
  1. **Remove a bad import.** A Workday line can only be removed with `hard_delete()` or the `repair_misaligned_imports` command (removed 2026-12-17). Add "Remove this line" to an unsettled line's page. It needs a permission and a reason, and it is recorded.
  2. **Change a request's side with money on it.** Today the treasurer has to move every entry off, change the side, then move the entries back. Add one action that moves them together, with a warning if any entry is in a closed year.
- **An odd-data test:** build one example of every override's odd data, open every finance page and PDF, and expect no error. Then a later change that only handles the normal case is caught.
- **A help page,** `docs/help/finance/when-things-go-differently.rst`, covering how Save anyway works, the Overrides report, and the fixed rules with their ways through.

---

## Decisions needed

| # | Question | Recommended |
|---|---|---|
| 1 | Accept `?` and `X` in both places, treated as the same? | Yes |
| 2 | Who can override? | Anyone allowed to make that change, with every override on the report. (Alternative: a separate "Override finance checks" permission for the treasurer only.) |
| 3 | Is a reason required? | Yes. One line is what tells next year's treasurer why `?.25.X` is there. |
| 4 | Can the bulk bar override? | No. Rows that trip a check are done one at a time. |
| 5 | The fixed-rule lists in Phases 2 to 4 | Strike any you want overridable anyway |
| 6 | Phase 5's two dead ends | Build both |

## Migrations

`0010_rule_overrides` in Phase 2. `0011` in Phase 4 (ISD no longer unique). Never edit a committed migration: a change needs a new one.

## Decision log

- 2026-12-01: the user agreed with every recommendation above (decisions 1 to 6 as recommended; no fixed rules struck) and said to build Phase 1.
