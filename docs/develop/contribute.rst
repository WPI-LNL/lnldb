===========================
Contributing to the Project
===========================

The LNL Database is open source, on GitHub, and any current or former LNL member can contribute. Read the practices
below first. Questions? Write to lnl-w@wpi.edu.


Getting Started
===============

Fork the LNLDB project, clone your fork and set it up as the README says. Make your changes on a new branch,
off ``claudes-plan``.

.. seealso::
    `LNLDB Repository on GitHub <https://github.com/WPI-LNL/lnldb>`_


Testing
=======

Write tests for new code before asking for review. Every test should pass, and they should cover most of the lines you
wrote; a pull request without them is less likely to be accepted. Tests for the larger models and for every view are
usually enough. Examples follow.

.. tip::
    When writing test cases, be sure to test multiple inputs; especially edge cases. Test both valid inputs and invalid inputs.

Run the tests with ``python manage.py test <app> --parallel 16``, or leave out the app for the whole suite. Add
``--keepdb`` while you work: the test database is then kept in ``default.sqlite3`` and later runs skip the minute of
migrations. A kept database only ever gains migrations, so delete ``default.sqlite3`` after switching to a branch that
has fewer migrations or different ones.

Tests hash passwords with MD5 (see ``lnldb/settings.py``), because the real hasher takes over a second a password and
the factories set one for every user they make.

Models
------

.. code-block:: python

    from django.test import TestCase
    from django.utils import timezone
    from events.tests.generators import UserFactory
    from . import models

    class ProjectionistModelTests(TestCase):
        def setUp(self):
            self.user = UserFactory.create(password="123")
            self.projectionist = models.Projectionist(user=self.user)
            self.projectionist.save()

        def test_expired(self):
            today = timezone.datetime.today().date()
            yesterday = today + timezone.timedelta(days=-1)
            tomorrow = today + timezone.timedelta(days=1)

            self.projectionist.license_expiry = today
            self.projectionist.save()
            self.assertTrue(self.projectionist.expired)

            self.projectionist.license_expiry = yesterday
            self.projectionist.save()
            self.assertTrue(self.projectionist.expired)

            self.projectionist.license_expiry = tomorrow
            self.projectionist.save()
            self.assertFalse(self.projectionist.expired)

A model's tests usually cover only the properties you added to it: here, ``expired`` on ``Projectionist``. The test
case subclasses ``TestCase``, and ``setUp()`` makes the objects the tests share, here a ``Projectionist``.

Model Factories
^^^^^^^^^^^^^^^
``setUp()`` also made a user with ``UserFactory``, one of the model factories. A factory makes an object quickly and
fills in every required field you don't give it. They are in ``events/tests/generators.py``:

- UserFactory
- BuildingFactory
- LocationFactory
- CategoryFactory
- ServiceFactory
- EventFactory (a 2012 event) and Event2019Factory (a current one)
- ServiceInstanceFactory
- LeadFactory (a crew chief on an event)
- CCReportFactory
- OrgFactory

The same file has ``crew_row`` (a crew row with a role and a department), and ``clear_academic_calendar`` and
``term_around`` for a test that depends on which term it is.


Views
-----

Test cases for views are a bit different when compared to model test cases. They can become fairly complicated, but
fortunately there are a few shortcuts that can help make things a bit easier. Here's an example of two different test
cases used to check a couple of our more typical views:

.. code-block:: python

    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.urls import reverse
    from django.utils import timezone

    from data.tests.util import ViewTestCase, grant

    from . import models


    class MeetingsViewTest(ViewTestCase):
        def setUp(self):
            super().setUp()  # signs in self.user, who has no permissions yet
            self.meeting_type1 = models.MeetingType.objects.create(name='Exec')
            self.meeting = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)
            self.meeting2 = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)
            f = SimpleUploadedFile("TotallyAFile.png", b"some content")
            self.attachment = models.MtgAttachment.objects.create(name="Attachment1", file=f, author=self.user,
                                                                  meeting=self.meeting)

        def test_the_meeting_page_takes_view_mtg_attendance(self):
            self.assertOk(self.client.get(reverse("meetings:detail", args=[self.meeting.pk])), 403)

            grant(self.user, "view_mtg_attendance")

            self.assertOk(self.client.get(reverse("meetings:detail", args=[self.meeting.pk])))

        def test_editing_a_file_takes_edit_mtg(self):
            self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])), 403)

            # The meeting's page, where it goes next, takes view_mtg_attendance
            grant(self.user, "edit_mtg", "view_mtg_attendance")

            self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])))

            # A file of another meeting is refused
            self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting2.pk, self.attachment.pk])), 403)

            valid_data = {
                "name": "Test File",
                "file": SimpleUploadedFile("TotallyAFile.png", b"some content"),
                "submit": "Submit"
            }

            self.assertRedirects(
                self.client.post(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk]), valid_data),
                reverse("meetings:detail", args=[self.meeting.pk]) + "#attachments"
            )

From the top: ``ViewTestCase`` is our test case for views, with shortcuts, and ``grant(user, *codenames)`` gives a user
permissions by codename. ``SimpleUploadedFile`` stands in for an uploaded file. Dates come from ``timezone``, not
``datetime``, so none of them are naive.

``setUp()`` makes the objects the tests share, and calls ``super()``: ``ViewTestCase.setUp()`` makes a user
(``self.user``) and logs them in, which every permission test needs.

The first test checks that a page loads. The page needs a permission, so the test first checks that a user without
it is refused, then gives ``self.user`` the permission and checks for status 200 with ``assertOk`` (give it another
code to expect that instead).

The second test gives the user two permissions, because posting the form redirects to another page that needs its
own (and has its own test). The rest checks that posting valid data redirects there.

A page that lists things must not ask the database more questions the longer its list is. ``assertQueriesHold`` checks
it: give it the page's address and a function that makes *n* more of its rows, and it fails if the page asks more with
five rows than with two.

.. code-block:: python

    def test_more_clients_take_no_more_queries(self):
        grant(self.user, "view_org")

        def clients(n):
            for _ in range(n):
                OrgFactory.create()
        self.assertQueriesHold(reverse("orgs:list"), clients)

When it fails, the fix is usually a ``select_related`` or ``prefetch_related`` in the view.

Forms and Formsets
^^^^^^^^^^^^^^^^^^
Most view tests follow this pattern of GET and POST requests. When posting, check whether the form's fields have a
prefix or the page has formsets. If so, the data looks more like this:

.. code-block:: python

    valid_data = {
        "occurrences-TOTAL_FORMS": 1,
        "occurrences-INITIAL_FORMS": 0,
        "occurrences-MIN_NUM_FORMS": 0,
        "occurrences-MAX_NUM_FORMS": 1000,
        "occurrences-0-name": "Load in",
        "occurrences-0-start_0": "2025-08-03",
        "occurrences-0-start_1": "02:00 PM",
        "occurrences-0-end_0": "2025-08-03",
        "occurrences-0-end_1": "05:00 PM",
    }

``TOTAL_FORMS`` is how many rows are sent and ``INITIAL_FORMS`` how many of them were already saved. A date and time is
two boxes, ``_0`` and ``_1``.

.. seealso::
    For more details on formsets, check out the `Django Documentation <https://docs.djangoproject.com/en/5.2/topics/forms/formsets/>`_

It may take a bit of practice to get used to at first, but writing tests for your code will save you time in the long
run and significantly limit the number of bugs you introduce. If you're new to test driven development, now is a great
time to learn more about it! And if you are struggling with writing any of your tests, take a peek at the several tests
that have already been written for the existing code.

What GitHub checks
------------------

Every push to ``master``, and every push to a pull request into it, runs (``.github/workflows/django-ci.yml``), on
Python 3.12 and 3.14:

- the whole test suite, with the real WeasyPrint;
- ``flake8 --select F,E722 .``: unused and undefined names, and a bare ``except``;
- ``python manage.py makemigrations --check --dry-run``: a model change with no migration.

A second job runs the whole suite on MariaDB 10.5, what production runs, on Python 3.12 only. It installs both
``requirements_server.txt`` (for the MySQL driver) and ``requirements.txt`` (for the test tools).

Nothing else runs by itself, to save the club's Actions minutes: pushes to ``claudes-plan``, where work goes, run
nothing. To test a branch on GitHub, both jobs, press *Run workflow* on the workflow's page under *Actions* and pick the branch, or run
``gh workflow run django-ci.yml --ref claudes-plan``. That is the easy way to run the suite on MariaDB, too. Run the
whole suite yourself before you open a pull request, and again after a merge.

The suite also reads the templates, styles and scripts for the rules in :doc:`front-end`. After using an icon for the
first time, add it to the small icon font, or its test fails:

.. code-block:: bash

    uv run --no-project --with fonttools --with brotli python tools/icon_font.py


Checking pages and migrations
=============================

Two things the test suite can't tell you are whether a page looks right and whether a migration is safe on a database
that already has rows in it. The scripts in ``tools/checks/`` cover those. Both copy your database and work on the
copy. They refuse to run on any other, and email, Slack and error reports are turned off.

They bring in what they need with `uv <https://docs.astral.sh/uv/>`_, so nothing is added to your virtualenv. In the
commands below, ``.venv/bin/python`` is your virtualenv's Python (``.venv/Scripts/python.exe`` on Windows).

Pages
-----

.. code-block:: bash

    uv run --no-project --python .venv/bin/python --with playwright tools/checks/check_page.py db/finance/ db/events/

This opens each page in the Chrome or Edge you already have, in light and dark mode, at desktop and phone width. It
saves a picture of each in ``runtime/checks/`` and reports error pages, JavaScript errors, files that failed to load,
and anything that makes a page scroll sideways. ``--as <username>`` shows the pages as someone else sees them. Look at
the pictures too: a page with no errors can still look wrong.

.. warning::
    The pictures show whatever is in your database. Never post them if that is real data, and delete them with
    ``--clean`` when you are done.

Migrations
----------

.. code-block:: bash

    .venv/bin/python tools/checks/check_migration.py

This checks the migrations you have not committed yet, or everything your branch adds with ``--base claudes-plan``. It
fails if a committed migration was edited or a model change has no migration. Then it takes the new ones forward, back
and forward again, on an empty database and on a copy of yours, and lists everything they changed.

A migration changes tables and moves rows production already has. It doesn't seed. The club's lists (rooms, services,
kinds, categories, groups and their grants and the rest) are in each app's ``reference.json``, which
``python manage.py load_reference`` loads after ``migrate`` (``data/reference.py`` explains the format):

- A new row goes in the reference file. A new list goes there too, with its ``Spec`` in ``tools/devdata/export.py``:
  the allow-list of the columns that may be committed, which the tests check every file against.
- A new permission for Officer goes in the Officer group's ``permissions`` in ``accounts/reference.json``. The load adds
  a missing grant to a group and never takes one away.
- Only a change to a row production already has, which the load never overwrites, is a rows migration.

The test database loads the ``everywhere`` lists by itself; the ``installs`` lists are for new installs and production,
since tests make those rows themselves. ``data/tests/test_reference.py`` fails if a migration made a reference row,
and runs ``load_reference --check --tests-only`` on the test database to fail on anything missing or different.

Records to develop on are not reference data. A new model gets invented rows in its app's ``devdata.py`` in the same
change, and a new required field a value there (:doc:`dev-data`, "Invented data"); ``data/tests/test_devdata.py``
fails until it has them, or a line in ``NO_ROWS`` says why not.

Production is MySQL, so run it there as well before a migration is merged. Start a MariaDB on your own machine (see
:doc:`dev-data`) and name the database to copy:

.. code-block:: bash

    uv run --no-project --python .venv/bin/python --with mysqlclient tools/checks/check_migration.py \
        --mysql mysql://root@127.0.0.1:3307/lnldb_prod

The whole suite on MySQL
------------------------

SQLite allows queries that MySQL refuses. A total compared with a column of its own row is one: it works in a list and
fails in ``.exists()``, which selects no columns. CI runs the suite on MariaDB for ``master`` (see "What GitHub
checks"), and for another branch only when someone presses *Run workflow*, so after a change to how finance or the event lists ask the database, run
it there yourself. It makes and drops a database of its own, ``test_lnldb``:

.. code-block:: bash

    DATABASE_URL=mysql://root@127.0.0.1:3307/lnldb uv run --no-project --python .venv/bin/python \
        --with mysqlclient --with tblib python manage.py test --parallel 8

A parallel run copies the test database with ``mysqldump`` and ``mysql``, so the MariaDB client has to be on your
``PATH``. MySQL 8's ``mysqldump`` can't read MariaDB. On a Mac with Homebrew's MariaDB Connector/C 3.4, the driver
sometimes crashes a test process (a segmentation fault in ``mysql_free_result``, in a different test each time), and the
run then waits forever with no output. ``tools/checks/mysql_suite.sh`` runs the suite in a Linux container with Debian's
driver instead, as the server and CI have. It needs Docker, and takes the MariaDB's port and then the test arguments:

.. code-block:: bash

    tools/checks/mysql_suite.sh 3307 --parallel 8

Every test passes there. A test that passes on SQLite and fails on MySQL is usually one of these: it expects the first
row to be number 1 (use the row's own ``pk``), looks for SQLite's quotes in a query, makes a name longer than its column
(SQLite doesn't check lengths), or searches for a word another test's rows also have. Otherwise look for a
``django.db.utils`` error: that is a query MySQL refuses, and a bug in the code.

With Claude Code
----------------

The repository has four skills in ``.claude/skills/``: ``check-page`` and ``check-migration`` run these scripts and
work through the results, ``ui-pass`` brings new or merged pages in line with the UI rules, and ``next-phase`` builds
one phase of a plan in ``docs/plans/`` and stops for review. Type ``/check-page``, for example, or ask for the job in
your own words. They are plain files, so other agents can follow them too.


Dependencies
============

The packages the project installs are kept in two layers.

**The lists you edit** are in the ``requirements`` folder. They name only the packages our own code uses, with no
version numbers:

- ``base.in``: what the site itself imports.
- ``server.in``: ``base.in`` plus what only production needs (the MySQL driver).
- ``dev.in``: ``base.in`` plus what developers, CI and the docs build need (test tools, the debug toolbar, Sphinx).
- ``constraints.txt``: versions the project deliberately holds back, each with a comment saying why.

**The files everyone installs from** are generated from those lists and pin the exact version of every package,
including the ones our packages depend on:

- ``requirements.txt``, from ``dev.in``. Developers, CI and Read the Docs install this.
- ``requirements_server.txt``, from ``server.in``. Production installs this.

Never edit the two generated files by hand. To add, remove or upgrade a package, change the lists and generate the
files again with `uv <https://docs.astral.sh/uv/>`_, from the top of the repository:

.. code-block:: bash

    uv pip compile requirements/dev.in --universal --python-version 3.12 -o requirements.txt
    uv pip compile requirements/server.in --universal --python-version 3.12 -o requirements_server.txt

Run as written, these keep every version that is already pinned and only add or remove what your change to the lists
needs. To move packages to their newest versions, add ``--upgrade`` (everything) or ``--upgrade-package <name>``
(one package) to both commands. Then install the result (``uv pip sync requirements.txt``, which also removes
anything the file no longer lists), run the tests, and commit the lists and the generated files together. CI installs
the same way, so it tests exactly the versions in the file.

A few rules:

- Add a package to ``base.in`` only if our code imports it or names it in ``INSTALLED_APPS``. A package that is
  needed only because another package needs it does not go in the lists; the generated files pick it up.
- Django is held to one release series in ``base.in`` on purpose. Moving to a new series is a project of its own, not
  a routine upgrade.
- If a newer version of something breaks the site, hold it in ``constraints.txt`` with a comment saying what breaks
  and what would let the hold go.
- The debug toolbar loads only when it is installed, ``DEBUG`` is on and the environment has ``DEBUG_TOOLBAR=1``, so
  it never runs in production. It is off unless asked for because it makes every page take two to three times as long.


Documentation
=============

When you change the code or add a feature, update the docs with it. A new model or view gets a docstring, like
this:

.. code-block:: python

    class NewClass(models.Model):
        """A cable LNL owns, and the case it is kept in."""
        some_field = models.CharField(max_length=100)
        ...

These comments will be added to the documentation automatically the next time it's compiled. A docstring says what
something is for and any rule it keeps, not its name again. When you change how something works, update the app's page
in ``docs/reference/`` and any help guide in ``docs/help/`` in the same change. A large change gets a plan in
``docs/plans/`` first (see the README there).

To compile the docs, go to the docs directory via the command line and run:

.. code-block:: bash

    make html

And that's all there is to it! This project's documentation is an incredibly valuable resource for both our users and
contributors like you. So help us out by doing your part to keep our documentation fresh and up-to-date.


Submitting your Code
====================

Once you've managed to write some code, verified that all the tests pass, and updated the documentation (if applicable),
it's time to open a pull request. Branch from ``claudes-plan`` and open the pull request into it: ``master`` is
production, and gets ``claudes-plan`` in one deploy. What branches come off after that isn't decided. Once you've opened
up your pull request, our Webmaster will begin reviewing your changes. If everything is in order, it will be merged and
deployed with the next release.

Every contribution matters and we want to thank you all for your support. If at any time you get stuck or have questions
about anything that isn't covered by the documentation, we invite you to join the #db-devel channel on Slack or email the
Webmaster at lnl-w@wpi.edu.
