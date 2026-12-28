Projection
==========

This module tracks LNL's projectionists: their license, the Projectionist in Training (PIT) levels they have passed,
and their requests for the next level. It also lists the film showings, adds a term's worth of them at once, and keeps
a record of each film shown with its poster (``docs/plans/films.md``).

How it works
------------

- **Films** (``views.films``) lists the films, upcoming or past, on the same rule as the event list's *Projection*
  choice: the kind, whatever services are booked. An Event with a projection service isn't one. It needs
  ``events.view_events``. The events themselves belong to ``events``.
- A **projectionist** (``Projectionist``) is a member's projection record: their license number and expiry, if they have
  one, and the PIT levels they have passed. A license within
  ``EXPIRY_WARNING_DAYS`` (30) of expiring shows as expiring. A lapsed one is no problem for an alum: only *By PIT* marks
  it, in gray, and the simple list and the PDF don't. Both lists are in order of last name (``views.BY_NAME``).
- **PIT levels** (``PITLevel``) are edited in the admin, in order. Passing one is a ``PitInstance``; clearing ``valid``
  takes it away, and nobody then lists them as having it. Bulk entry gives a level back on the row someone has already,
  with its first date. The list by PIT and the PDF tell the license and the passed practical from the other levels
  by their ``purpose`` (``PITLevel.Purpose``, filled in by migration 0020), so any level can be renamed. A level with a purpose
  is no column of the grid. Several may have the same one, the last with a purpose keeps it, and one with a purpose can't be
  deleted, nor can one somebody has passed or the membership settings name. The querysets both pages share are
  ``grid_levels``, ``holding`` and ``ALUMNI`` in ``projection/models.py``.
- **In the admin,** PIT levels are put in order in their list. Levels, projectionists and film showings (with their
  nights) can go back to an old version there. It changes no event's name or services, as nothing in the admin does.
- **PIT requests** (``PitRequest``): a member asks for a level; the Head Projectionist approves and schedules it. Only
  the person who asked, and whoever has ``projection.edit_pits``, can change or cancel a request. When the person who
  asked changes the level or the time of an approved request, it goes back to waiting for approval, unless they can edit
  PITs themselves. *Request PIT* lists a person's own open requests, with *Edit* and *Cancel*. Canceling one emails the other
  side: the Head Projectionist when the person did it, else the person. Approving a request the person changed since the
  page was opened comes back first (``data/since_opened.py``); on their own page, a time the Head Projectionist set
  meanwhile stays unless they changed it too.
