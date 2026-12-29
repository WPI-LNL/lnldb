"""devdata's meetings (``data/devdata.py``): past and coming General and Exec meetings with attendance, an
announcement to an invented mailing list, and the weekly times for the current term."""
from datetime import time

from events import terms
from events.models import Location
from meetings.models import Meeting, MeetingAnnounce, MeetingType, TargetEmailList, TermMeeting


def make(made):
    general = MeetingType.objects.filter(name='General').first()
    exec_type = MeetingType.objects.filter(name='Exec').first()
    if general is None or exec_type is None:
        return
    room = Location.objects.filter(available_for_meetings=True).order_by('pk').first()
    members = [made.people[key] for key in ('officer', 'active', 'projectionist', 'associate')]
    meetings = {}
    # Found by their agenda, which names each one, since the dates move with the day devdata first ran.
    for number, (kind, days, attendance) in enumerate(((general, -14, members), (general, -7, members[:3]),
                                                       (exec_type, -6, members[:1]), (general, 7, ()),
                                                       (exec_type, 8, ())), start=1):
        meetings[days], created = Meeting.objects.get_or_create(
            meeting_type=kind, agenda='Sample meeting %d: announcements, then the coming events.' % number,
            defaults={'location': room, 'datetime': made.at(days, 17)})
        if created:
            meetings[days].attendance.set(attendance)
            if days < 0:
                meetings[days].minutes = 'An invented meeting. Nothing was decided.'
                meetings[days].save()

    mailing_list, _ = TargetEmailList.objects.get_or_create(name='Sample List', defaults={
        'email': 'sample-list@example.com', 'is_default': True})
    if not MeetingAnnounce.objects.filter(meeting=meetings[7]).exists():
        announce = MeetingAnnounce.objects.create(meeting=meetings[7], subject='Next General Body Meeting',
                                                  message='Come to the next meeting.', email_to=mailing_list)
        announce.events.set([event for event in made.events.values() if event.datetime_start > meetings[7].datetime])

    term = terms.term_now(made.today)
    if term:
        for kind, day, start in ((general, 3, time(17)), (exec_type, 0, time(18))):
            TermMeeting.objects.get_or_create(term=term, meeting_type=kind, defaults={
                'day': day, 'start': start, 'end': time(start.hour + 1), 'location': room})
