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
    This process is optimized for scheduling movies on recurring weekends (Fridays, Saturdays and Sundays). For
    individual projection events, or events taking place on weekdays, we recommend creating a new event as defined
    :doc:`here <event-details>`.

To get started, go to `Projection` > `Movies` and click `Bulk add movies`. Then follow the steps below.

Step 1
^^^^^^

On the first page you will be asked to provide some basic information about the collection of movies you are about to
add.

- **Who is showing the movies?** Choose *LNL* for our own weekend movies. Nobody is billed and no service is booked.
  Choose *Another organization* when a client has asked us to show them.
- **Requester:** The one person LNL talks to about these movies. As you type, the field will automatically search our
  database and display a list of users matching your query. Select the desired person from the search results to
  continue.
- **Payer:** The organization that will be billed. Not needed for LNL's own movies.
- **SGA-funded:** Tick this when SGA covers another organization's showings in full.
- **LNL gets the rights:** For another organization's movies. Tick it when LNL is asking the rights company, and put the
  estimate in `Rights for each film`. The organization pays what the rights cost, even when SGA covers the showing. Leave it
  unticked when they get the rights themselves.
- **Program:** The term these movies belong to, such as *C27 Films*. Each week's showings are grouped under it.
- **Location:** Where the movies will be shown. It starts as the location of the last movies added this way.
- **Service:** The projection service each movie will be billed for, at today's price list, when another organization is
  showing them. It also starts as the one used last time.
- **Date of first movie:** Enter the planned date for the first movie in the series. You may either use the included
  calendar widget or enter the date manually in ``mm/dd/yyyy`` format.
- **Date of last movie:** Enter the planned date for the final movie in the series. You may either use the included
  calendar widget or enter the date manually in ``mm/dd/yyyy`` format.
- **Confirm them now:** If you can confirm events, the movies are made Confirmed and go straight on the calendar.

.. hint::
    There must be at least one Saturday between your selected start date and end date (inclusive). The form will
    determine how many weekends to create events for based off of the number of Saturdays in your date range.

Once you have filled out the form, click `Continue`.


Step 2
^^^^^^

.. image:: ../../_static/img/bulk-movies.png
    :align: center

You should now be presented with a form containing several rows - one for each weekend in the date range you specified
in Step 1. In each row, type the film that will be showing that weekend and select the desired showing times.

- **A film already in** `Projection` > `Film showings`: type its title and that film is used. If several films share a
  title, add the year, as in *Dune (2021)*; the title alone means the one saved without a year.
- **A new film:** type its title, with the format in brackets if you know it, as in *Jaws (35mm)*. Type
  *SocComm Films presents: Jaws (35mm)* for another organization's. The film is made with just that; add its poster
  and blurb on its page afterwards.
- **Not chosen yet:** type *TBD*. The showings are made as *Movie TBD #1*, *#2* and so on. When you know the film,
  attach them to it (see :doc:`films`) and they are renamed.
- **No movie that week:** leave the row empty.

Each showing is named from its film and numbered across all of the film's showings, as in
*LNL Presents: Jaws (35mm) #3*, and is attached to the film. The possible showing times are:

- **Friday:** Friday from 8 - 11 PM
- **Matinee:** Saturday from 2 - 5 PM
- **Saturday:** Saturday from 8 - 11 PM
- **Sunday:** Sunday from 8 - 11 PM

.. note::
    There is no need to adjust the dates in the first column. Leave these fields as they are.

Once you have listed all of the movies you wish to add for the given time period, click `Submit`. You should then see a
summary of all the movies that have been added to the database. Clicking on any of these links will take you directly to
the corresponding event detail page.

Each film's showings are a group, so they are reviewed and billed together. The estimate for the rights is a rental on the
first showing. When the rights company sends its invoice, change it there to what they charged, before the movies are reviewed
for billing.

The movies then appear under `Projection` > `Movies`, along with every other movie, and on the event list.

`Last Modified: December 17, 2026`
