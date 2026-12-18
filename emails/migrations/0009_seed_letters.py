"""The letters' first wording: the welcome email as it was written in its template, and the words a meeting notice
starts with. Written out here, not read from emails/letters.py, so a later change there can't change this migration."""
from django.db import migrations

LETTERS = [
    ('welcome', 'Welcome to LNL!',
     "Hi {first_name},\n\nThanks for coming to your first LNL event or meeting. Here's how to find your way around.\n\n**Slack**: join our Slack at https://lnl.wpi.edu/join-slack. It's where we announce events and chat.\n\n**Meetings**:\n{meetings}\n\n**Events calendar**: our calendar, with setup times and places, is at https://lnl.wpi.edu/list. Add it to Outlook with the Subscribe button at the top of the page.\n\n**Work announcements**: before each event, the person in charge of setup (the crew chief, or CC) sends an email or a Slack message in [#work-announcements](https://lnl.wpi.edu/work-announcements/) with the details. Come help at any event.\n\n**LNLDB**: our member website and database, https://lnl.wpi.edu/db, has every event's details and the meetings.\n\n**Active membership**: active members can be crew chiefs and vote at meetings. To become one, attend 3 meetings and work 5 events, with at least one sound, one lighting and one projection event among them. Before your first projection event, write to our Head Projectionist at lnl-hp@wpi.edu to book a projection booth training (PIT1).\n\n**Event sign-in**: sign in and out of events at https://lnl.wpi.edu/crew so they count towards becoming active.\n\n**Where we are**:\n- **CC Office**: third floor of the Campus Center. Walk all the way past the Odeum and turn right at the elevator. Our sound equipment is kept there, and it's where we hang out.\n- **Alden Sub(basement)**: take the elevator in Alden down to the SB floor. Our lighting equipment is stored there.\n- **Fuller Projection Booth**: in Fuller Labs, right next to the Upper Perreault Hall door. We run the film projectors here.\n\nQuestions? Write to our Secretary at lnl-s@wpi.edu. See you soon!\n\nSecretary\nWPI Lens and Lights"),
    ('meeting-notice', '{meeting_type} meeting on {date}',
     'Hi all,\n\nThe next {meeting_type} meeting is {date} at {time} in {place}. Everyone is welcome.\n\nSee you there!'),
]


def seed(apps, schema_editor):
    Letter = apps.get_model('emails', 'Letter')
    for key, subject, body in LETTERS:
        Letter.objects.get_or_create(key=key, defaults={'subject': subject, 'body': body})


def unseed(apps, schema_editor):
    apps.get_model('emails', 'Letter').objects.filter(key__in=[row[0] for row in LETTERS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('emails', '0008_letter'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
