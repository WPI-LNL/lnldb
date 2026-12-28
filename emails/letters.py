"""Letters: the emails, and the Slack welcome, whose words officers edit on the site (``emails.Letter``), and what code keeps for each.

Code decides when a letter is sent, what it knows and who may edit it, so each kind is listed here with its
placeholders and the wording a new install starts from. The words are data. A body is Markdown with placeholders such as
``{first_name}``, filled by ``fill`` and never by Django's template engine, so an officer can't break an email or reach
data through it. A placeholder that fills a list puts one item on each line. Plan: ``docs/plans/emails.md`` (E6 to E8).
"""
import re
from dataclasses import dataclass, field

from django.utils import timezone
from django.utils.safestring import SafeString, mark_safe
from django.utils.text import get_text_list

from data.markdown import render

PLACEHOLDER = re.compile(r'\{(\w+)\}')


@dataclass
class Kind:
    """One letter: its key, what it is, the permission that edits it, the placeholders it offers (name to what it
    holds), those it should have, and the words a new install starts from. A ``part`` is drawn inside an email's own
    template with ``{% letter %}`` (``emails/templatetags/letters.py``), and has no subject when ``subject`` is None. One
    with ``plain`` is a draft an officer finishes before sending, in plain text, and one with ``slack`` a Slack message in
    Slack's own formatting. ``note`` is what the editor says under
    the letter's name, and ``sample`` the invented values its preview and test are filled with."""
    key: str
    label: str
    perm: str
    placeholders: dict
    expected: tuple = ()
    subject: str = ''
    body: str = ''
    note: str = ''
    sample: dict = field(default_factory=dict)
    plain: bool = False
    part: bool = False
    slack: bool = False


WELCOME_BODY = """Hi {first_name},

Thanks for coming to your first LNL event or meeting. Here's how to find your way around.

**Slack**: join our Slack at https://lnl.wpi.edu/join-slack. It's where we announce events and chat.

**Meetings**:
{meetings}

**Events calendar**: our calendar, with setup times and places, is at https://lnl.wpi.edu/list. Add it to Outlook with the Subscribe button at the top of the page.

**Work announcements**: before each event, the person in charge of setup (the crew chief, or CC) sends an email or a Slack message in [#work-announcements](https://lnl.wpi.edu/work-announcements/) with the details. Come help at any event.

**LNLDB**: our member website and database, https://lnl.wpi.edu/db, has every event's details and the meetings.

**Active membership**: active members can be crew chiefs and vote at meetings. To become one, attend {meetings_needed} and work {events_needed}{kinds_needed}. Before your first projection event, write to our Head Projectionist at lnl-hp@wpi.edu to book a projection booth training (PIT1).

**Event sign-in**: sign in and out of events at https://lnl.wpi.edu/crew so they count towards becoming active.

**Where we are**:
- **CC Office**: third floor of the Campus Center. Walk all the way past the Odeum and turn right at the elevator. Our sound equipment is kept there, and it's where we hang out.
- **Alden Sub(basement)**: take the elevator in Alden down to the SB floor. Our lighting equipment is stored there.
- **Fuller Projection Booth**: in Fuller Labs, right next to the Upper Perreault Hall door. We run the film projectors here.

Questions? Write to our Secretary at lnl-s@wpi.edu. See you soon!

Secretary
WPI Lens and Lights"""

SLACK_WELCOME_BODY = """We use Slack for most day-to-day talk. A few things to get you started:

---

*Default channels*

• #general: LNL news for the whole club.

• #random: anything off-topic.

• #work-announcements: setups and strikes.

---

*Tips*

>*Reply in threads.* It keeps everyone's notifications down.

>Mention someone to get their attention, such as @lnl for the LNL Laptop.

>To reach everyone in a channel, use @here; save @channel for what can't wait."""

NOTICE_BODY = """Hi all,

The next {meeting_type} meeting is {date} at {time} in {place}. Everyone is welcome.

See you there!"""

CREW_CHIEF_BODY = """Congratulations on your first event as a crew chief. Where to get help:
- Tech Bible: https://lnl.wpi.edu/bible
- Technical Director: lnl-td@wpi.edu
- Vice President: lnl-vp@wpi.edu
- Head Projectionist, for a film: lnl-hp@wpi.edu
- Events Office: 2nd floor of the Campus Center, next to the bookstore
- 25Live: https://scheduling.wpi.edu (ask an officer if you need to book something in 25Live)"""

SURVEY_BODY = "Thanks for working with WPI Lens and Lights on {event}. How did it go? The survey takes about five minutes."

REPORT_BODY = """You still owe a crew chief report for **{event}**. It saves itself as you type, and a paragraph or two is plenty.

Reports tell next year's crew chiefs what worked and what to watch for, and tell billing what was used. Write it while you still remember."""

BILL_BODY = """Dear {client},

Attached is the invoice for {event}. Pay through Workday with the button below, or at {pay_link}. We can't take cash, checks or cards.

Questions? Reply to this email.

Thanks for having us.

{treasurer}
WPI Lens and Lights Treasurer"""

MULTIBILL_BODY = """Dear {client},

Attached is one invoice for {what}, for a total of {total}:
{events}

{itemized}

To pay through Workday, reply with the funding source and the worktag to charge (it looks like 1234-CC or 123-AG). We'll then send an Internal Service Delivery for you to approve in Workday. We can't take cash, checks or cards.

Questions? Reply to this email.

Thanks for having us.

{treasurer}
WPI Lens and Lights Treasurer"""

VP, TREASURER = 'events.approve_event', 'events.bill_event'
_TREASURER = {'treasurer': "Your name, as the Treasurer sending it"}

KINDS = {kind.key: kind for kind in (
    Kind('welcome', 'Welcome to a new member', 'accounts.change_membership',
         {'first_name': "Their nickname, or their first name if they have none",
          'meetings': "This term's meetings with a public name, each with its day, time and room, one to a line",
          'meetings_needed': "How many meetings make someone active, such as 3 meetings (Membership settings)",
          'events_needed': "How many events make someone active, such as 5 events (Membership settings)",
          'kinds_needed': '", with at least one lighting and one sound event among them", from the categories ticked '
                          'Required for activation, or nothing when none is'},
         expected=('first_name', 'meetings'), subject='Welcome to LNL!', body=WELCOME_BODY,
         note="Sent when someone becomes an associate member, with a copy to the Secretary.",
         sample={'first_name': 'Jordan', 'meetings': ['**General Body Meetings (GBMs)**: Wednesdays, 5 to 6 PM in Campus '
                                                      'Center 219', '**Exec meetings**: Mondays, 6 to 7 PM, room to be '
                                                                     'announced'],
                 'meetings_needed': '3 meetings', 'events_needed': '5 events',
                 'kinds_needed': ', with at least one lighting and one sound event among them'}),
    Kind('slack-welcome', 'Slack welcome message', 'accounts.change_membership', {},
         subject='Welcome to the LNL Slack!', body=SLACK_WELCOME_BODY, slack=True,
         note="Sent on Slack to whoever joins the workspace, above a button to the help pages."),
    Kind('meeting-notice', 'Meeting notice, the words it starts with', 'meetings.send_mtg_notice',
         {'meeting_type': "The meeting's type, such as General", 'date': "Its day, such as Wednesday, January 14",
          'time': "When it starts, such as 5 PM", 'place': "Its room, or a room to be announced"},
         subject='{meeting_type} meeting on {date}', body=NOTICE_BODY,
         note="What a new meeting notice's subject and message start as. The Secretary changes them before sending.",
         sample={'meeting_type': 'General', 'date': 'Wednesday, January 14', 'time': '5 PM', 'place': 'Campus Center 219'}),
    Kind('crew-chief', 'Crew chief added, first time', VP, {}, subject=None, body=CREW_CHIEF_BODY, part=True,
         note="Where to get help, in the email to someone made a crew chief for the first time. The rest of the email is "
              "written from the event.", sample={}),
    Kind('survey', 'Post-event survey', VP, {'event': "The event's name"}, subject='Post-event survey for {event}',
         body=SURVEY_BODY, part=True, note="Sent to the requester once the event has happened, above the button to the survey.",
         sample={'event': 'Spring Fling & Battle of the Bands'}),
    Kind('report-reminder', 'Crew chief report reminder', VP, {'event': "The event's name, or its group's"},
         subject=None, body=REPORT_BODY, part=True, note="To a crew chief who owes a report, above the button to write it. What "
                                              "it says about missing hours is written from the event.",
         sample={'event': 'Spring Fling & Battle of the Bands'}),
    Kind('bill', 'Bill', TREASURER,
         dict({'client': "Who the event is billed to", 'event': "The event's name",
               'pay_link': "The link to pay through Workday"}, **_TREASURER),
         expected=('pay_link',), subject='Invoice for LNL Services for {event}', body=BILL_BODY, plain=True,
         note="What a bill's subject and message start as. The Treasurer changes them before sending.",
         sample={'client': "Students' Activities Board", 'event': 'Spring Fling & Battle of the Bands',
                 'pay_link': 'https://lnl.wpi.edu/db/events/enter-worktag/1234/?verification=preview', 'treasurer': 'Riley Moss'}),
    Kind('multibill', 'Bill for several events', TREASURER,
         dict({'client': "Who the bill is to", 'what': '"your event", or "these 3 events"', 'total': "The bill's total",
               'events': "Each event and its date, one to a line", 'bill': "The bill's name",
               'itemized': "A line saying each event's itemized invoice follows it, when they are attached"}, **_TREASURER),
         expected=('events', 'total'), subject='Invoice for LNL Services: {bill}', body=MULTIBILL_BODY, plain=True,
         note="What a bill for several events starts as. The Treasurer changes it before sending.",
         sample={'client': "Students' Activities Board", 'what': 'these 2 events', 'total': '$1,250.00',
                 'events': ['Spring Fling (Apr 4, 2027)', 'Battle of the Bands (Apr 11, 2027)'], 'bill': 'SAB spring',
                 'itemized': '', 'treasurer': 'Riley Moss'}),
)}


def words(key):
    """A letter's subject and body: the saved ones, or the starting wording if it was never saved, so it always goes.
    A letter that is only a part has the subject None."""
    from .models import Letter
    return words_of(KINDS[key], Letter.objects.filter(key=key).first())


def words_of(kind, letter):
    """``words`` for a kind whose saved ``Letter`` is already read (None if it was never saved)."""
    words = (letter.subject, letter.body) if letter else (kind.subject, kind.body)
    return (None if kind.subject is None else words[0]), words[1]


def every_words():
    """Every letter's ``words``, by its key, read at once: for a page that lists them all."""
    from .models import Letter
    saved = {letter.key: letter for letter in Letter.objects.all()}
    return {key: words_of(kind, saved.get(key)) for key, kind in KINDS.items()}


def fill(text, values):
    """``text`` with each placeholder it knows filled in. A list becomes one ``- item`` line each, so it should stand on
    a line of its own. One it doesn't know is left as typed."""
    def one(match):
        if match.group(1) not in values:
            return match.group(0)
        value = values[match.group(1)]
        return '\n'.join('- %s' % item for item in value) if isinstance(value, (list, tuple)) else str(value)
    # A placeholder filled with nothing on a line of its own leaves no gap.
    return re.sub(r'\n{3,}', '\n\n', PLACEHOLDER.sub(one, text.replace('\r\n', '\n')))


def escape_markdown(value):
    """Text someone typed (an event's name), put into a letter's HTML as it reads, on one line. Each sign in it is
    written by its number, so none can make a link, a list or bold text in an LNL email, and a typed "&amp;" stays one."""
    return re.sub(r'[^\w\s]|_', lambda sign: '&#%d;' % ord(sign.group(0)), ' '.join(str(value).split()))


def typed(values):
    """``values`` for a letter's HTML: what somebody typed as it reads, and our own words (a list, or text marked safe)
    with their Markdown."""
    return {name: value if isinstance(value, (list, tuple, SafeString)) else escape_markdown(value)
            for name, value in values.items()}


def fill_subject(text, values):
    """``fill`` for a subject, kept to one line: a list placeholder in a subject would otherwise break the email's header."""
    return ' '.join(fill(text, values).split())


def problems(key, subject, body):
    """What looks wrong with a letter's words: placeholders it doesn't offer, and ones it should have but doesn't."""
    kind = KINDS[key]
    used = set(PLACEHOLDER.findall((subject or '') + '\n' + body))
    found = ['{%s} is not a placeholder this letter has, so it is sent as typed.' % name
             for name in sorted(used - set(kind.placeholders))]
    found += ['{%s} is missing: %s.' % (name, kind.placeholders[name][0].lower() + kind.placeholders[name][1:])
              for name in kind.expected if name not in used]
    return found


#: The style written on each tag of a letter's HTML. Every list looks the same, and every heading: an email has one size.
_LIST = 'margin:0 0 16px; padding-left:22px;'
_HEADING = 'margin:28px 0 8px; font-size:16px; line-height:1.3; font-weight:bold; color:#1a1a1a;'
_STYLES = {'p': 'margin:0 0 16px;', 'ul': _LIST, 'ol': _LIST, 'h1': _HEADING, 'h2': _HEADING, 'h3': _HEADING,
           'a': 'color:#0b57d0;', 'img': 'max-width:100%; height:auto;'}


def _with_the_site(text):
    """Markdown with the site's address put before a link or a picture typed without one, such as ``[the calendar](/list)``:
    a mail client has no site to open it on."""
    from data.templatetags.lnldb_tags import get_base_url
    return re.sub(r'\]\(/(?!/)', lambda match: '](%s/' % get_base_url({}), text)


def to_html(text):
    """Markdown to an email's HTML: what was typed as HTML is shown as text, bare links and addresses are links, and each
    block has its style written on it (E2)."""
    html = render(_with_the_site(text), 'email')
    return re.sub(r'<(%s)\b' % '|'.join(_STYLES), lambda m: '<%s style="%s"' % (m.group(1), _STYLES[m.group(1)]), html)


def to_text(text):
    """Markdown to an email's plain-text part: links and pictures written out, no stars or hashes."""
    def link(match):
        label, url = match.group(1), match.group(2)
        return url if label in url else '%s (%s)' % (label, url)
    text = re.sub(r'!?\[([^\]]*)\]\(([^)\s]+)\)', link, _with_the_site(text))
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    # A web address keeps its underscores
    text = re.sub(r'(https?://\S+)|(?<!\w)__(.+?)__(?!\w)', lambda match: match.group(1) or match.group(2), text)
    return re.sub(r'^#+\s*', '', text, flags=re.M).replace('\r\n', '\n')


def text_of(body, values):
    """A letter's body as an email's plain-text part, filled with ``values``. What somebody typed goes in last, exactly as
    typed: its stars and brackets are part of it, not Markdown to take out."""
    ours = {name: value for name, value in values.items() if isinstance(value, (list, tuple, SafeString))}
    return fill(to_text(fill(body, ours)), {name: value for name, value in values.items() if name not in ours})


def _count(number, what):
    return '%d %s%s' % (number, what, '' if number == 1 else 's')


def activation_values():
    """The welcome letter's words for what makes someone active: the numbers of the Membership settings, and the
    categories of service ticked *Required for activation*."""
    from accounts.models import MembershipSettings
    from events.models import Category
    rules = MembershipSettings.load()
    # A name in capitals, such as DJ, stays so
    kinds = ['one %s' % (name if name.isupper() else name.lower())
             for name in Category.objects.filter(required_for_activation=True).values_list('name', flat=True)]
    return {'meetings_needed': _count(rules.activation_meetings, 'meeting'),
            'events_needed': _count(rules.activation_events, 'event'),
            'kinds_needed': ', with at least %s event among them' % get_text_list(kinds, 'and') if kinds else ''}


def welcome_values(person, meetings):
    """The welcome letter's placeholders for ``person``, with ``meetings`` from ``meetings.terms.public_meetings``."""
    lines = ['**%s**: %s%s' % (m.meeting_type.public_name, m.when, ' in %s' % m.where if m.where else
                               ', room to be announced') for m in meetings]
    return {**activation_values(), 'first_name': person.nickname or person.first_name,
            'meetings': lines or mark_safe("The days, times and rooms are on our website at https://lnl.wpi.edu/contact.")}


def notice_values(meeting):
    """The meeting notice's placeholders for ``meeting``."""
    from meetings.models import clock, day_words
    start = timezone.localtime(meeting.datetime)
    return {'meeting_type': meeting.meeting_type.name, 'date': day_words(start), 'time': clock(start),
            'place': str(meeting.location) if meeting.location_id else 'a room to be announced'}


def email(key, values, to_emails, **kwargs):
    """A letter as an email ready to send (``.send()``), with ``values`` filling its placeholders."""
    from .generators import DefaultLNLEmailGenerator
    subject, body = words(key)
    return DefaultLNLEmailGenerator(subject=fill_subject(subject, values), to_emails=to_emails,
                                    template_basename='emails/email_letter', context=context(body, values), **kwargs)


def context(body, values):
    """What ``emails/email_letter`` needs to draw a body. A value somebody typed shows as typed, as the ``{% letter %}``
    tag does it; a list is our own lines and keeps its Markdown."""
    return {'letter_html': to_html(fill(body, typed(values))), 'letter_text': text_of(body, values)}