- **Bulk showings** (``views.bulk_projection``): step one, in three parts (``data.forms.Section``), says whether the
  showings are on the films page (``listing``: films) or not (film showings not advertised, presented by their
  ``series`` name, which is then required and otherwise dropped; ``data-shown-for`` shows the box only for that choice),
  who is showing the films, the requester, the place, a date range, the days of the week (Friday to Sunday to start) and
  the time (the Film kind's usual start to start). Step one's term buttons (``forms.term_buttons``) fill the first and
  last dates with a term's days of classes, to the Sunday of its last week (so that weekend starts ticked like the
  rest), for the term on now (from today) and the next two, A to D, from the ``Term`` rows. Step two's heading, words
  and column (*Film* or *Title*) follow the choice. The payer, SGA-funded, the rights and the service show only for
  another organization's films, the rights estimate only with *LNL gets the rights* ticked, and the form drops them (and
  any error in them) otherwise, so nothing typed before switching reaches the events. Step two has a row for each week
  with a day in the dates (by its Saturday, written out and sent back by a hidden box; a Sunday belongs to the Saturday
  before it) with the film and a tick for each day, Monday to Sunday, ticked as step one said when the day is within the
  dates. Every showing is at step one's time, as long as the Film kind's usual start to end (three hours if it has
  none). Dates over a year apart, or in a year that can't be right, are an error (``projection.forms.MOST_DAYS``), since
  step two draws a row for every week. A week removed with its × (the formset's ``DELETE``), or with no day ticked, makes nothing. The service is
  optional, and none is booked when it is left empty. Saving goes on to the list of what was made (``?made=1``, from the
  session), so reloading it makes nothing again.

  Each week is a run (``docs/plans/films.md``, F22). A typed title makes a new film for the run
  (``film_showings.new_run``: read as an event name is read; a title shown before starts with its last run's year,
  blurb, rating and runtime, never its poster; a part too long to save is an error on its week), its showings attached
  and named from it, numbered from 1 when the week has more than one (``film_showings.night_name``: ``LNL Presents: Jaws
  in 35mm #1``, or ``LNL Presents: Jaws in 35mm`` alone). A week left empty, or typed ``TBD`` (even with a presents line
  or a format), makes placeholders, ``Film TBD #1`` and so on (``Film TBD`` alone), with no film. With a name for the
  showings (*CS Social Movie*) each run is a film showing too (``film_showings.run_for``), not advertised and with the
  name as its presents line: its events are ``CS Social Movie: Jaws``, or ``CS Social Movie: TBD`` until the title is
  known (F32). The program is picked from a dropdown, as on the event and group forms, so a mistyped name can't start a
  second one; *A new program…* in it opens a box for a new one's name, made when the showings are. Each week's showings
  go in a group under the program, if one is given, and are confirmed if asked and
  allowed. LNL's own bill nobody. A week with a film books its format (below), and step one's service is booked on
  another organization's on top, unless it is the same. Another organization's are billed to it in bulk at the default
  price list, with the showing rights, if LNL gets them, as a rental without LNL's fee on each week's first showing. The
  place starts as the usual one for films (the Film kind's), or else the last bulk showing's, and the service empty. The
  choices are the event locations and the Projection services in the admin.
- **Waiting for a title**, the top of the Film showings list for those with the bulk form's permission
  (``film_showing_list``, saved by ``film_showing_views.fill_in``, with ``film_showings.placeholders`` and
  ``film_showings.fill_in``; shown only when a week is waiting): the weeks still named as placeholders, from
  ``PLACEHOLDER_DAYS`` (14) ago on, not called off, closed or billed, one row per group. Every week gets a new film
  showing (``run_for``), its events attached as nights and renamed from it, with no number for a night alone. A ``Film
  TBD`` week's group takes the film's title. A ``<name>: TBD`` week, tagged *Not on the films page*, gets one not
  advertised with the name as its presents line, so its events are ``<name>: <title>``, and so is its group (F32). A
  placeholder renamed by hand into something else is no longer offered. Rows left empty stay as they are, and a title
  with nothing to read leaves its week and says so.
- **Film showings** (``FilmShowing``, ``film_showings.py``, ``film_showing_views.py``): one run of a film (F22, F30),
  such as Interstellar in 35mm this spring; showing it again later is a new film showing. It holds what the public films
  page says: title, year, format (one of the Projection services still offered: 16mm, 35mm, 70mm, Digital Projection),
  presents line (*LNL Presents* unless typed otherwise), poster, blurb, runtime, rating and *Advertise*. Its **nights**
  are ``Night`` rows: an event (one each, ``event.night``) and its MyWPI link. **Any kind of event can be a night.** A
  film on the quad stays an Event: attaching it books the film's format as a service (below) and changes nothing else,
  not its kind, its color, its lists or the counts of films shown, and the purple bar on a film showing's page is only
  on its Film nights. Copying an event (``events/copying.py``) copies no night, so the copy is not a night
  until it is attached. Of the events app's modules only Home (``events/home.py``) reads film showings, for its lists
  of films needing details and of coming films left off the films page.
- **The format is booked on the nights** (``film_showings.book_format``): when an event is attached, made by the bulk
  form or filled in, and, when the format is changed, swapped on the nights, taking the old one off. An event that is
  closed or billed is left as it is. A format taken off the list since stays on its film showings until another is
  chosen. Other projection services booked by hand stay, so one night can also be on 16mm.
  A night's name has the format only for a film gauge: ``LNL Presents: Jaws in 35mm #1``, but ``LNL Presents: Jaws
  #1`` in digital (``night_name``, ``is_gauge``). A typed format (*Jaws in 35mm*, *Jaws (35mm)*, *on DCP*) is read to a
  service by ``format_for``: a gauge to that gauge, anything else to digital. Migrations ``0011`` to ``0013`` read the
  old typed formats the same way.
- **Editing a film showing renames its nights** while *Rename its nights to match* is ticked (the default, on Edit only;
  ``film_showings.rename_nights``): each night not closed or billed is named from it, numbered soonest first, and a
  group named for the old title, or the event's, takes the new one, after its series if it had one. So do the showing
  rights on its bill, while they are named for the old title. Unticked, names changed by hand stay.
- **Showings, on the Films tab** (``projection.view_filmshowing``; the tab's other views, Upcoming and Past, list the
  nights) lists every film showing, those still to show first, with *Show* buttons for all of them, only those
  advertised, or only those not (``?advertised=yes`` or ``no``). Adding,
  editing and attaching take ``add_filmshowing`` and ``change_filmshowing``, and Delete ``delete_filmshowing``; deleting
  one or taking a night off it leaves the events alone. The Officer group has all four (migration 0009, renamed by
  0015, and ``fixtures/groups.json``); give them to another group, such as AHP, in the admin.
- **An event's page** has *Attach to a film showing* in its *More* menu (``film_showing_views.event_film_showing``,
  ``change_filmshowing``), a list of the film showings with a night within 60 days of the event or none yet, the one
  whose next night comes soonest first, each with the days of its nights (``forms.EventFilmShowingForm``), and a link to every film showing, newest
  first. The one it shows now is always listed. Only nights the viewer may see give their
  day or count as near. It is for an event of any kind, such as a quad film, attached where
  it is booked; a night has *Change* beside its film showing. ``film_showings.attach`` renames an event still named
  ``Film TBD``, numbered one past the highest of the film showing's nights (``next_number``) and several attached at
  once soonest first, with its group and the showing rights on its bill while they say *Film TBD* too. One closed or
  billed keeps its name. Attaching also
  settles the numbers (``settle_number``): a night alone under the film's name takes #1 when another joins it, and one
  attached alone as #1 loses it, unless it is closed or billed. The Rename box on Edit is the only other way a name is
  rewritten.
- **Both attach pages say what attaching changes** (``film_showings.ATTACH_WORDS``), and the message after it names
  what it did: the names it gave and the format it booked (``before_attach`` and ``attached_words``). A film showing's
  page says it is one run and that its title is changed there. An event's Edit form, for a night, says the same beside
  *Name*, with a link to the film showing's Edit (``events.forms.InternalEventForm2019``), since a name typed on the
  event changes neither the film nor the public films page.
- **Attach nights** finds events the person may see (``events.visibility.visible_to``) by words in the name and a range
  of days, newest first and at most 100 (``film_showings.MOST_FOUND``; the page says when it stopped there), and
  makes the ticked ones nights, moving any from another film showing. **One can be started
  from a film's page** (*Make a film showing from this event*, in its *More* menu): ``film_showings.read_name`` fills in the form from the
  event's name (``LNL Presents: Jaws on DCP`` gives *LNL Presents*, *Jaws* and *DCP*; ``(1979)`` is a year and ``#2``
  is dropped), and saving lists the events within two weeks with the same name but for the number, ticked. From an event
  still waiting for its title (*Film TBD*, or *CS Social Movie: TBD* in a series) it lists only that week's, and the title
  is left for you to type.
- **Posters** are public files in ``MEDIA_ROOT/films/``, because the films page is public. They must be images (Pillow
  checks) under 25 MB (``POSTER_MAX_BYTES``). They are drawn at 11x17 (``aspect-ratio`` with ``object-fit: cover`` on
  ``.lnl-film-showing-poster`` and ``.lnl-film-showing-thumb``), so another shape is trimmed, not stretched. Each
  upload is shrunk to fit 1100x1700 and saved as WebP (``data.images.CompressedImageField``, which officer photos use
  too, at 1000x1000); the forms take only JPEG, PNG, WebP and GIF. Production's web server serves them; with ``DEBUG``
  on, ``lnldb/urls.py`` serves ``films/`` and ``officers/`` only, so private files left in ``MEDIA_ROOT`` stay
  unserved. Every page draws the stored file, whatever size it shows it at, so a poster is fetched only as it comes
  near the screen (``loading="lazy"``), on the films page and in the list of film showings. The one exception is the
  films page's feature, the first thing on screen, which is fetched at once.
- **The public films page** (``/films/``, ``films.py``, no login): the advertised films and, of their showings, only
  those that are Public and not called off (``events.visibility.public``), so a members-only screening never appears and
  a film with none of those is left out. Films with a showing still to come are first, soonest first, listing only those
  showings, each with *Check in on MyWPI* if it has a link and starts within a week (``CHECK_IN_DAYS``). The rest follow
  under the term of their last showing (``events.terms.term_for``; its year, by the day here, where no term is typed
  in), newest first, listing all their showings, 20 films
  to a page. It shows the film's own words and each showing's day, time and place, never an event's name or client.
  Posters lead: on the first page the next film is the feature (a 320px poster beside its blurb and showings), the rest
  still to come are a grid of 200px posters with their format, rating and runtime and their showings but no blurb, and
  each past term a wall of 140px posters with the title and year. Each one, the feature too, has its presents line above
  its title. A film with no poster gets a plain title card the poster's shape. The static site's Projection page and
  site map link to it.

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

Film showing pages
------------------
.. automodule:: projection.film_showing_views
    :members:
    :undoc-members:

-----

Film showings
-------------
.. automodule:: projection.film_showings
    :members:

The films page
---------------
.. automodule:: projection.films
    :members:
