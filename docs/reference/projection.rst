Projection
==========

This module tracks LNL's projectionists: their licence, the Projectionist in Training (PIT) levels they have passed,
and their requests for the next level. It also lists the film showings, adds a term's worth of them at once, and keeps
a record of each film shown with its poster (``docs/plans/films.md``).

How it works
------------

- **Movies** (``views.movies``) lists the movies, upcoming or past, on the same rule as the event list's *Projection*
  choice: the kind, whatever services are booked. An Event with a projection service isn't one. It needs
  ``events.view_events``. The events themselves belong to ``events``.
- A **projectionist** (``Projectionist``) is a member with a licence number and expiry. A licence within
  ``EXPIRY_WARNING_DAYS`` (30) of expiring shows as expiring.
- **PIT levels** (``PITLevel``) are edited in the admin, in order. Passing one is a ``PitInstance``; clearing ``valid``
  takes it away. The levels ``PP`` (past practical) and ``L`` (licensed) are looked up by short name for the PDF list.
- **PIT requests** (``PitRequest``): a member asks for a level; the Head Projectionist approves and schedules it.
- **Bulk showings** (``views.bulk_projection``): step one, in three parts (``data.forms.Section``), says whether the
  showings are on the movies page (``listing``: films) or not (named events only, with their ``series`` name, which is
  then required and otherwise dropped; ``data-shown-for`` shows the box only for that choice), who is showing the
  movies, the requester, the place, a date range, the days of the week (Friday to Sunday to start) and the time (the
  Movie kind's usual start to start). Step one's term buttons (``forms.term_buttons``) fill the first and last dates with a term's days of classes, for the
  term on now (from today) and the next two, A to D, from the ``Term`` rows. Step two's heading, words and column (*Film* or *Title*) follow the choice. The payer, SGA-funded, the
  rights and the service show only for another organization's movies, the rights estimate only with *LNL gets the
  rights* ticked, and the form drops them (and any error in them) otherwise, so nothing typed before switching reaches
  the events. Step two has a row for each week (by its Saturday) with the film and a tick for
  each day, Monday to Sunday, ticked as step one said. Every showing is at step one's time, as long as the Movie kind's
  usual start to end (three hours if it has none). A week removed with its × (the formset's ``DELETE``), or with no
  day ticked, makes nothing. The service is optional, and none is booked when it is left empty.

  Each week is a run (``docs/plans/films.md``, F22). A typed title makes a new film for the run
  (``films.new_run``: read as an event name is read; a title shown before starts with its last run's year, blurb,
  rating and runtime, never its poster), its showings attached and named from it, numbered from 1
  (``films.showing_name``: ``LNL Presents: Jaws in 35mm #1``). A week left empty, or typed ``TBD``, makes placeholders,
  ``Movie TBD #1`` and so on, with no film. With a name for the showings (*CS Social Movie*) the batch makes no films
  at all: its events are ``CS Social Movie: Jaws``, or ``CS Social Movie: TBD`` until the title is known (F20, F25).
  Each week's showings go in a group under the program, if one is given, and are confirmed if asked and allowed. LNL's
  own bill nobody. A week with a film books its format (below), and step one's service is booked on another
  organization's on top, unless it is the same. Another organization's are billed to it in bulk at the default price list, with
  the showing rights, if LNL gets them, as a rental without LNL's fee on each week's first showing. The place starts
  as the last bulk showing's, and the service empty. The choices are the event locations and the Projection services in the
  admin.
- **Waiting for a title**, the top of the Film showings list for those with the bulk form's permission (``film_list``,
  saved by ``film_views.fill_in``, with ``films.placeholders`` and ``films.fill_in``; shown only when a week is
  waiting): the weeks still named as placeholders, from ``PLACEHOLDER_DAYS`` (14) ago on, not called off, closed or
  billed, one row per group. The placeholder name says what to do (F25): a ``Movie TBD`` week gets a new film for the
  run (``new_run``), attached and renamed from it, and its group takes the film's title; a ``<name>: TBD`` week is
  renamed ``<name>: <title>`` and tagged *Not on the movies page*. A placeholder renamed by hand into something else is no longer offered. Rows left empty
  stay as they are, and a title with nothing to read leaves its week and says so.
- **Films** (``Film``, ``films.py``, ``film_views.py``; called *film showings* on the pages, and their showings *nights*, since each ``Film`` is one run, F22, F29): a film the club shows, with what the public movies page says
  about it: title, year, format (one of the Projection services still offered: 16mm, 35mm, 70mm, Digital Projection),
  presents line (*LNL Presents* unless typed otherwise), poster, blurb, runtime, rating
  and *Advertise*. Its showings are ``Showing`` rows: an event (one each) and its MyWPI link. **Any kind of event can be
  a showing.** A movie on the quad stays an Event: attaching it changes nothing about the event, its kind, its colour,
  its lists or the counts of movies shown, and the purple bar on a film's page is only on its Movie showings. The
  events app never imports this one, so a copied event (``events/copying.py``) is not a showing until it is attached.
- **A film's format is booked on its showings** (``films.book_format``): when an event is attached, made by the bulk
  form or filled in, and, when the format is changed, swapped on the showings, taking the old one off. An event that is
  closed or billed is left as it is. Other projection services booked by hand stay, so one night can also be on 16mm.
  A showing's name has the format only for a film gauge: ``LNL Presents: Jaws in 35mm #1``, but ``LNL Presents: Jaws
  #1`` in digital (``showing_name``, ``is_gauge``). A typed format (*Jaws in 35mm*, *Jaws (35mm)*, *on DCP*) is read to a service by
  ``format_for``: a gauge to that gauge, anything else to digital. Migrations ``0011`` to ``0013`` read the old typed
  formats the same way.
- **Editing a film renames its showings** while *Rename its nights to match* is ticked (the default, on Edit only;
  ``films.rename_showings``): each showing not closed or billed is named from the film, numbered soonest first, and a
  group named for the old title, or the event's, takes the new one. Unticked, names changed by hand stay.
- **The Film showings tab** (``projection.view_film``) lists every film, those still to show first. New, Edit and attaching take
  ``add_film`` and ``change_film``, and Delete ``delete_film``; deleting a film or taking a showing off it leaves the
  events alone. The Officer group has all four (migration 0009 and ``fixtures/groups.json``); give them to another
  group, such as AHP, in the admin.
- **An event's page** has *Attach to a film* (``film_views.event_film``, ``change_film``), a list of every film, for an
  event of any kind, such as a quad movie, attached where it is booked; a showing has *Change* beside its film.
  ``films.attach`` renames an event still named ``Movie TBD`` from its film; no other name is ever rewritten.
- **Attach nights** (the pages say *nights* for showings) finds events the person may see (``events.visibility.visible_to``) by words in the name and a
  range of days, newest first, and makes the ticked ones showings, moving any from another film. **A film can be
  started from a movie's page** (*Make a film showing from this event*): ``films.read_name`` fills in the form from the event's
  name (``LNL Presents: Jaws on DCP`` gives *LNL Presents*, *Jaws* and *DCP*; ``(1979)`` is a year and ``#2`` is
  dropped), and saving lists the events within two weeks with the same name but for the number, ticked.
- **Posters** are public files in ``MEDIA_ROOT/films/``, because the movies page is public. They must be images (Pillow
  checks) under 25 MB (``POSTER_MAX_BYTES``). They are drawn at 11x17 (``aspect-ratio`` with ``object-fit: cover`` on
  ``.lnl-film-poster`` and ``.lnl-film-thumb``), so another shape is trimmed, not stretched. Each upload is shrunk to
  fit 1100x1700 and saved as WebP (``data.images.CompressedImageField``, which officer photos use too, at 1000x1000);
  a file Pillow can't read is kept as it came. Production's web server serves them; with ``DEBUG`` on,
  ``lnldb/urls.py`` serves ``films/`` and ``officers/`` only, so private files left in ``MEDIA_ROOT`` stay unserved.
- **The public movies page** (``/movies/``, ``movies.py``, no login): the advertised films and, of their showings, only
  those that are Public and not called off (``events.visibility.public``), so a members-only screening never appears
  and a film with none of those is left out. Films with a showing still to come are first, soonest first, listing only
  those showings, each with *Check in on MyWPI* if it has a link and starts within a week (``CHECK_IN_DAYS``). The rest follow under the term of their last showing
  (``events.terms.term_for``), newest first, listing all their showings, 20 films to a page. It shows the film's own
  words and each showing's day, time and place, never an event's name or client. Posters lead: on the first page the
  next film is the feature (a 320px poster beside its blurb and showings), the rest still to come are a grid of 200px
  posters with their format, rating and runtime and their showings but no blurb, and each past term a wall of 140px posters with the title and year. A film
  with no poster gets a plain title card the poster's shape. The static site's Projection page and site map link to it.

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

-----

Film pages
----------
.. automodule:: projection.film_views
    :members:
    :undoc-members:

-----

Films
-----
.. automodule:: projection.films
    :members:

The movies page
---------------
.. automodule:: projection.movies
    :members:
