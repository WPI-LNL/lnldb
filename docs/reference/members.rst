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
- All three models are registered with django-reversion, so changes made through the site keep a history.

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
