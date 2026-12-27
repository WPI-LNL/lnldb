==============================
Manage Member Training Records
==============================

Some work at LNL needs training first, such as rigging truss, using lifts and working with three-phase power. The LNLDB
keeps a record of every member's trainings.

.. seealso::
    For training rules or upcoming sessions, write to our `Technical Director <mailto:lnl-td@wpi.edu>`_.

-----

How training records work
-------------------------

A **training session** is one training on one day: its type (lift, truss, and so on), the date, who ran it, and
the people trained in it.

Each person trained in a session has their **own record** with their **own expiry date**. When a session is recorded,
everyone in it gets the session's expiry, but after that each person's date can be changed, or ended, on its own
without affecting anyone else.

A record is shown as:

- **Valid**: not revoked, and the expiry date hasn't passed (a training is still valid on its expiry day).
- **Expired**: the expiry date has passed.
- **Revoked**: taken away, usually because safety procedures weren't followed. A revoked record shows who revoked it
  and when. The person, and officers who manage trainings, also see why.

If someone has been trained in the same thing more than once, the lists show the record that counts: a valid one over
an expired or revoked one, and the one that lasts longest. With none valid, it is the most recent.

-----

View Training Records
---------------------

.. caution::
    No `People` > `Training` in the menu? You can't see training records. It takes the *Can view training*
    permission, which officers and active, away and alumni members have.

Select `People` > `Training` from the navigation bar. The row of views under the tabs offers:

- **Who is trained**: everyone with a training on record, and where they stand on each type. Each cell shows Valid,
  Expired or Revoked, and the expiry date of one that isn't revoked; click it to open the session that record came from. It starts with active
  members only. Click `Everyone trained` above the table to add alumni, associates and inactive members; each button
  says how many people it shows.
- **Sessions**: every training session, newest first. Click one to see who was trained in it.
- **Authorized for CPD**: the list given to Campus Police of who may call in for LNL and who may work above the Alden
  stage.

Use the search box above either of the first two to find a person, type or date. On `Sessions`, click `Find`: it looks
through every page of the list.

You can also see someone's trainings on their profile page, under `Trainings`.

-----

Record a Training
-----------------

.. caution::
    **Permission Required:** Can add training

    If you do not see the `Record training` button at the top right of the training pages, your role does not let you
    record trainings.

#. Select `People` > `Training`, then click `Record training`.
#. Under `Training type`, select the type of training that was performed.
#. Enter the date on which the training session was held.
#. If the training session was run by an LNL member, enter their name into the `Trainer` field and select them from
   the results. For trainings run by an outside organization (types marked as external) you may leave it blank.
#. Under `People trained`, enter the name of each person who attended and select them from the results.
#. If the training expires, enter the `Expiry` date. Everyone recorded here gets this date; you can change one
   person's later.
#. Add any notes about the session, then click `Record training`. You are taken to the new session's page.

.. note::
   If the training type isn't in the list, write to our
   `Webmaster <mailto:lnl-w@wpi.edu>`_.

.. note::
    The trainer must have held a valid record of the same training on the day of the session. If they did not, the
    form says so and offers a `Record anyway` box. Tick it only if they really were qualified to run it, for example
    for the first session of a new type of training, or a trainer whose own training isn't in the LNLDB.

-----

Change a Training Session
-------------------------

.. caution::
    **Permission Required:** Can change training (Can delete training to delete a session)

Open the session (from `Sessions`, or from the training's link on someone's profile). From its page you can:

- **Edit** the date, trainer, notes and default expiry. A session's type is shown but can't be changed here: if it was
  recorded under the wrong one, write to the `Webmaster <mailto:lnl-w@wpi.edu>`_, who can change it. A new default expiry also goes to everyone who still had
  the old one, unless you untick the box that says so; anyone whose expiry was changed on its own keeps theirs.
- **Add people** who were trained in the session but left off.
- **Remove** someone from the session who was recorded in it by mistake. To end someone's training, expire or revoke
  it instead, so the record is kept.
- **Delete** a session that was recorded by mistake. This removes everyone's record from it, and asks you to confirm.

-----

Change One Person's Training
----------------------------

These work from the session's page (in that person's row) or from the person's profile page (on the training's card).
They never affect anyone else in the session.

Edit expiry and notes
^^^^^^^^^^^^^^^^^^^^^

.. caution::
    **Permission Required:** Can change trainee (for the expiry), Edit training notes on a person (for the notes)

Click `Edit`, change the expiry date or the notes, and click `Save changes`. Notes can be edited on expired and revoked
records too.

Expire now
^^^^^^^^^^

.. caution::
    **Permission Required:** Can change trainee

Use `Expire now` when someone's training has lapsed and they need retraining, for example when they haven't used the
skill in a long time. Their expiry is set to yesterday, so the record shows as Expired straight away.

Revoke a training
^^^^^^^^^^^^^^^^^

.. caution::
    **Permission Required:** Revoke a member's training

Revoke someone's training when they don't follow safety procedures.

#. Click `Revoke` on the training.
#. Enter the reason. It is kept on their record along with who revoked it and when.
#. Click `Revoke`.

Restore a revoked training
^^^^^^^^^^^^^^^^^^^^^^^^^^

.. caution::
    **Permission Required:** Revoke a member's training

If a training was revoked by mistake, or the matter has been resolved:

#. Click `Restore` on the revoked training.
#. Enter the reason for restoring it.
#. Click `Restore`.

The record becomes valid again (unless it has expired), and a line saying when, by whom and why it was revoked and
restored is added to the person's notes.

.. tip::
    If the person was retrained, record the new training session instead of restoring the old one.

`Last Modified: December 27, 2026`
