=========
Deploying
=========

Production runs on Red Hat Enterprise Linux 8: Apache httpd serves the site through Passenger, which runs
``passenger_wsgi.py`` with the Python of the site's virtual environment (Python 3.12). The database is MariaDB 10.5.
Server settings, including ``DATABASE_URL``, come from the ``.env`` file in the site's folder, never from the
repository.

Only ``master`` is deployed. Work goes into ``claudes-plan``, which ``master`` gets in one deploy.


What the server needs
=====================

These come from the operating system, not from ``pip``:

- Python 3.12, with its headers (``python3.12-devel``), a C compiler, ``pkg-config`` and the MariaDB client headers
  (``mariadb-connector-c-devel``). The MySQL driver, ``mysqlclient``, is built from source on every install, and so is
  ``django-markdown-deux``, which needs no compiler. The rest install as ready-made wheels.
- Cairo and Pango, for WeasyPrint, which draws every PDF. RHEL 8 stops at Pango 1.42, which
  is why WeasyPrint is held at 52.5 in ``requirements/constraints.txt``.
- ``xmlsec1`` and ``xmlsec1-openssl``, for Microsoft (SAML) log in.


Settings a server must have
---------------------------

These go in ``.env``. Left out, the site uses values meant for a developer's machine:

- ``SECRET_KEY``: a long random value that is this server's alone. It signs sessions, password resets and the links in
  bill and survey emails, so changing it signs everyone out and ends the links already sent. With ``DEBUG`` off, neither
  the site nor ``manage.py`` starts without one, so a script or a test run started that way needs one too. A key that
  was ever in this repository, the default or the one from before 2017, is refused the same way.
- ``DEBUG=False``: otherwise an error page shows the code and the settings to whoever caused it. It also makes the
  sign-in cookies https only (``SESSION_COOKIE_SECURE`` and ``CSRF_COOKIE_SECURE``) and links in emails and calendars
  start with ``https://``, so the site has to be served over https. ``local_settings.py`` can set either cookie
  otherwise, for a test server without https.
- ``DATABASE_URL``: without it the site uses a SQLite file in ``runtime/``.
- ``EMAIL_URL``, or ``WPI_SMTP_USERNAME`` and ``WPI_SMTP_PASSWORD``: without one, emails are printed and never sent.

A new server also needs the ones for Microsoft sign-in (``SAML2_ENABLED`` and ``SAML2_IDP_METADATA_URL``), WPI's directory
(``GRAPH_API_*``), Slack (``SLACK_BOT_TOKEN``, ``SLACK_SIGNING_SECRET`` and ``SLACK_TARGET_EXEC``) and the folders
(``STATIC_ROOT``, ``MEDIA_ROOT`` and ``PRIVATE_MEDIA_ROOT``).

These are optional: ``EMAIL_TIMEOUT``, how many seconds to wait for a mail server that stops answering (20);
``STUDENT_AUTO_ID=True``, which fills in WPI IDs from WPI's directory; ``GA_ID``, the site's Google Analytics number;
and ``ALLOWED_HOSTS``, only
if the site has another address than ``lnl.wpi.edu``. What it lists goes before ``lnl.wpi.edu``, and the first one builds
full links and is the only one Markdown shows pictures from, so put ``lnl.wpi.edu`` first in it.

``SENTRY_DSN`` sends error reports to Sentry. Set it: without it a server error is only written to the server's log and
nobody is told, though the error page says the Webmaster has been informed. A report carries who was signed in (their
id, username and email), what the form they sent held, the values the code had at that moment and the last few
database queries. Sentry's own list leaves out whatever is named like a password, a key or a token, and nothing else,
so keep the Sentry project one that only the Webmaster can open.

Signing in through Microsoft (``SAML2_ENABLED``) has two more, which are right as they are unless WPI's setup changes:

- ``SAML2_WANT_ASSERTIONS_SIGNED`` (on): Microsoft has to sign the part of its answer that says who is signing in.
- ``SAML2_WANT_RESPONSE_SIGNED`` (off): it has to sign the whole answer.

If every Microsoft sign-in is refused after a change at WPI, their setup may now sign only the whole answer: turn the
second on and the first off. One is always on: with both off, in ``.env`` or in a ``SAML2_AUTH`` in
``local_settings.py``, the site asks for the first.

``python manage.py check --deploy`` lists what else a server should set. Leave its warning about ``X_FRAME_OPTIONS``: the
email previews need the site to frame its own pages.


Private files
-------------

Event and meeting files, saved event documents, sent invoices, receipts, uploaded bank exports and card access
request files are private: the site sends them itself, after checking who is asking. They belong in a folder the web
server doesn't serve. Film posters, officers' photos and pictures in Markdown are public and stay in ``MEDIA_ROOT``.
``PRIVATE_MEDIA_ROOT`` in ``.env`` names the private folder; until it is set, private files go in ``MEDIA_ROOT`` too,
and ``manage.py check --deploy`` warns about it (``data.W001``).

To move a server's files, as the user that owns the site, with a folder outside the web server's own (here
``<private>``):

.. code-block:: bash

    python manage.py private_files copy --to <private> --dry-run
    python manage.py private_files copy --to <private>
    # add PRIVATE_MEDIA_ROOT=<private> to .env, then:
    touch tmp/restart.txt
    python manage.py private_files copy             # anything uploaded in between
    python manage.py private_files check            # every file opens from the new folder
    python manage.py private_files delete-public --dry-run
    python manage.py private_files delete-public    # only copies identical to the private ones
    python manage.py private_files orphans          # files no row points at, to look through by hand

Each file keeps its path, so no row changes, and going back before ``delete-public`` is only taking the line out of
``.env``. A row whose stored name is not a path inside the folder is listed and left alone. Open an event's file, a
meeting's file and a receipt on the site before deleting the public copies. ``orphans`` looks in all five private folders (``eventuploads``, ``eventdocuments``, ``meeting_uploads``,
``access-requests`` and ``finance``).

Private folders
---------------

