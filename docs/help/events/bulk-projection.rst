==================================
Creating Projection Events in Bulk
==================================

The LNLDB includes a neat little tool designed to help the Head Projectionist schedule several movies at once over a
given time period. This feature is typically used to add the upcoming weekend movies for the coming term or semester all
at once.

.. caution::
    **Permission Required:** Create projection events in bulk

    To use this tool, you must have been assigned a role that allows you to add new movies to our event
    schedule in bulk. If you do not see a `Bulk add movies` button under `Projection` > `Movies` in the navigation bar, your
    current role(s) do not grant you adequate permission.


Schedule Movies in Bulk
-----------------------

.. hint::
    This process is made for a term of weekly movies. Each week starts with Friday, Saturday and Sunday ticked, and any
    other day can be ticked too. For a single showing, create a new event as described :doc:`here <event-details>`.

To get started, go to `Projection` > `Movies` and click `Bulk add movies`. Then follow the steps below.

Step 1
^^^^^^

On the first page you will be asked to provide some basic information about the collection of movies you are about to
add, in three parts: the showings, who and billing, and when and where.

- **These showings are:** *On the movies page* for movies LNL advertises, such as LNL Films: each week gets a film
  record, ready for its poster, on the public movies page. *Not on the movies page* for showings that are only named
  events, such as the CS department's weekly movie, which gets its own rights. Choosing it asks for the **Name of the
  showings**. Type only the name, such as *CS Social Movie*, without a film; each week's film is added after it
  on the next page or later, making *CS Social Movie: Jaws*, or *CS Social Movie: TBD* until you know it.

- **Who is showing the movies?** Choose *LNL* for our own weekend movies. Nobody is billed. Each film's format is still
  added to its showings as a service.
  Choose *Another organization* when a client has asked us to show them.
- **Requester:** The one person LNL talks to about these movies. As you type, the field will automatically search our
  database and display a list of users matching your query. Select the desired person from the search results to
  continue.
- **Payer:** The organization that will be billed. This, SGA-funded, the rights and the service only appear when
  another organization is showing the movies; LNL's own bill nobody.
- **SGA-funded:** Tick this when SGA covers another organization's showings in full.
- **LNL gets the rights:** For another organization's movies. Tick it when LNL is asking the rights company, and put the
  estimate in `Rights for each film`. The organization pays what the rights cost, even when SGA covers the showing. Leave it
  unticked when they get the rights themselves.
- **Program:** The term these movies belong to, such as *C27 Films*. Each week's showings are grouped under it.
- **Location:** Where the movies will be shown. It starts as the location of the last movies added this way.
- **Service:** The projection service each movie will be billed for, at today's price list, when another organization is
  showing them. It starts empty: leave it empty if it isn't known yet, and add services on each event later.
- **Fill the dates with a term:** A button for the term on now and each of the next two (such as *C27*) fills both
  dates with that term's days of classes, from today for the term under way. The buttons come from the terms in the
  admin, so a term nobody has added yet has none.
- **Date of first movie** and **Date of last movie:** The first and last dates of the series. Type a date (such as
  8/13/2026) or pick it from the calendar. The last date's calendar opens on the first date's month, and can't be
  before it.
- **Days:** The days of the week the movies are shown, ticked on every week to start: Friday, Saturday and Sunday,
  or Tuesday for the CS movie. You can still change a week on the next page.
- **Time:** When every showing starts, such as 7:00 PM. Change a showing at another time on its event page
  afterwards.
- **Confirm them now:** If you can confirm events, the movies are made Confirmed and go straight on the calendar.

.. hint::
    There must be at least one Saturday between your selected start date and end date (inclusive). The form will
    determine how many weekends to create events for based off of the number of Saturdays in your date range.

Once you have filled out the form, click `Continue`.


Step 2
^^^^^^

.. image:: ../../_static/img/bulk-movies.png
    :align: center

The form has a row for each week in the date range from Step 1, shown by its Saturday. Each row has the film and a
tick for each day from Monday to Sunday, ticked as you chose in Step 1.

- **You know the film:** type its title, with the format if you know it, as in *Jaws in 35mm* or *Jaws (digital)*.
  The format is booked on the showings as a service, and is in their names only for film: *LNL Presents: Jaws in 35mm
  #1*, but *LNL Presents: Jaws #1* in digital. Type *SocComm Films presents: Jaws in 35mm* for another
  organization's. Each week gets a film showing of its own, so a film shown again next year has its own poster. A film
  shown before starts with the last run's blurb, rating and runtime; add the poster on its page afterwards.
- **Not chosen yet:** leave it empty. The showings are made as *Movie TBD #1*, *#2* and so on (or
  *CS Social Movie: TBD* with a name for the showings). Fill in the title later; see below.
- **No movie that week:** remove the week with the × at the end of its row, or untick all its days.

Each showing is named from its film and numbered within the week, as in *LNL Presents: Jaws in 35mm #1*, and is
attached to the film showing. Every showing is at the time you chose in Step 1.

.. note::
    There is no need to adjust the dates in the first column. Leave these fields as they are.

Once you have listed all of the movies you wish to add for the given time period, click `Submit`. You should then see a
summary of all the movies that have been added to the database. Clicking on any of these links will take you directly to
the corresponding event detail page.

Each week's showings are a group, so they are reviewed and billed together. The estimate for the rights is a rental on the
week's first showing. When the rights company sends its invoice, change it there to what they charged, before the movies are reviewed
for billing.

The movies then appear under `Projection` > `Movies`, along with every other movie, and on the event list.


Fill in the films
-----------------

Go to `Projection` > `Film showings`. Every week still waiting for its title is listed at the top, under *Waiting for
a title*, from two weeks ago on. The section only shows when a week is waiting. Type each film you know, as in *Jaws in 35mm*, and click `Save the titles`. Leave the others empty.

- A *Movie TBD* week gets a film record, and its showings are attached and renamed, as in
  *LNL Presents: Jaws in 35mm #1*. Add the poster and blurb on the film's page; it then shows on the public movies page.
- A week tagged *Not on the movies page*, such as *CS Social Movie: TBD*, is only renamed: *CS Social Movie: Jaws*.

A showing renamed by hand is no longer listed here.

`Last Modified: December 17, 2026`
