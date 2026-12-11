Meetings
========

This module is used to manage information related to LNL meetings.

How it works
------------

- **New and Edit** use one page, ``site_tmpl/meeting_form.html`` with ``meetings.forms.MeetingAdditionForm``: Type,
  Location, Date, Start and End. The stored ``datetime`` and ``duration`` are worked out from those, so the model is
  unchanged. Picking a type fills the start, room and length from that type's last meeting
  (``meetings.forms.meeting_defaults``); there is no default length field on ``MeetingType``.
- **Repeat** (New only) makes a meeting each week or every two weeks until a date. The page lists the dates and any can
  be unticked, and a date someone unticked stays unticked when the form comes back with an error. At most
  ``REPEAT_LIMIT`` (30) meetings are made at once, in one transaction, each with its own invite.
- **Clashes:** New refuses a meeting of the same type at one of the same times, unless *Add anyway* is ticked, so
  sending the form twice doesn't make every meeting twice.
- **Invites** (``meetings.views.send_invite``) go to each subscriber as a separate message that names only them, so no
  one sees the other recipients (Outlook showed every ``ATTENDEE`` in a shared invite). Nothing is sent when nobody is
  subscribed. New sends them after the meetings are saved, over one mail connection (``meetings.views.send_invites``);
  if a send fails, the meetings stay and the page warns which ones got no invite. ``DeleteMeeting.form_valid`` sends the cancellation. Calendar files carry a link back to the page
  (``events.cal.generate_ics``, shared with events).
- **Events in notices** always pass through ``meetings.models.notice_events``, which keeps only Public events and drops tests.
  It is used by the notice pickers, by saved notices when they are drawn again, and by the meeting page.
- **Active members**: the meeting page says "N of M active members came", and the list has an Active members column.
  "Active" means someone is in the Active group *today*, because group history is not kept.
- **Attendance picker** (``accounts.lookups.AttendeeLookup``, registered as ``Attendees``) matches first and last
  names. It falls back to nicknames and usernames only when no name matches.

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
