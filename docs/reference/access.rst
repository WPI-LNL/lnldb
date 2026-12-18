Access
======

Card access: LNL's access levels in WPI's card access system, the card readers each opens, and who holds each level,
why and until when. It replaces the spreadsheet an officer kept by hand. The plan is ``docs/plans/access.md``; later
phases add the bulk request form, temp IDs, physical temp cards and the lockbox's key rings.

The pages are under People, *Access* (``/db/members/access/``).

Nothing is seeded
-----------------

Levels, readers and reasons are entered in the admin, under *Access*, and readers also by uploading the card access
report. No migration or fixture holds any of them, so no WPI detail is in the repository.

Levels and readers
------------------

An **access level** (``AccessLevel``) has its name exactly as WPI's system and reports show it, a short name for pages,
and an order. A level can **also add** another: adding someone to it adds them to that level too, in the same step,
with the reason given there (``also_adds``, ``also_reason``). Current Executive Board is set to also add Office Group
with the reason Former Exec, since the two are added together and differ only in their end dates.

A **reader** (``Reader``) has its code, where it is, its building, its schedule and the levels that open it. *Upload
the report* on the Readers page (``readers.load``) reads WPI's card access report: a header row with Category,
Building, Card Reader and Access Level, then one row per reader and level. Each level named in the file gets exactly
the file's readers; a row for a level the site doesn't have (such as the control card level) is skipped and counted.
A reader no level opens any more is listed at the bottom of the page, to delete in the admin.

Who holds what
--------------

An **access** row (``Access``) is one person on one level (one row per person and level), with:

- its **reasons** (``AccessReason``): Current Exec, Former Exec, Advisor and so on, entered in the admin. Each says how
  an end date is suggested: May 31 of the person's graduation year (their class year), a set day next year (Current
  Exec: February's last day), never, or typed in each time.
- its **end date**. Left blank on the form, it is worked out from the reasons (``models.suggest_end``): none if any
  reason never ends, otherwise the latest any reason suggests. If none can suggest one (typed in, or no class year), the
  form asks for it. It is blank only when a reason never ends, which is the advisor's case; students always have one,
  since WPI requires it.
- its **status**, following the change through the Student Activities Office: *to request*, *requested*, *active*,
  and for taking it away early *to remove*, *removal requested*, *removed*. Taking access away is only for someone
  who leaves an elected or appointed position early, or misuses their access; otherwise access simply ends on its end
  date and shows as *Ended*, with nothing to change.

The Card access page's *Show* switch has *Current* (what is held and hasn't ended, the default), *Ending soon* and
*Ended* (what ran out on its date or was taken away early). The site doesn't know election dates (interim and special
elections make any rule wrong), so *Ending soon* lists access ending in the next two months, for whoever manages access
to see who to renew.

Once saved, a row's person and level are fixed; change the reasons, end date, status or note. Every change is kept in
its history (django-reversion).

The bulk request
----------------

The Student Activities Office sends changes to WPI on its bulk request form. *Requests* (``views.request_list``) lists
the access waiting to go: every row *to request* or *to remove*. Tick the ones to send and *Make the request file*
(``bulk.make``) writes the SAO's form, one row each: the WPI ID as nine digits, first and last name, the end date and
the level's full name. The time period and the building, floor, room and reader columns stay empty, since LNL's levels
are set up in WPI's system. A removal is the same row with "Please remove this access level" in red in Notes.

Making it moves each ticked row on to *requested* or *removal requested*, and keeps the file (``AccessRequest``, in
the private store since it holds WPI IDs) with who made it and when, and a line per row (``RequestLine``) with the end
date as sent. Someone with no WPI ID on record can't be ticked, and a row sent or changed meanwhile is left out.

When WPI answers, mark each line on the request's page (``bulk.settle``): *Done* makes the access active, or removed;
*Refused* needs a reason, and puts it back to *to request* (or *to remove*) with the reason added to its note. Access
changed by hand since it was sent is left as it is, and the page says so. Requests with lines still waiting are listed
first.

Who can do what
---------------

.. list-table::
   :header-rows: 1

   * - Permission
     - What it allows
   * - ``access.view_access``
     - The Card access page
   * - ``access.add_access``
     - Add access
   * - ``access.change_access``
     - Change access, see each person's WPI ID on the lists, and make, download and mark bulk requests
   * - ``access.view_reader``
     - The Readers page
   * - ``access.change_reader``
     - Upload the card access report

The Officer group holds all five (migration ``0002`` and ``fixtures/groups.json``). Levels and reasons are changed only
in the admin, by superusers.

Models
------
.. automodule:: access.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: access.views
    :members:
    :undoc-members:
