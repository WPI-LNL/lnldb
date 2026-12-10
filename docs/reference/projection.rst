Projection
==========

This module tracks LNL's projectionists: their licence, the Projectionist in Training (PIT) levels they have passed,
and their requests for the next level. It also lists the film showings and adds a term's worth of them at once.

How it works
------------

- **Movies** (``views.movies``) lists the events with projection, upcoming or past, on the same rule as the event
  list's *Projection* choice. It needs ``events.view_events``. The events themselves belong to ``events``.
- A **projectionist** (``Projectionist``) is a member with a licence number and expiry. A licence within
  ``EXPIRY_WARNING_DAYS`` (30) of expiring shows as expiring.
- **PIT levels** (``PITLevel``) are edited in the admin, in order. Passing one is a ``PitInstance``; clearing ``valid``
  takes it away. The levels ``PP`` (past practical) and ``L`` (licensed) are looked up by short name for the PDF list.
- **PIT requests** (``PitRequest``): a member asks for a level; the Head Projectionist approves and schedules it.
- **Bulk showings** (``views.bulk_projection``): pick a contact, client, place, service and date range; then, for
  each week (by its Saturday), a film name and the showings (Friday, Saturday matinee, Saturday, Sunday). Each ticked
  showing becomes a 2019 event at that place with that service, billed in bulk to the client, and approved if asked
  and allowed. The place and service start as the last bulk showing's. The choices are the event locations and the
  Projection services in the admin.

Models
------
.. automodule:: projection.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: projection.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: projection.forms
    :members:
    :undoc-members:
