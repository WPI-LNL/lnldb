==========================================
Categories, Rules and Settings (Treasurer)
==========================================

Most of what the finance app knows about LNL (its spend categories, its funds, which Workday codes mean what) is kept in
tables you can change yourself, without asking the webmaster for a new version of the site. They are all in the Django
admin.

.. caution::
    **Permission Required:** Admin access

    Changing these needs access to the Django admin, with permission to change the finance tables. If you can't open
    them, ask the webmaster.

-----

Where to Find Them
------------------

Open the admin and find the **Finance lists and settings** section, or type a name in *Find a list*. The tables you are
most likely to need:

==================================  ===================================================================================
Table                               What it holds
==================================  ===================================================================================
Finance configuration               The handful of settings below.
Workday funds                       The Workday funds a client can pay from, and which mark a student organization
                                    (below).
LNL spend categories                LNL's own spending categories.
Spending targets                    What exec means to spend on each category in a year. *Spending against target* on
                                    :doc:`Analytics' Money tab </help/analytics/charts>` shows spending beside it.
                                    Nothing in finance goes by it.
Spend category suggestion rules     Which Workday code or wording fills in which spend category.
Fund sources                        The funds (Legacy, SGA Budget, SGA Funding Request, SGA Mandatory Transfer) and
                                    how each one behaves.
Non-event revenue sources           The kinds of income that aren't event billing, and the fund each goes into.
Partition codes                     The two accounts, 226-AG and 315-AG, and which side each starts on.
CSV column aliases                  Other names for Workday's columns, for when Workday renames one.
Service colors                      Nothing uses these now. They colored a chart that moved to Analytics.
Books exports and imports           Every copy of the books taken, and the button that takes one (below). It is under
                                    **Finance records**.
==================================  ===================================================================================

The admin also shows funding requests, Workday lines, entries, bills and transfers, but those are changed on the finance
pages themselves. Bills, multi-bills and transfers can only be read there, unless you are a superuser: `View on site`
opens the page that changes one. Workday lines and closed years can't be changed at all.

A change there that moves a closed year's figures, a balance or a bill already sent is saved, with a warning that says
so. Every table but *Service colors* keeps its history: open a row and click `History` to see who changed it, and to put an old version back.


Finance configuration
---------------------

==================================================  ===================================================================
Setting                                             What it does
==================================================  ===================================================================
Fiscal year starts in                               July. Change it only if WPI moves its fiscal year: every line ever
                                                    recorded moves to a different year. Only a superuser can.
Past years / Future years in the picker             How many fiscal years the filter bar offers.
Warn about encumbrances within (%)                  How close an encumbrance's amount must be to a Workday line's for
                                                    the queue to warn that it is there (25). Only the warning changes.
Stretch an encumbrance by up to (%)                 How much larger than its encumbrance a charge can be and still be
                                                    covered by it, as a percent of the charge (10). A larger one is
                                                    covered in part, and the rest stays in the queue. It applies to
                                                    matches made from then on. See :doc:`encumbrances`.
Billing digest: waiting on client after (days)      How long after a bill was last sent the weekly billing digest
                                                    lists it, if the client hasn't sent the worktag (14). See
                                                    :doc:`billing`.
Billing digest: waiting on approval after (days)    How long after an ISD was created the digest lists it, if the
                                                    money hasn't arrived (21).
==================================================  ===================================================================


Workday funds
-------------

These are the funds the worktag forms offer: the client's page, the bill's worktag form and the bill itself. Each has
Workday's number, a name and an order.

- **To add one**, click `Add` and give its number (810 for 810-FD) and a name.
- **If WPI drops one**, untick `Is active`. The forms stop offering it, and the clients, events and bills that have it
  keep it.
- **If WPI renumbers one**, add the new number and retire the old one. A number in use can't be changed or deleted.
- **Student organizations' fund** marks a client that pays from it as a student organization. A client that pays from any
  other fund is a department. It is only used when the client's category doesn't say (see
  :doc:`/help/events/client-categories`), and more than one fund can have it.

.. warning::
    Ticking or unticking **Student organizations' fund** counts past years' events again too.


Spend Categories
----------------

To **add** a category, click `Add` and give it a name and a chart color. To **rename** one, just change its name:
everything in it follows.

To **retire** a category, untick `Is active`. It disappears from the dropdowns, but everything already in it
keeps it. A category with money in it, or a spending target, can't be deleted, so nothing is ever lost. A project tag is the same: tick
`Archived` when the project is over.

One tick box changes how the app treats a category: **Use for costs billed to an event**: the category a cost is
given when it is linked to one show without a category. `Event - Sub-Rental` has it.

.. warning::
    Leave the **slug** alone. It is the name links and bookmarks use, and the admin says so on the field.


Suggestion Rules
----------------

When an import warns that **no spend category rule covers** a Workday category, add a rule and every line with that
category (in the queue now and in every future import) fills itself in.

#. Under `Spend category suggestion rules`, click `Add`.
#. **Match field:** usually *Workday's own spend category*.
#. **Match how:** *Is exactly*.
#. **Pattern:** the Workday category exactly as the warning wrote it.
#. **Spend category:** the LNL category it means. Save.

**Is exactly** and **Starts with** rules are treated as facts: they fill the box in. **Contains** rules are treated as
guesses and only offer a chip, because a word in a memo is not proof of what something was. Rules matching a ledger
account by its number (*Starts with* ``71100``) catch anything more specific rules don't.


Funds, Revenue Sources and Accounts
-----------------------------------

These rarely change, and a mistake here affects every balance, so check with the webmaster first. Each fund says which
account it is **held in**, what happens to it **at year end**, whether its spending is **charged to lines of** funding
requests, of budgets or of nothing, and which Workday **fund codes** or **Tracking values** mean it. Each revenue
source can say which fund its money **goes into**; the queue then fills that fund in and warns about any other, which
you can still save.

A Workday code renamed or renumbered by WPI is fixed here, not in the code: change the code on the matching row.

Take a Copy of the Books
------------------------

**Books exports and imports** > **Export the books** downloads the whole of the books as one zip of spreadsheets (CSV files):
every Workday line and entry, funding request, encumbrance, bill and multi-bill, with each one's history and the
receipts, unless you untick either (the receipts need the permission to view uploaded receipts). Excel, Numbers or
Google Sheets
can open each file, and its README says what every column means. Keep it as private as the books: it has every client's
billing in it. Each copy taken is listed there, with who took it and when.

Bringing a copy back in (**Import a books file**) is for the webmaster, who checks it first: it only goes into empty
books, or replaces them. A receipt in the file that is a web page is kept, with a warning that names it: save it as a
PDF and attach that in its place.

`Last Modified: December 27, 2026`
