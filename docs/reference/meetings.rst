Meetings
========

This module is used to manage information related to LNL meetings.

How it works
------------

- **New and Edit** use one page, ``site_tmpl/meeting_form.html`` with ``meetings.forms.MeetingAdditionForm``: Type,
  Location, Date, Start and End. The stored ``datetime`` and ``duration`` are worked out from those, so the model is
  unchanged. Picking a type fills the start, room and length (``meetings.forms.meeting_defaults``): from the type's
  weekly meeting in the term the date falls in, if it has one (see below), moving an untouched date to its next weekday
  and offering the term's last day of classes as *Until*; otherwise from the type's last meeting. There is no default
  length field on ``MeetingType``.
- **Repeat** (New only) makes a meeting each week or every two weeks until a date. The page lists the dates and any can
  be unticked, and a date someone unticked stays unticked when the form comes back with an error. At most
  ``REPEAT_LIMIT`` (30) meetings are made at once, in one transaction, each with its own invite.
- **Clashes:** New refuses a meeting of the same type at one of the same times, unless *Add anyway* is ticked, so
  sending the form twice doesn't make every meeting twice.
- **Invites** (``meetings.views.send_invite``) go to each subscriber as a separate message that names only them, so no
  one sees the other recipients (Outlook showed every ``ATTENDEE`` in a shared invite). A subscriber has the meeting's
  kind ticked in Preferences, or *Every kind of meeting* (``UserPreferences.meeting_invites_all``), which takes in kinds
  made later. Nothing is sent when nobody is subscribed. New sends them after the meetings are saved, over one mail connection (``meetings.views.send_invites``);
  if a send fails, the meetings stay and the page warns which ones got no invite. ``DeleteMeeting.form_valid`` sends the cancellation. Calendar files carry a link back to the page
  (``events.cal.generate_ics``, shared with events).
- **Events in notices** always pass through ``meetings.models.notice_events``, which keeps only Public events and drops tests.
  It is used by the notice pickers, by saved notices when they are drawn again, and by the meeting page.
- **Notices sent now or at a set time** (``meetings/notices.py``): both notice forms have *Send now* and *Schedule*, with
  the time set to 32 hours before the meeting. A scheduled notice keeps its time in ``send_at`` and shows on the meeting
  page as *Scheduled*, with *Edit* and *Cancel*, until the ``send-meeting-notices`` job sends it (within 15 minutes of
  its time). The job first takes it off the list (``send_at`` emptied), so a run cut short can't send it twice, and puts
  it back if sending fails. Once the meeting has started it stops trying: the notice is recorded as not sent and the
  Secretary's list is emailed. It goes with the events that were ticked, as they are when it sends; to change which,
  edit it. A crew list's ``sent_at`` is when it went, and a meeting notice's sends are in ``AnnounceSend``. The time
  starts blank when 32 hours before the meeting has passed. Moving a meeting (*Edit*, or moving a term's meetings)
  doesn't change a waiting notice, which was written with the old day and time, so it warns with a link to the notice
  (``notices.warn_if_waiting``).
- **A new notice's defaults:** it goes to the mailing list ticked *Default* in the admin (``TargetEmailList.is_default``,
  LNL General Body); the events from the meeting on start ticked and those before it don't; and a meeting notice's subject and message start from its letter (:doc:`emails`). Code
  never makes a list: until 2026 it made "LNL News" at a wrong address, ``lnlnews@wpi.edu``, which notices from 2022 to
  2026 were sent to.
- **24 hours' notice:** the bylaws ask for a meeting notice at least 24 hours before General and Exec meetings, the
  types with ``MeetingType.notice_required`` (*Needs 24 hours' notice* in the admin). A notice for one that goes out
  later is saved and sent with a warning, never refused. 48 hours before such a meeting with no meeting notice written
  or scheduled, the ``nudge-meeting-notices`` job emails the Secretary's list (``EMAIL_TARGET_S``) once
  (``Meeting.notice_nudged``).
- **Active members**: the meeting page says "N of M active members came", and the list has an Active members column.
  "Active" means someone is in the Active group *today*, because group history is not kept.
- **Attendance picker** (``accounts.lookups.AttendeeLookup``, registered as ``Attendees``) matches first and last
  names. It falls back to nicknames and usernames only when no name matches.

Each term's weekly meetings
---------------------------

``TermMeeting`` says when and where one type of meeting is held every week of one term: the term, the meeting type, a
weekday, a start and an end, and the room (an ``events.Location`` available for meetings), with at most one row per
term and type. The room can be empty while the time is known and the room isn't booked yet. The Secretary sets them on
the Secretary tab's *Terms and meetings* (``accounts/secretary.py``, see :doc:`accounts`), which also shows the rooms
still to book (``meetings/terms.py``):

- A meeting type is **public** when it has a ``public_name``, such as "General Body Meetings (GBMs)", set in the admin
  with a ``public_order``. Migration 0005 gave General and Exec the names the website and the welcome email used before.
  A public type also gets its own box in the calendars' *Meetings* menu; the rest share *Other*.
- Apart from that, ``public_calendar`` (*On the public calendar*, ticked for every type, migration 0007) says whether a
  type's meetings are on the public calendar and in the public ``.ics`` feed (``events.entries.meetings(public=True)``).
  They were all in the feed before; unticking one keeps it to members.
- **Who reads them:** ``public_meetings`` is the public types' rows in the term now (``events.terms.term_now``: the
  term whose classes are on, or between terms the next, so over the summer A-Term's). The welcome email
  (``emails/email_welcome``, sent when someone is made an Associate) lists them, with "room to be announced" for a room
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
- **Moving them:** when a row's day, times or room are saved changed, and meetings yet to come made from it are still
  as the row was (weekday, start, length and room all match), the save goes to a page that lists those, and those
  changed by hand, which stay (``moves``). *Move them* puts each on the new weekday of its own week at the new times and
  room (``move``) and sends its invitees an update; *Leave them* changes nothing. Past meetings never move. The row as it
  was waits in the session between the two pages.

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
