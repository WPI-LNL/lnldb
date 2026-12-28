Meetings
========

LNL's meetings: when and where, attendance, agenda, minutes and files, the notices and crew lists emailed from them,
calendar invites, and each term's weekly meetings.

How it works
------------

- **Add and Edit** use one page, ``site_tmpl/meeting_form.html`` with ``meetings.forms.MeetingAdditionForm``: Type,
  Location, Date, Start and End. The stored ``datetime`` and ``duration`` are worked out from those. Picking a type
  fills the start, room and length (``meetings.forms.meeting_defaults``): from the type's weekly meeting in the term
  the date falls in, if it has one (see below), moving an untouched date to its next weekday and offering the term's
  last day of classes as *Until*; otherwise from the type's last meeting. Between terms it uses the next term's
  weekly meeting, which moves an untouched date to that term's first meeting day. A form sent back says at its top how
  many boxes need fixing and in which parts (``partials/_form_refused.html``).
- **Repeat** (Add only) makes a meeting each week or every two weeks until a date. The page lists the dates and any
  can be unticked, and a date someone unticked stays unticked when the form comes back with an error. It makes at most
  ``REPEAT_LIMIT`` (30) meetings, the first included, all in one transaction, each with its own invite. The page's
  script is ``static/js/meeting-form.js``; the form tells it how many dates to list (``data-repeat-most``).
- **Clashes:** Add refuses a meeting of the same type at one of the same times, unless *Add anyway* is ticked, so
  sending the form twice doesn't make every meeting twice.
- **Invites** (``meetings.views.send_invite``) go to each subscriber as a separate message that names only them, so no
  one sees the other recipients (Outlook shows every ``ATTENDEE`` in a shared invite). A subscriber has the meeting's
  kind ticked in Preferences, or *Every kind of meeting* (``UserPreferences.meeting_invites_all``), which takes in kinds
  made later. A deactivated account gets none. Someone who may not see meetings (``meetings.view_mtg``) gets them only
  for kinds on the public calendar (``MeetingType.public_calendar``), without the agenda. Nothing is sent when nobody is
  subscribed. Add sends them after the meetings are saved, over one mail connection (``meetings.views.send_invites``);
  if a send fails, the meetings stay and the page warns which ones got no invite. An address the mail server refuses,
  or one that can't be written out at all (``name@``), is logged and left out, and the rest still go. An invite's times
  are in UTC (``events.cal.generate_ics``), the same for a meeting just saved as for one read back, so the file names no time
  zone it would have to describe. A meeting that is already over sends nothing when it is added, corrected
  or deleted. Saving a new date, time or room sends an update.
  A new type tells nobody unless *Email about the new type* is ticked (``_send_retyped``): then those who only get the new
  type's invites get one, those who only got the old type's get a cancellation, and those who get both an update.
  A meeting that also moved, with the box left unticked, sends its update to those who had the old type's invites, whose
  calendars hold the old time, and nothing to the new type's. ``DeleteMeeting.form_valid`` sends the cancellation, so a
  meeting is deleted only by posting that form.
  Calendar files carry a link back to the page (``events.cal.generate_ics``, shared with events).
- **Closed minutes and closed files** need ``meetings.view_mtg_closed`` everywhere: on the meeting's page and its
  edit form, in search, to open, change or remove a file, and in the admin, which leaves them out for anyone else. The
  django-watson index (``apps.py``), which nothing uses, holds meetings without their closed minutes.
- **Minutes are taken on the page.** On Edit meeting, the agenda, open minutes and closed minutes each save themselves
  three seconds after the last key (``views.autosave``, ``static/js/minutes_autosave.js``, ``forms.MinutesEditor``),
  with a line under the box saying when, so the Secretary can type them during the meeting. Members see what is saved
  as it is saved. A box someone else changed since the page was opened is refused and the line says so; the rest of the
  page still saves with *Save changes*, which doesn't count what the page saved itself as someone else's change: each
  save hands back the box's new mark, which the page keeps in its hidden ``opened`` box (``data.since_opened``), so two
  pages open at once in one browser don't mistake each other's saves. Saving as you type leaves no history; *Save changes* adds it. Closed minutes save this way
  only for those who may read them. Add meeting has no saving as you type, since there is no meeting yet.
  The meeting's own page fetches its agenda and minutes again every ten seconds while it is on screen
  (``views.notes``, ``static/js/meeting-notes.js``, as the pull list does), so people following along see the minutes
  as they are saved, with *Updated at* under them. Closed minutes come only to those who may read them.
- **A file's own page** (``forms.MtgAttachmentEditForm``) renames it, replaces it, and opens or closes it.
  It names the file as it was uploaded, as a link to its download page, never by where it is stored, and an empty file
  box keeps the file. A replacement can be as large as a file added on the meeting's form (20 MB), and no larger.
- **Events in notices** always pass through ``meetings.models.notice_events``, which keeps only Public events that are
  not called off (one called off and then billed for its costs still counts as called off), and drops tests. A bill
  out, or being closed, takes no event out of a notice. The notice pickers use it, and so do saved notices when they are
  drawn again, in the email, on its web version and on the meeting page's *Emails* tab. That page's *Events* tab goes
  by who is looking instead (``events.visibility.visible_to``). The pickers offer only events that are Confirmed,
  Happened or Reviewed, from 4 days before the meeting to 9 days after it for a notice and 17 for a crew list
  (``notices.offered``).
- **Notices sent now or at a set time** (``meetings/notices.py``): both notice forms have *Send now* and *Schedule*,
  with the time set to 8 hours before the notice its type needs (``notices.default_send_at``: 32 hours before the
  meeting for 24 hours' notice, and for a type that needs none). A scheduled notice keeps its time in ``send_at`` and shows on the
  meeting page as *Scheduled*, with *Edit* and *Cancel*, until the ``send-meeting-notices`` job sends it (within 15
  minutes of its time). The job first takes it off the list (``send_at`` emptied), so a run cut short can't send it
  twice, and puts it back if sending fails; the rest that are due, notices and crew lists alike, still go in that
  run. Saving or canceling a waiting notice takes it the same way before it is
  changed, sent or deleted, so a notice the job has just taken answers 404 there and goes once. *Send now* joins the same list
  when the mail server can't be reached. Once
  the meeting has started it stops trying: the notice is recorded as not sent, the meeting page shows *Not sent*, and
  the Secretary's list is emailed, so a time less than 15 minutes before the meeting (``notices.SENT_EVERY``), which the
  job could miss, or after it starts is refused. A crew list may be set for after its meeting, and is tried for a day past
  its time instead (``notices.last_try``). One with no events ticked asks first, with a box to send it anyway. A notice goes with the events that were
  ticked, as they are when it sends; to change which, edit it. A crew list's ``sent_at`` is when it went, and a meeting
  notice's sends are in ``AnnounceSend``. The time starts blank when that has passed. Moving a
  meeting (*Edit*, or moving a term's meetings) doesn't change a waiting notice, which was written with the old day and
  time, so it warns with a link to the notice (``notices.warn_after_moving``). One that already went out can't be changed, so
  moving its meeting warns with a link to write a new one, and the meeting's delete page says the same first
  (``notices.already_out``).
- **A notice's web page** needs no login, nor does its *Add to calendar* (``emails.views.meeting_calendar``), found by the
  same unguessable id. The file has the meeting's name, place and times and a link back to that page. The members' file,
  ``meetings:invite``, still needs ``meetings.view_mtg``.
- **The Meetings page** keeps a meeting under *Coming up* until it ends, its start plus its length. Every meeting has a
  length, an hour unless set.
- **A new notice's defaults:** it goes to the mailing list ticked *Default* in the admin
  (``TargetEmailList.is_default``, LNL General Body; ticking one unticks the other); the events from the meeting on start ticked and those before it
  don't; each event is offered with its day before its name, since a film's nights share a name; and a meeting notice's
  subject and message start from its letter (:doc:`emails`). Lists are made only in the admin, never by code. Ticking
  *Default* on one there unticks it on the one before.
- **Hours of notice:** the bylaws ask for a meeting notice so many hours before some types of meeting:
  ``MeetingType.notice_hours`` (*Hours of notice* in the admin, blank for none), 24 for General and Exec. Every sentence
  about it reads the type's number (``MeetingType.notice_words``). A notice for one that goes out later is saved and
  sent with a warning, never refused. A crew list is not that notice, and often goes after the meeting: its form and
  page say nothing of it. A day before the notice has to go (48 hours before the meeting, for 24), if none is written
  or scheduled, the ``nudge-meeting-notices`` job emails the Secretary's list (in *Club details*) once
  (``Meeting.notice_nudged``), and again if the meeting is put off past that. ``notices.without_notice`` finds those
  meetings, for the job and for Home.
- **In the admin,** notices, crew lists and the log of sends are read only: one added there would look sent and never
  go. A meeting's type, day and room are found by typing them. A meeting has no old versions to put back, since one
  would keep a copy of closed minutes; its type and the mailing lists have.
- **Active members**: the meeting page says "N of M active members came" once someone has signed in, and the list has
  an Active members column.
  "Active" means someone is in the Active group *today*, because group history is not kept. A name in the list of who
  came links to the profile only for someone it opens for (``accounts.perms.open_profiles``): someone new who signed in
  before becoming a member is named without a link, except to whoever may open every profile.
- **Attendance picker** (``accounts.lookups.AttendeeLookup``, registered as ``Attendees``) matches first and last
  names. It falls back to nicknames and usernames only when no name matches, and then to WPI's directory.

Who can do what
---------------

.. list-table::
   :header-rows: 1

   * - Permission
     - What it allows
   * - ``meetings.list_mtgs``
     - The Meetings page
   * - ``meetings.view_mtg_attendance``
     - A meeting's page: attendance, agenda, open minutes, the names of its open files, the emails sent and the
       events around it
   * - ``meetings.view_mtg``
     - Download a meeting's open files, and its calendar file
   * - ``meetings.view_mtg_closed``
     - Closed minutes and the names of closed files. Downloading one needs ``meetings.view_mtg`` too, and changing them
       ``meetings.edit_mtg``
   * - ``meetings.create_mtg``
     - Add meeting
   * - ``meetings.edit_mtg``
     - Edit and delete a meeting, take attendance, and change or remove its files. Deleting one with closed minutes or
       closed files takes ``meetings.view_mtg_closed`` too, on the site and in the admin
   * - ``meetings.send_mtg_notice``
     - Write, schedule, change and cancel notices and crew lists

Setting each term's meetings has its own permissions (:doc:`accounts`, "The Secretary page").

Each term's weekly meetings
---------------------------

``TermMeeting`` says when and where one type of meeting is held every week of one term: the term, the meeting type, a
weekday, a start and an end, and the room (an ``events.Location`` available for meetings), with at most one row per
term and type. The room can be empty while the time is known and the room isn't booked yet. The Secretary sets them on
the Secretary tab's *Terms and meetings* (``accounts/secretary.py``, see :doc:`accounts`), which also shows the rooms
still to book (``meetings/terms.py``):

- A meeting type is **public** when it has a ``public_name``, such as "General Body Meetings (GBMs)", set in the admin
  with a ``public_order``. General and Exec have one from migration 0005. A public type also gets its own box in the
  calendars' *Meetings* menu; the rest share *Other*.
- Apart from that, ``public_calendar`` (*On the public calendar*, ticked for every type, migration 0007) says whether a
  type's meetings are on the public calendar and in the public ``.ics`` feed (``events.entries.meetings(public=True)``).
  Unticking one keeps it to members.
- **Who reads them:** ``public_meetings`` is the public types' rows in the term now (``events.terms.term_now``: the
  term whose classes are on, or between terms the next, so over the summer A-Term's). The welcome email (the
  ``welcome`` letter in ``emails/letters.py``, filled by ``letters.welcome_values`` and sent when someone is made an
  Associate) lists them, with "room to be announced" for a room
  not booked yet, and with none set points to the website's contact page instead of naming an old room. The API's
  ``/api/v1/meetings`` (``api.views.MeetingViewSet``, no login) gives them to the club's website, each with its public
  name, weekday, times, ``when``, room and building (empty until booked) and the term's code and days of classes;
  ``?term=C27`` asks for another term, and nothing set is a 204. The website's ``assets/js/site.js`` (``getMeetings``)
  lists them on the contact page and names the first in public order, the GBM, on the join and about pages; until the
  API answers, or if it fails, those pages keep words that name no day or room.
- **Rooms to book** (``rooms_to_book``) lists every A to D-Term with classes in the next six months (``BOOK_AHEAD``)
  that has a public type with no row or no room, and says when WPI's terms aren't typed in that far ahead. Six months
  covers booking A and B-Term over the summer and C and D-Term during B-Term. It is a warning, not a block.
- **Same as last term** starts a term with no meetings from the rows of the last earlier term that has any
  (``earlier_with_meetings``), to change and save. A term with none starts with an empty row for each public type, and a
  row left empty is not saved.
- ``TermMeeting.when`` and ``where`` say the day, times and room as people do: "Wednesdays, 5 to 6 PM".
- **Making the term's meetings** (``accounts.secretary.make_meetings``, needing ``meetings.create_mtg`` as well):
  every date of the row's weekday from the term's first to last day of classes (``days_of``), each with the calendar
  notes on that day. Past weeks and weeks that already have a meeting of that type start unticked; a week with a note
  stays ticked, for the Secretary to untick. ``make`` makes the ticked ones in one transaction, never a second on a day
  that has one, each with the row's time, length and room and ``Meeting.term_meeting`` pointing back at the row. Each
  sends its invite as a repeat does (``views.send_invites``).
- **One week elsewhere** is an ordinary edit of that meeting, and nothing overwrites it later.
- **Moving them** (``accounts.secretary.move_meetings``, needing ``meetings.edit_mtg`` as well): when a row's day, times
  or room are saved changed, and meetings yet to come made from it are still as the row was (weekday, start, length and
  room all match), the save goes to a page that lists those, and those that stay (``moves``): changed by hand, or whose
  new day is already past or outside the term's days of classes. *Move them* puts each on the new weekday of its own
  week at the new times and room (``move``) and sends its invitees an update; *Leave them* changes nothing. Past
  meetings never move. The row as it was waits in the session between the two pages, so correcting the row again before
  answering still offers the move. Two saved rows can't swap types; change their days and times instead.

Models
------
.. automodule:: meetings.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: meetings.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: meetings.forms
    :members:
    :undoc-members:

-----

Terms
-----
.. automodule:: meetings.terms
    :members:
    :undoc-members:

-----

Notices
-------
.. automodule:: meetings.notices
    :members:
    :undoc-members:

-----

Jobs
----
.. automodule:: meetings.jobs
    :members:
    :undoc-members:
