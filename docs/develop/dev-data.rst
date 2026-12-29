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
``DEBUG`` off, and on a database holding more than 50 people, clients or events it didn't make, so it never mixes into
a copy of production. Your own account and the events you try the site with are fine. ``--public-events`` also runs ``import_real_events`` (below).

**A new model gets its sample rows** in its app's ``devdata.py``: a ``make(made)`` that finds each row by a name before
making it, and may use what earlier apps made (``made.people``, ``made.clients``, ``made.events``; the order is
``APPS`` in ``data/devdata.py``, where a new app's name goes too). A new required field needs a value there, or
``devdata`` stops. ``data/tests/test_devdata.py`` fails on a model of any app in the repository with no rows, unless
``NO_ROWS`` there says why (a file someone uploads, a log the site writes). The same tests run ``devdata`` twice and
open every menu entry as the sample Officer.

**A list or a record?** A row the club keeps and edits in the admin, which a new install needs (a room, a kind, a
category, a group's grants), is a club's list: it goes in the app's ``reference.json`` (below), never in
``devdata.py`` and never in a migration. A row that stands for something that happened or someone (an event, a
person, a bill, a meeting) is a record: production has its own, and a development database gets invented ones from
``devdata.py``.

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

**Adding to the lists by hand.** A new row goes straight in the file. A new list also needs its ``Spec`` in
``export.py``, the allow-list: which columns are committed and which identify a row; ``data/tests/test_reference.py``
fails on a file that holds anything else. Production gets a new row at the next deploy's ``load_reference``. An export
run before that would leave the row out, so in the diff, keep any row the branch added that production doesn't have
yet.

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

**The exec copy** is the dump taken through deploy day and made into a SQLite file, by one script. Start a MariaDB of
production's version (the "whole suite on MySQL" part of :doc:`contribute` says how, in Docker), put its ``mysql``
client on your ``PATH``, and from the top of the repository, at the code the copy is for:

.. code-block:: bash

    uv run --no-project --python .venv/bin/python --with mysqlclient tools/devdata/exec_copy.py \
        runtime/<the dump>.sql runtime/exec-copy.db --mysql mysql://root@127.0.0.1:3307

It loads the dump into a database of its own there, runs ``migrate``, ``load_reference`` and
``clean_production --apply`` as the deploy does (a rehearsal: what fails here fails in production), then copies every
table into the new file with the same ids. Sessions and API tokens are left out, and laptop passwords, every password
and any history of accounts and laptops are emptied, so exec makes an account to sign in with:
``python manage.py createsuperuser``. Hand the file on privately and delete it, and the dump, when done. It took under
a minute on the dump of 2026-12-28.

The script makes its database ``utf8mb4``, but production's is ``latin1``, so it doesn't rehearse the character set step
of the first release (``deploy.rst``), and a problem that only shows on a ``latin1`` database won't show here. To load a
dump into MariaDB as production has it, make the database first with the line ``SHOW CREATE DATABASE`` gives on
production. The full rehearsal is on the VM (``deploy.rst``, "Rehearsing on the VM").

``dumpdata_polymorphic.py``, ``clean_dump.py`` and ``loaddata_quiet.py`` are the older way, through a ``dumpdata``
export loaded at production's own commit. Each says at its top how it is used.

Moving finance work onto a copy
-------------------------------

Until finance is in production, the Treasurer's books live in a local SQLite file. ``move_finance_work.py`` moves them
into a migrated production copy. It relinks each event through the production id that ``import_real_events`` left
in its notes, or by its name when exactly one event has it. It credits every row to one local account (``--user``),
does everything in one transaction, and checks the row counts at the end. It doesn't move bills or multi-bills,
because the copy already has production's real ones. ``clear_finance.py`` empties a copy's finance tables first, if
you need to load the work some other way.
