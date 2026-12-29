==================
Data to develop on
==================

A fresh checkout's database is empty, and many pages can't be judged with nothing in them. There are two levels of
data to work with: invented data anyone can make, and a copy of production. Use the first unless only real data
answers your question.

Invented data (anyone)
======================

.. code-block:: bash

    python manage.py migrate
    python manage.py devdata
    python manage.py runserver

``devdata`` first runs ``load_reference`` (below), then adds invented rows from each app's ``devdata.py``: an account
for each role (superuser, Officer, Active, Associate, Alumni, Away, Inactive, a projectionist and a client's contact),
clients, a price list with made-up prices, events in every status with their services, crew, hours, reports and
surveys, meetings, trainings, card access, a laptop and a year of finance's books. It prints the usernames and their
one shared password. Running it again adds only what is missing, so run it after every ``migrate``. It refuses with
``DEBUG`` off, and on a database holding people, clients or events it didn't make, so it never mixes into a copy of
production. ``--public-events`` also runs ``import_real_events`` (below).

**A new model gets its sample rows** in its app's ``devdata.py``: a ``make(made)`` that finds each row by a name before
making it, and may use what earlier apps made (``made.people``, ``made.clients``, ``made.events``; the order is
``APPS`` in ``data/devdata.py``). ``data/tests/test_devdata.py`` fails on a model with no rows, unless ``NO_ROWS``
there says why (a file someone uploads, a log the site writes). The same tests run ``devdata`` twice and open every
menu entry as the sample Officer.

**Never commit real data** in a ``devdata.py``: no real person, client, event, price or figure. Rooms, services and
kinds come from the reference files and may be real.

The club's lists
----------------

``python manage.py load_reference`` gives the club's lists: rooms and buildings, services and extras (with no prices:
those are 0 until you set them, and ``devdata`` makes a sample list), kinds, client and spend categories, funds, meeting
types, officer positions, the groups and their permissions, Home's sections and quick links, the letters and the rest,
from each app's ``reference.json``. It only adds what is missing. It ends with ``load_terms``, which adds WPI's terms
from fall 2016 on and the academic days from 2026-27 on, from ``events/data/`` (see the events reference, "Terms").
``--check`` changes nothing and lists what your database lacks or has with other values.

The maintainer refreshes the reference files from a copy of production with ``tools/devdata/export.py``, which takes
only what its allow-list names and never people, clients, events, prices or history. It then compares every string it
would write with the people's names, usernames, addresses and phone numbers and the clients' names and worktags in the
copy, lists each hit without saying who matched, and writes nothing while a hit is not accepted. A hit that is public,
such as a room named after someone or a common word that is also a name, is accepted by adding its text as a line of
``tools/devdata/accepted.txt``. Read the files' diff before committing them.

Real event names, from the public API
-------------------------------------

``python manage.py import_real_events`` (or ``devdata --public-events``) imports events from the live site's public
API: the name, date and location of the events anyone may see. It needs no account, and everything it brings in is
already public. Use it to try matching memos against real event names, which is what invented names can't test. It
takes the current fiscal year unless you give ``--fiscal-year`` (or ``--start`` and ``--end``). ``--dry-run`` shows
what it would do, and ``--clear`` removes what it made. It refuses to run with ``DEBUG`` off. Run it with ``--help``
for the rest.

A copy of production (with the webmaster)
=========================================

For a migration rehearsal or a question only real data can answer, the webmaster can give you a ``mysqldump`` of
production.

.. warning::
    A production dump holds members' personal details, sessions, tokens and laptop passwords. Keep the dump and
    anything made from it inside ``runtime/``, which git ignores, and never in the repository root or a shared or
    synced folder. Never use it for screenshots, fixtures, tests or anything posted publicly: those use invented
    data. Delete it when you are done.

The scripts are in ``tools/devdata/``. Each one explains itself at the top.

1. **Load the dump into MariaDB** of the same version as production, so ``DATABASE_URL`` can point at it. A portable
   MariaDB in its own folder is enough.
2. **Check out the code production runs** in a separate worktree (``git worktree add``), and dump from there, so the
   models match the data:

   .. code-block:: bash

       python <lnldb>/tools/devdata/dumpdata_polymorphic.py --natural-foreign --natural-primary \
           --exclude contenttypes --exclude auth.permission --exclude sessions --exclude watson \
           -o runtime/prod.json

   Plain ``dumpdata`` gets events wrong. Their managers are polymorphic, so it writes no ``events.baseevent`` rows
   and every event twice, and a many-to-many link to events (multi-bills) crashes it. ``--all`` doesn't help.
3. **Clean the export** with ``clean_dump.py``. It drops or empties links to models that no longer exist, and
   removes permissions the code no longer defines. Otherwise ``loaddata`` stops on them.
4. **Make a new SQLite file at the production commit**: migrate it, ``flush`` it, then load with
   ``loaddata_quiet.py``. That pauses the search index; plain ``loaddata`` fails on it. Use
   ``--settings`` or ``DATABASE_URL`` to point at the new file, never at ``runtime/lnldb.db``.
5. **Fix the site rows.** ``migrate`` creates ``example.com`` as site 1, and production's site loads as site 2. Point
   both redirect tables at site 1 (``redirects.Redirect`` and ``data.ResizedRedirect``) before deleting site 2, since
   deleting a site deletes its redirects, then give site 1 production's domain.
6. **Check out your branch and migrate the copy.** This is the rehearsal: a migration that fails here fails in
   production. Then run ``python manage.py buildwatson``.

Moving finance work onto a copy
-------------------------------

Until finance is in production, the Treasurer's books live in a local SQLite file. ``move_finance_work.py`` moves them
into a migrated production copy. It relinks each event through the production id that ``import_real_events`` left
in its notes, or by its name when exactly one event has it. It credits every row to one local account (``--user``),
does everything in one transaction, and checks the row counts at the end. It doesn't move bills or multi-bills,
because the copy already has production's real ones. ``clear_finance.py`` empties a copy's finance tables first, if
you need to load the work some other way.