Once the private files have moved, the rule below no longer guards anything, but keep it: it costs nothing. Until
then, Apache must not serve the five private folders in the media folder directly (event files, saved event
documents, meeting files, card access request files and finance's files), or anyone with a file's address can
download it. If httpd serves ``/media/`` (an ``Alias`` or a link in Passenger's ``public/`` folder), add to the
site's config:

.. code-block:: apache

    <LocationMatch "^/media/(eventuploads|eventdocuments|meeting_uploads|access-requests|finance)/">
        Require all denied
    </LocationMatch>

Check afterwards that a receipt's ``/media/finance/receipts/...`` address and an event file's
``/media/eventuploads/...`` address answer 403, that *View receipt* on an entry's page and a file on an event's page
still open, and that film posters and officer photos still show.

Compressing and keeping the styles and scripts
----------------------------------------------

The site compresses its own pages. The files under ``/static/`` are Apache's to send, and unless it is told to, it sends
them as they are: about 1 MB on a first visit, which on slow wifi is most of the wait. Compressed they are about a
quarter of that. ``collectstatic`` gives each file a name that changes with what is in it, so a browser can keep one for
good. Add to the site's config:

.. code-block:: apache

    AddOutputFilterByType DEFLATE text/css text/javascript application/javascript image/svg+xml
    <LocationMatch "^/static/.+\.[0-9a-f]{12}\.[a-z0-9]+$">
        Header set Cache-Control "public, max-age=31536000, immutable"
    </LocationMatch>

Both modules (``mod_deflate`` and ``mod_headers``) come with RHEL's httpd. Check from any computer:

.. code-block:: bash

    curl -s https://lnl.wpi.edu/login/ --compressed | grep -o '/static/css/lnl-theme[^"]*'
    curl -sI --compressed https://lnl.wpi.edu<that address>

The answer has ``Content-Encoding: gzip`` and ``Cache-Control: public, max-age=31536000, immutable``.

Pages, feeds and JSON need no line here: the site compresses those itself. Fonts and pictures are compressed already.

Keeping posters and officer photos
----------------------------------

Film posters and officer photos are public and Apache sends them, with no word on how long a browser may keep one, so
each browser guesses. A poster that is replaced gets a new file name (the old file stays on the disk, so Django gives
the new one a name of its own), and a browser may keep it for a week. An officer's photo is always
``officers/<username>.webp`` and a new one takes the old one's place (``data.storage.OverwriteStorage``), so it is kept
for an hour only: someone who has just seen the old photo may see it for up to an hour more. Add to the site's config:

.. code-block:: apache

    <LocationMatch "^/media/films/">
        Header set Cache-Control "public, max-age=604800"
    </LocationMatch>
    <LocationMatch "^/media/officers/">
        Header set Cache-Control "public, max-age=3600"
    </LocationMatch>

Check with ``curl -sI`` on a poster's address from ``/films/``. The file names were read from the code and the
lifetimes worked out from them, not measured on the server.

Keeping the connection open
---------------------------

On slow wifi, opening a connection costs more than the page: two or three trips to the server before the first byte is
asked for, where a page already takes one. Apache closes a connection nobody has used for five seconds
(``KeepAliveTimeout``), so someone who reads a page and then presses a link pays for a new one nearly every time. Over
HTTP/1.1 a first visit also opens six connections to fetch the styles and scripts. HTTP/2 sends everything over the
one that brought the page. Add to the site's ``VirtualHost`` for port 443:

.. code-block:: apache

    Protocols h2 http/1.1
    KeepAlive On
    KeepAliveTimeout 60

``mod_http2`` comes with RHEL's httpd. First run ``httpd -V | grep MPM`` on the server. It should print ``event``,
which is RHEL 8's default: with ``event`` a waiting connection holds no worker, so a minute costs nothing. If it prints
``prefork``, add none of this. There every waiting connection holds a whole worker for that minute, so enough open
browsers use them all up and the site stops answering, and HTTP/2 handles one request at a time. Check from any
computer:

.. code-block:: bash

    curl -sI --http2 https://lnl.wpi.edu/login/ | head -1
    curl -sI --http1.1 -H 'Connection: keep-alive' https://lnl.wpi.edu/login/ | grep -i '^keep-alive'

The first prints ``HTTP/2 200`` and the second ``Keep-Alive: timeout=60, max=100``. Both settings were worked out from
how connections work, not measured on the server.

Scheduled jobs
--------------

Everything the site does on a schedule runs from one command, ``manage.py run_scheduled_jobs``. The server runs it
every 15 minutes, and the site works out which jobs are due and remembers when each last ran. Adding a job is a code
change (``data/jobs.py`` says how); the server is set up once.

To install it, run ``crontab -e`` as the user that owns the site and add one line, with the site's own paths:

.. code-block:: text

    */15 * * * * cd /path/to/lnldb && /path/to/venv/bin/python manage.py run_scheduled_jobs

``crontab -l`` shows what is installed. After 15 minutes, *Scheduled jobs* in the admin (under *Logs and old records*) shows when each
job last ran and what it said. Only one run goes at a time: the command keeps a lock file in ``runtime/`` (or the
folder ``JOBS_LOCK_DIR`` in ``.env`` names), which the site's user must be able to write to and no other account
should. If the command hasn't run for an hour, the admin's front page says so to superusers. A
job that fails is marked there and the others still run. Cron mails whatever a run prints to the user it runs as: a
line for each job that did something, and the error of one that failed. A weekly one that fails, or the office hours
reminder, is tried again each hour until it works; the rest wait for their next turn. A job that was stopped before it
ended (the server restarted) is marked as failed too, with "Did not finish."

.. list-table::
   :header-rows: 1

   * - Job
     - What it does
     - When
     - App
   * - ``send-meeting-notices``
     - Sends meeting notices and crew lists scheduled for a time that has come, with the events that were ticked; one
       whose meeting has started is not sent, and the Secretary is told
     - Every 15 minutes
     - ``meetings/jobs.py``
   * - ``nudge-meeting-notices``
     - Emails the Secretary's list about a General or Exec meeting (a type with *Hours of notice*) a day before its
       notice has to go, 48 hours before the meeting for 24, with none written or scheduled, once per meeting
     - Every 15 minutes
     - ``meetings/jobs.py``
   * - ``mark-events-happened``
     - Confirmed events whose end has passed become Happened
     - Every 15 minutes
     - ``events/jobs.py``
   * - ``close-events-with-no-bill``
     - Reviewed events that need no bill close, once they are over
     - Every 15 minutes
     - ``events/jobs.py``
   * - ``send-surveys``
     - Emails the post-event survey to the requester of an event that has just happened
     - Every 15 minutes
     - ``events/jobs.py``
   * - ``find-25live-events``
     - Finds the 25Live page of events with a reservation code
     - Every hour
     - ``events/jobs.py``
   * - ``send-crew-invites``
     - Emails crews' calendar entries for confirmed events, one email each: new ones, updates and cancellations (``events/invites.py``). Its first run ever records and sends nothing
     - Every 15 minutes
     - ``events/jobs.py``
   * - ``close-check-ins``
     - Closes check-ins nobody checked out of, and asks each person when they left, by email or Slack as they prefer
     - Every 15 minutes
     - ``events/jobs.py``
   * - ``report-reminders``
     - Reminds crew chiefs who owe a report, or whose event has no hours, on the days in *Event rules*: the day after it
       and weekly for three weeks
     - Every day at 9 AM
     - ``events/jobs.py``
   * - ``office-hours-reminders``
     - On the first day of classes of A, B, C and D-Term, emails everyone on exec who can set office hours to
       set theirs for it, and a week later those who still have none. One that fails is tried again each hour that day
     - Every day at 9 AM
     - ``events/jobs.py``
   * - ``events-with-no-lead``
     - Emails the confirmed events in the next week (*Event rules*) missing a crew chief: films (by their kind) to the
       Head Projectionist's list, the rest to the VP list
     - Every day at 8 AM
     - ``events/jobs.py``
   * - ``edit-summary``
     - Emails the VP list the edits to events since the last summary that it wasn't told of at once: who changed what
     - Every day at 8 AM
     - ``events/jobs.py``
   * - ``missing-payers``
     - Emails the VP list the confirmed events in the next three weeks (*Event rules*) that can be billed, aren't LNL's own, and have no
       payer and no client
     - Monday at 8 AM
     - ``events/jobs.py``
   * - ``events-to-review``
     - Emails the VP list the events that are over and still waiting for billing review, the longest over first
     - Monday at 8 AM
     - ``events/jobs.py``
   * - ``billing-digest``
     - Emails the Treasurer events ready to bill, bills that have waited too long and events ready to close
       (``manage.py billing_digest``)
     - Monday at 8 AM
     - ``finance/jobs.py``
   * - ``remind-physical-temp-ids``
     - Reminds whoever has a physical temp ID the set number of days after its request ended, and again every that many
       days until it's back
     - Every day at 10 AM
     - ``access/jobs.py``
   * - ``remind-key-rings``
     - Tells a key ring's owner who has it once it has been out the ring's set number of days, and again every that
       many days until it's checked in; not while the owner has it
     - Every day at 10 AM
     - ``access/jobs.py``

By hand, ``python manage.py run_scheduled_jobs --list`` lists them and ``--only <name>`` runs one now, due or not.
If the 15-minute run is going at that moment, ``--only`` runs nothing and says so: try again in a minute.

A new job gets a row here in the change that adds it.

The short address for check-in
------------------------------

``lnl.wpi.edu/crew`` is a redirect set on the server, not in this repository, to ``/db/events/crew/self-service/``. The
help pages and the letter to new members give it out, so it has to survive a deploy, and the page it leads to has to
keep its address.

Slack's signing secret
----------------------

Slack's event endpoint (``/slack/events/``) only answers requests signed with the Slack app's signing secret, so
``SLACK_SIGNING_SECRET`` must be in ``.env`` (Slack's app settings, *Basic Information*, *App Credentials*). Without
it every request from Slack is refused, and new members get no welcome message.


A routine release
=================

From the site's folder, as the user that owns it, with the virtual environment's Python:

.. code-block:: bash

    git pull                                       # on master
    pip install -r requirements_server.txt         # only if requirements_server.txt changed
    python manage.py migrate --plan                # read what is about to run
    python manage.py migrate
    python manage.py load_reference                # adds new rows of the club's lists; --check first to read them
    python manage.py collectstatic --noinput       # before the restart: the site reads the files' names when it starts
    touch tmp/restart.txt                          # Passenger restarts the site on its next request

Back up the database before any release that has migrations (:ref:`deploy-backup`). To roll back, check out the previous
commit, install its ``requirements_server.txt`` if it differs, and restart. A migration does not undo itself: roll it
back with ``python manage.py migrate <app> <previous migration>`` while the newer code is still checked out, before you
check out the older commit.

.. _deploy-backup:

Backing up the database, and putting it back
--------------------------------------------

As ``root``, from a folder the web server doesn't serve (``/home/lnl``, not ``public_html``). The site's own account
can't: ``mysqldump`` stops on the tablespaces, which need the ``PROCESS`` privilege (``--no-tablespaces`` gets round
that), and it may not make or drop a database to put the backup back. The file holds everybody's data, so delete it
once the release has settled.

.. code-block:: bash

    (umask 077                                     # only you can read the files; in brackets, so it ends here
     mysqldump --single-transaction -u root -p <database> > before-release.sql
     mysql -u root -p -N -e 'SHOW CREATE DATABASE <database>' > before-release.txt)
    tail -1 before-release.sql                     # "Dump completed on ...", or it stopped partway
    cat before-release.txt                         # production's says latin1 until the first release below

Take the create line in the same go as the dump, before anything changes the database: putting the backup back
makes the database again with it. Keep the ``umask`` inside the brackets. Left on in the shell, it makes every folder
``collectstatic`` creates unreadable to Apache, and the site loses Bootstrap and jQuery (found in the rehearsal).

Load it once into a database of another name, to know that it can be read, and drop that one again. Putting it back is
the same with the real name. ``<create line>`` is the ``CREATE DATABASE`` line in ``before-release.txt``. Type the first
two at the ``mysql`` prompt, since the shell reads the line's backticks as its own:

.. code-block:: text

    DROP DATABASE <database>;
    <create line>;

.. code-block:: bash

    mysql -u <account> -p <database> < before-release.sql

Always drop it first. Loaded over a database that has begun to migrate, the backup leaves the new release's tables
behind. Whatever was saved on the site after the backup is gone, so decide soon after a release.

Rehearsed on a laptop with MariaDB 10.5, on a copy of production moved partway through the migrations: every table, row
and column came back as before, in under a minute. On a VM set up like production (2026-12-29) the dump took 10
seconds and loading it 35.

.. _deploy-many-migrations:

A release with many migrations
------------------------------

Some releases can't be rolled back by migrating backward: their migrations drop tables and required columns, and the old
values are only in the backup. MariaDB keeps what was undone before a backward ``migrate`` stopped, so the database is
then neither old nor new. For such a release, on top of the steps above:

- Pick a quiet time and tell people. Comment out the scheduled jobs' line in ``crontab -e``, and take the site down in
  Apache before ``git pull``: from then until the restart the code, the environment and the tables don't match, so pages
  fail and what someone saves can be lost. In the site's ``VirtualHost``, until the restart:

  .. code-block:: apache

      RewriteEngine On
      RewriteRule ^ - [R=503,L]

  Never tried on the server. The site has a ``/maintenance/`` page, but nothing sends people to it.
- Take the backup after that, just before ``migrate``.
- If ``migrate`` stops, or the release has to be undone, don't migrate backward. Put the backup back, check out the commit
  that was live, put its virtual environment back if it changed, and restart.
- Bring the site back, and the scheduled jobs' line last.


A release that changes Python or replaces most packages
=======================================================

When the Python version changes, or when most packages move at once (the move from Django 4.2 to 5.2 is one), build a new
virtual environment instead of installing over the old one. Packages the project has dropped stay behind in an old
environment, and an install over it can leave a mix of versions no one has tested. ``<venv>`` is ``/home/lnl/env`` and the
site's folder ``/home/lnl/lnldb``: ``passenger_wsgi.py`` has both written in it, and Apache's site
(``/etc/httpd/conf.d/vhosts.conf``) has ``PassengerAppRoot /home/lnl/lnldb`` and ``PassengerPython
/home/lnl/env/bin/python``. So ``tmp/restart.txt`` in the site's folder is the file that restarts it (make ``tmp`` if it
isn't there). Never move an environment to another path to keep it: one installed from ``master``'s requirements loads
``django-ajax-selects`` through a link to its own path, and the site then fails to start. Moving it aside and back, as
below, is fine.

1. Note the commit that is live now (``git rev-parse HEAD``), take the site down in Apache
   (:ref:`deploy-many-migrations`) and back up the database (:ref:`deploy-backup`). A process that Passenger starts
   between step 2 and step 5 finds new code and no environment, and fails.
2. Check out the new release.
3. Move the old environment aside, keeping it for a rollback, and build the new one at the same path, since its scripts
   hold that path:

   .. code-block:: bash

       mv <venv> <venv>-previous
       python3.12 -m venv <venv>
       <venv>/bin/pip install --upgrade pip
       <venv>/bin/pip install -r requirements_server.txt

4. Check it before switching over:

   .. code-block:: bash

       <venv>/bin/python manage.py check
       <venv>/bin/python manage.py migrate --plan

5. ``migrate``, ``load_reference``, ``collectstatic --noinput`` and ``touch tmp/restart.txt``, as in a routine release. Then bring the site
   back in Apache.
6. Check by hand what the tests cannot (below).

To roll back: undo the migrations or, after many of them, put the backup back. Then check out the noted commit, move the
new environment away, move ``<venv>-previous`` back to ``<venv>``, and restart. Moving the environment back to its own path
makes it work again as it was. Once the release has run without trouble for a while, delete ``<venv>-previous``.


The first release of finance and the events overhaul
====================================================

This one is both of the above: the migrations that take production from ``master``'s tables to today's, collapsed into
a few for each app before the deploy (``docs/plans/dev-data.md``), and nearly every package. ``docs/plans/deploy.md``
has the decisions behind it and the longer list for afterward. It was rehearsed on 2026-12-29 on a VM set up like
production (Rocky 8, MariaDB 10.5.29, the same Apache and Passenger), from a dump of production; the times below are
that VM's. From closing the site to moving the private files took about ten minutes of commands.

Before the day:

1. Copy what is worth keeping of production's onboarding screens and custom pages out of its admin. The migration
   ``pages.0007_remove_pages`` drops both.
2. Open *Redirects* in production's admin (they are rows there, not code). Each one that leads to a page of the club's
   public website needs that page to exist: ``/workorder/`` goes to one. The letters, the emails and the new member
   wizard link to ``/contact``, ``/join-slack``, ``/bible``, ``/crew``, ``/work-announcements/``, ``/legal/privacy/`` and
   ``/legal/opt-out``. LNLDB has no such pages, so each needs one on the public website or a redirect.
3. In ``.env``, add ``SLACK_SIGNING_SECRET`` and ``SENTRY_DSN``. The code that is live now ignores them.

On the day:

4. Take out the crontab lines for ``send_start_end`` and ``scrape_ldap``, if they are there: neither command exists any
   more. On 2026-12-29 production's crontab had neither, only a commented-out line. There is no line for
   ``run_scheduled_jobs`` yet, so there is none to comment out.
5. Follow `A release that changes Python or replaces most packages`_, steps 1 to 6, with two changes.

   After the backup and before ``migrate``, as ``root``, make the database full Unicode. Production's database was
   made ``latin1``, so 22 of its tables are, and every table a migration makes would be too: a name with an emoji or a
   letter outside Western Europe (Ł, 李) could then not be saved. This sets the database's default to what its other
   tables use and converts the 22 (6 seconds):

   .. code-block:: bash

       mysql -u root -p -N lnldb2012 -e "select concat('ALTER TABLE \`', table_name, '\` CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;') from information_schema.tables where table_schema = database() and table_collation like 'latin1%'" > convert.sql
       wc -l convert.sql                                  # 22 on 2026-12-29
       (echo "ALTER DATABASE lnldb2012 CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; SET FOREIGN_KEY_CHECKS=0;"; cat convert.sql) | mysql -u root -p lnldb2012
       mysql -u root -p -N lnldb2012 -e "select count(*) from information_schema.columns where table_schema = database() and character_set_name = 'latin1'"   # 0

   And keep the site closed after ``load_reference`` until the clean-up has run and the private files have moved (step
   6), so nobody holds a grant they shouldn't and nothing is uploaded to the public folder while it is open:

   .. code-block:: bash

       python manage.py clean_production                  # lists what goes; read it
       python manage.py clean_production --apply

   It takes away the grants this release takes from Officer and the AVP group, deletes every permission no code
   defines and the ``test`` group, removes links to clients that are gone and placeholder descriptions, and drops the
   tables no code uses. It ends with rooms and extras that share a name, to merge by hand in the admin later.

   On the VM: installing the packages took 32 seconds, ``migrate`` 1 minute 44, ``load_reference`` 4 seconds, the
   clean-up 3 and ``collectstatic`` 2.

   After ``collectstatic``, check that Apache can read every static file. This release adds ``static/vendor``, and
   a folder made under a strict ``umask`` is refused (403). The second line prints the file names of any that aren't
   200; it should print nothing:

   .. code-block:: bash

       find /home/lnl/public_html/static -type d ! -perm -o+x      # nothing; if any, chmod -R a+rX the folder
       curl -s https://lnl.wpi.edu/local/login/ | grep -o '/static/[^"'"'"' )]*' | sort -u | while read u; do curl -s -o /dev/null -w "%{http_code} $u\n" "https://lnl.wpi.edu$u"; done | grep -v '^200'
6. Move the private files, which also adds ``PRIVATE_MEDIA_ROOT`` (`Private files`_), to ``/home/lnl/private_media``
   (``mkdir`` it with ``chmod 700``). On the dump of 2026-12-28, 1,426 files moved in 38 seconds. 29 rows (18 event
   files, 10 meeting files from 2023 and a ``test.txt``) name files production had already lost, so ``check`` lists
   them and stops with "29 files are missing": that is expected, and nothing to undo. After ``delete-public``, move what
   ``orphans`` lists under the public folder (uploads whose rows are gone, which Apache would still serve) out of
   ``public_html`` into a folder only ``lnl`` reads, rather than deleting them:

   .. code-block:: bash

       python manage.py private_files orphans | awk '/public_html\/media:/{p=1;next} /files no row points at/{p=0} p && /^  No row: /{sub(/^  No row: /,""); print}' > ~/orphans.txt
       (umask 077; mkdir -p /home/lnl/orphaned_uploads)
       rsync -a --remove-source-files --files-from=$HOME/orphans.txt /home/lnl/public_html/media/ /home/lnl/orphaned_uploads/
       python manage.py private_files orphans               # 0 in both folders
7. Run these, reading what each lists before running it for real. Each command's file says what it does:

   .. code-block:: bash

       python manage.py load_terms
       python manage.py import_wpi_ids                          # lists only; --save writes
       python manage.py close_finished_events --dry-run
       python manage.py clear_old_call_times --dry-run          # then without --dry-run
       python manage.py projection_cleanup list events.csv      # then "move events.csv"
       python manage.py load_analytics_choices <file> --dry-run

8. Last, add the line for ``run_scheduled_jobs`` (`Scheduled jobs`_). Its first run acts at once: it marks past confirmed
   events Happened, sends the survey for events of the last 30 days, and closes old check-ins and asks each person when
   they left.
9. Once the release has settled, take out of ``.env`` what nothing reads any more: ``AWS_S3_HOST``, ``CAS_SERVER_URL``,
   ``CCC_PASS``, ``CRYPTO_KEY``, ``RT_API_KEY``, ``SNIPE_USERNAME``, ``SNIPE_PASSWORD``, everything that starts with
   ``MDM_``, ``SPOTIFY_`` or ``TFV_``, and every ``SLACK_TARGET_`` line but ``SLACK_TARGET_EXEC``. Going back to the old code needs
   them.


Checks after a release
======================

The tests mock everything that talks to an outside service, and real WeasyPrint only runs in CI, never against the
server's own Pango. After a release that changes packages, check by hand:

- Log out, and sign in once through Microsoft after the release, with a superuser ready at ``/local/login/`` in case it
  is refused.
- Open a 2025-style event invoice, an older event's bill, a multi-bill invoice and a Funding Request Report Form with
  a PDF receipt in it (all drawn by WeasyPrint).
- Add someone who has never logged in, by picking them from WPI's directory in a people picker, and check their account
  has their WPI ID, read from the directory's ``employeeId``.
- Send a meeting notice. Set your own notices to Slack in Preferences, have someone put you on a test event's crew, and
  check that the message comes.
- Add a file to an event and open it.
- Open ``lnl.wpi.edu/crew`` on a phone: it should end at the check-in page.
- Subscribe to a calendar feed.
- Open the admin and an event's History page.
- Ask the API the same thing twice through the front web server, the second time with the first answer's ``ETag``:
  ``curl -s -o /dev/null -D - https://lnl.wpi.edu/api/v1/officers`` and then the same with
  ``-H 'If-None-Match: <the ETag it printed>'``. The second answers ``304``. Don't use ``curl -I`` here: it asks with
  ``HEAD``, and only an answer to a ``GET`` carries an ``ETag``. Every such answer also carries
  ``Cache-Control: no-cache`` (``api.views.Unchanged``), and a proxy that rewrites ETags would quietly turn this off.
  Worked out here, not yet tried on the server.
