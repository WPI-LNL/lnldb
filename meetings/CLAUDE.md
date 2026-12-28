# Meetings

Meetings, attendance, minutes (open and closed), attachments, meeting notices and crew lists. `docs/reference/meetings.rst` explains how they work. Any change updates it.

## Rules that are easy to break

- **Events in notices always pass through `models.notice_events`**, which keeps only Public events of a kind that counts in statistics that aren't called off (one called off and then billed for its costs still is). A bill or closing takes no event out. Notices go to mailing lists and have public web versions (`/email/...`, no login) on purpose, so this applies to old notices drawn again too.
- **Closed minutes and closed files** need `meetings.view_mtg_closed` everywhere: the page, search, opening, changing or removing a file, and the admin. So does deleting a meeting that has either (`Meeting.has_closed`). The unused django-watson index leaves closed minutes out (`apps.py`).
- **Invites go one per person** (`views.send_invite`), so no one sees the other recipients. Only people who ticked that meeting type in Preferences get one, or who ticked *Every kind of meeting* (`meeting_invites_all`), which takes in types made later. Someone without `meetings.view_mtg` gets only kinds on the public calendar, without the agenda; a deactivated account gets none. Deleting a meeting sends the cancellation from `DeleteMeeting.form_valid`.
- **Invites are sent after the meetings are saved** (`views.send_invites`, one mail connection for the lot). A send that fails is a warning naming the meetings, never an error page, because the meetings already exist. A meeting that is over sends none.
- **Add refuses a clash:** a meeting of the same type at one of the same times is refused unless *Add anyway* is ticked, so sending the form twice doesn't make every meeting twice.
- **Add and Edit are one form** (`forms.MeetingAdditionForm`). The stored `datetime` and `duration` are worked out from the date, start and end. One Add makes at most `REPEAT_LIMIT` (30) meetings, the first included, in one transaction; the page's script (`static/js/meeting-form.js`) is told the number and lists no more dates than that.
- **"Active members came"** counts people in the Active group today; group history isn't kept.
- **The attendance picker** is `accounts.lookups.AttendeeLookup`, which matches real names first.
- **Each term's weekly meetings** (`TermMeeting`, `terms.py`) feed the welcome email, the API's `/api/v1/meetings` and the meeting form. Only types with a public name (`public_name`) are in the API and the welcome email. **That is not the calendar's setting:** `public_calendar` is, and it starts ticked, so a new type of meeting is on the public calendar until someone unticks it. Say so when you add one. Meetings made from a row point back at it (`Meeting.term_meeting`); a change to the row moves only meetings yet to come that are still as the row was, never one changed by hand or past, and only after the Secretary says so.
- **Scheduled notices are sent by the `send-meeting-notices` job** (`jobs.py`), through the same `notices.send_notice` and `notices.send_crew_list` the views use. A notice waits while `send_at` is set; the job empties it before sending (the claim) and puts it back if sending fails. Only a waiting notice can be edited or canceled. Saving or canceling one from its page claims it first too (`views._notice_page`, `views.cancel_notice`), so it goes only once.
- **A crew list may go after its meeting; a meeting notice may not** (`notices.last_try`).
- **Changing a meeting's type emails nobody** unless the box for it is ticked. If it also moved, those who had the old type's invite get the update, and the new type's subscribers nothing.
- **How many hours' notice is per meeting type** (`MeetingType.notice_hours`, 24 for General and Exec, blank for none). Never write the number in a sentence: use `notice_words`. Missing it is a warning, never a refusal. The nudge, for those types only, goes once per meeting (`Meeting.notice_nudged`), and again if the meeting is put off (`notices.nudge_again`).

`emails.models.MeetingNoticeMail` is an old record type; notices are `MeetingAnnounce` and `CCNoticeSend` now.
