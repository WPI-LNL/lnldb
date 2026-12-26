Members
=======

This module maintains member training data.

How trainings work
------------------
- A **training type** (``TrainingType``) is a kind of training, such as lift or truss. Types are edited in the Django
  admin. ``external`` types are run by someone outside LNL, so a session needs no trainer.
  ``authorizes_above_stage`` puts everyone with a valid training of that type on the CPD authorization page.
- A **training** (``Training``) is one session: a type, a date, a trainer, notes, and a default expiry.
- A **trainee** (``Trainee``) is one person's record in a session. It has its **own expiry**, copied from the
  session's default when the person is recorded, and can be changed without touching anyone else in the session.
  A record can also be revoked, with a reason.
- A record is **valid** if it isn't revoked and its own expiry hasn't passed (the expiry day itself still counts). The
  session's default expiry is never used to decide validity.
- When a person has several records of one type, ``current_standing`` picks the one that counts: a valid record beats
  an invalid one; among valid ones, no expiry beats the latest expiry; among invalid ones, the most recent session.
  The training lists and the authorization page all use it.
- All three models are registered with django-reversion, so changes made through the site keep a history. In the admin a
  session's old version is put back with its people, by whoever may read why a training was revoked and the notes.

Pages and who can use them
--------------------------
Everything day-to-day is done in the site; the Django admin is only needed to add or change training types, and to
change the type of a session recorded under the wrong one.

- **Sessions** (``/db/members/training/sessions/``) lists every session, fifty to a page, and its find box looks through
  all of them; each session's page shows its details and
  everyone in it with where they stand. Both need ``members.view_training``. A name there and on the training list
  links to the profile only for someone it opens for (``accounts.perms.open_profiles``); an associate reads the
  name alone.
- **Record training** needs ``members.add_training``. Editing a session, adding people to it and taking out someone
  recorded by mistake need ``members.change_training``; deleting a session needs ``members.delete_training``. The edit page shows the
  session's type and doesn't change it.
- **One person's record** (from the session page or their profile): their expiry and *Expire now* (sets the expiry to
  yesterday) need ``members.change_trainee``; their notes need ``members.edit_trainee_notes``. Neither touches anyone
  else in the session.
- **Revoke** and **Restore** need ``members.revoke_training`` and both ask for a reason. Only a valid record can be
  revoked. Revoking records who, when and why; restoring clears that and adds one line with both reasons to the
  person's notes (``Trainee.revoke``, ``Trainee.restore`` and, for *Expire now*, ``Trainee.expire_now``).
- **Why one was revoked, and a person's notes,** are for the person themselves and whoever has
  ``members.revoke_training`` or ``members.edit_trainee_notes`` (``Trainee.tells_why``). Everyone else who can see the
  record sees that it was revoked, when and by whom.
- **The trainer check:** a session's trainer must have held a valid training of the same type on the day (an
  external type needs no trainer). When the check fails the form offers *Record anyway*, for a first session of a new
  type or a trainer whose own record isn't in the database.
- **The CPD authorization page** (``/db/members/authorization/``) needs no permission, only a signed-in account, on
  purpose: Campus Police and campus administrators open it with their own WPI accounts, which hold no LNL permissions.
  What it asks them to do is in *Club details* in the admin. The menu lists it under Training, to everyone who sees that
  tab. Its authorized callers are the active accounts in
  a group with the Officer, *Facilities Liaison* or *Authorized Caller* role (:doc:`accounts`, "Group roles"). The last
  two can each be several groups.
- Officers get all of these from ``fixtures/groups.json``; migration ``members.0008`` gives an existing Officer group
  the change and delete permissions.

Models
------
.. automodule:: members.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: members.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: members.forms
    :members:
    :undoc-members:
