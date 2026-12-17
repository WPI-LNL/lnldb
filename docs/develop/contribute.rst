===========================
Contributing to the Project
===========================

The source code for the LNL Database project is open source and can be found on GitHub. Any current or former LNL
member is more than welcome to contribute to this project. When doing so, we ask that you familiarize yourself with
some of the best practices outlined below and let us know if you have any questions. Feel free to email lnl-w@wpi.edu
if you ever need more assistance and happy coding!


Getting Started
===============

If you haven't already, you'll want to fork the LNLDB project and clone or download your fork onto your device. Be sure
to follow the directions provided in the README file to get set up. You'll also need to switch to a new branch before
making any changes.

.. seealso::
    `LNLDB Repository on GitHub <https://github.com/WPI-LNL/lnldb>`_


Testing
=======

Before submitting new features for review, we strongly encourage writing tests for your code. All tests should pass
and cover a majority of the lines written. Pull requests that do not contain adequate test coverage are less likely to
be accepted.

We recommend writing tests for larger models and all of your views. In most cases, this is enough to provide adequate
coverage. Examples for how to write some of these test cases are provided below.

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

When writing unit tests for models, you typically only need to test the properties that you have defined for the
model (if any). In this case we are testing the ``expired`` property on a Projectionist object. We start by subclassing
``TestCase`` and override the default ``setUp()`` function to create objects that we will use frequently in our tests. In
this case, many of these tests will use an instance of ``Projectionist``, so we create a new Projectionist object.

Model Factories
^^^^^^^^^^^^^^^
Now you might notice that we also created a dummy user here using ``UserFactory``. UserFactory is one of several model
factory classes which allow you to create objects from certain models quickly. These model factories will
fill in dummy data for each required field unless otherwise specified when you create the object. The factories are
in ``events/tests/generators.py``:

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


Views
-----

Test cases for views are a bit different when compared to model test cases. They can become fairly complicated, but
fortunately there are a few shortcuts that can help make things a bit easier. Here's an example of two different test
cases used to check a couple of our more typical views:

.. code-block:: python

    from data.tests.util import ViewTestCase
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.contrib.auth.models import Permission
    from django.urls.base import reverse
    from django.utils import timezone
    from . import models
    from meetings.models import mtg_attachment_file_name

    class MeetingsViewTest(ViewTestCase):
        def setUp(self):
            super(MeetingsViewTest, self).setUp()  # Always include a call to super to take full advantage of the ViewTestCase class
            self.meeting_type1 = models.MeetingType.objects.create(name='Exec')
            self.meeting = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)
            self.meeting2 = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)
            path = models.mtg_attachment_file_name(self, "TotallyAFile.png")
            f = SimpleUploadedFile(path, b"some content")
            self.attachment = models.MtgAttachment.objects.create(name="Attachment1", file=f, author=self.user, meeting=self.meeting)

        def test_viewattendace(self):
            # By default, should not have permission to view attendance
            self.assertOk(self.client.get(reverse("meetings:detail", args=[self.meeting.pk])), 403)

            permission = Permission.objects.get(codename="view_mtg_attendance")
            self.user.user_permissions.add(permission)

            self.assertOk(self.client.get(reverse("meetings:detail", args=[self.meeting.pk])))

        def test_modify_att(self):
            # By default, should not have permission to modify attachments
            self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])), 403)

            permission = Permission.objects.get(codename="edit_mtg")
            self.user.user_permissions.add(permission)

            # Will also need view_mtg permissions for redirect
            permission = Permission.objects.get(codename="view_mtg_attendance")
            self.user.user_permissions.add(permission)

            self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])))

            # If attachment event id does not match event id throw permission denied
            self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting2.pk, self.attachment.pk])), 403)

            path = models.mtg_attachment_file_name(self, "TotallyAFile.png")
            f = SimpleUploadedFile(path, b"some content")
            valid_data = {
                "name": "Test File",
                "file": f,
                "private": True,
                "submit": "Submit"
            }

            self.assertRedirects(
                self.client.post(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk]), valid_data),
                reverse("meetings:detail", args=[self.meeting.pk]) + "#minutes"
            )

There's a lot to unpack here, so let's work our way through it from top to bottom. If you look at the import statements
you'll notice that we import ``ViewTestCase``. This is a custom test case class which we have developed to provide
shortcuts for testing views. Next, there's something called ``SimpleUploadedFile``. This is used whenever
you need to test a form with a file upload field. You'll also notice we've imported the ``Permission`` model so that we
can check that only users with the proper permissions can access a given view. Finally, when it comes to dealing with
dates and times, we import ``timezone`` rather than ``datetime``. This helps us avoid running into naive datetimes.

Next take a look at the ``setUp()`` function. We are once again overriding this function to set up some commonly used
objects for our tests, however note that the first line makes a call to super. This doesn't necessarily need to be the
first line, however it does need to be included in the setup if you intend to test permissions (which you should). The
``setUp()`` function defined by ViewTestCase creates a new user (self.user) and logs them in for you.

The first test case is for a basic view. For this view, we are only interested in ensuring that the
view can load successfully. That being said, this view requires certain permissions to access, so first we will want to
check that a user with no permissions will be denied access. After that, we add the permission(s) a user would need to
``self.user`` and try again. To check if the page loads as expected, we use the ``assertOk`` function provided by the
``ViewTestCase`` class to check for a HTTP status code of 200 (or some other code if specified).

The second test case is a bit more complex. We start out the same way we did with the first view, except in this case,
you'll notice that we have actually added two permissions for the user. This is because when the user successfully
submits the form that is presented on this page, they will be redirected to a new page (which should have its own test)
and that page requires a different permission. The next chunk handles checking that the page actually redirects when
valid data is posted.

Forms and Formsets
^^^^^^^^^^^^^^^^^^
Most views will follow a similar format to the views tested above, so you'll just need to set up and test various GET
and POST requests. When submitting form data, another thing to take note of is whether the form fields will have a
prefix or if the form will include formsets. If so, valid form data may look something more like this:

.. code-block:: python

    valid_data = {
        "main-TOTAL_FORMS": 1,
        "main-INITIAL_FORMS": 0,
        "main-MIN_NUM_FORMS": 0,
        "main-MAX_NUM_FORMS": 1000,
        "main-0-crew_chief": str(self.user.pk),
        "main-0-service": str(service.pk),
        "main-0-category": "",
        "main-0-setup_location": str(location.pk),
        "main-0-setup_start_0": timezone.now().date(),
        "main-0-setup_start_1": timezone.now().time(),
        "event_name": "Some Event",
        "description": "We want to have an event to do event things",
        "save": "Submit"
    }

.. seealso::
    For more details on formsets, check out the `Django Documentation <https://docs.djangoproject.com/en/5.2/topics/forms/formsets/>`_

It may take a bit of practice to get used to at first, but writing tests for your code will save you time in the long
run and significantly limit the number of bugs you introduce. If you're new to test driven development, now is a great
time to learn more about it! And if you are struggling with writing any of your tests, take a peek at the several tests
that have already been written for the existing code.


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
and anything that makes a phone scroll sideways. ``--as <username>`` shows the pages as someone else sees them. Look at
the pictures too: a page with no errors can still look wrong.

.. warning::
    The pictures show whatever is in your database. Never post them if that is real data, and delete them with
    ``--clean`` when you are done.

Migrations
----------

.. code-block:: bash

    .venv/bin/python tools/checks/check_migration.py

This checks the migrations you have not committed yet, or everything your branch adds with ``--base dev``. It fails if
a committed migration was edited or a model change has no migration. Then it takes the new ones forward, back and
forward again, on an empty database and on a copy of yours, and lists everything they changed.

If you edited seeded data on purpose, name the seed with ``--seed-edit finance.0002``. It then also checks that an
existing install ends up with the same rows as a new one.

Production is MySQL, so run it there as well before a migration is merged. Start a MariaDB on your own machine (see
:doc:`dev-data`) and name the database to copy:

.. code-block:: bash

    uv run --no-project --python .venv/bin/python --with mysqlclient tools/checks/check_migration.py \
        --mysql mysql://root@127.0.0.1:3307/lnldb_prod

With Claude Code
----------------

The repository has four skills in ``.claude/skills/``: ``check-page`` and ``check-migration`` run these scripts and
work through the results, ``ui-pass`` brings new or merged pages in line with the UI rules, and ``next-phase`` builds
one phase of a plan in ``docs/plans/`` and stops for review. Type
``/check-page``, for example, or ask for the job in your own words. They are plain files, so other agents can follow
them too.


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
- The debug toolbar loads only when it is installed and ``DEBUG`` is on, so it never runs in production.


Documentation
=============

Any time you make changes to the code or add a new feature, you should take some time to update the documentation
accordingly. If you're adding new models or views, you can do this simply by including block comments like this:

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
it's time to open a pull request. Branch from ``dev`` and open the pull request into ``dev``: ``master`` is production
and only receives ``dev``. Once you've opened up your pull request, our Webmaster will begin reviewing your
changes. If everything is in order, it will be merged and deployed with the next release.

Every contribution matters and we want to thank you all for your support. If at any time you get stuck or have questions
about anything that isn't covered by the documentation, we invite you to join the #webdev channel on Slack or email the
Webmaster at lnl-w@wpi.edu.
