"""The first wording of the letters moved onto the site in Phase 3 of docs/plans/emails.md: the first-time crew chief's
resources, the post-event survey, the report reminder and the bills, as their templates had them. Written out here, not
read from emails/letters.py, so a later change there can't change this migration."""
from django.db import migrations

LETTERS = [
    ('crew-chief', '',
     'Congratulations on your first event as a crew chief. Where to get help:\n- Tech Bible: https://lnl.wpi.edu/bible\n- Technical Director: lnl-td@wpi.edu\n- Vice President: lnl-vp@wpi.edu\n- Head Projectionist, for a film: lnl-hp@wpi.edu\n- Events Office: 2nd floor of the Campus Center, next to the bookstore\n- 25Live: https://scheduling.wpi.edu (ask an officer if you need to book something in 25Live)'),
    ('survey', 'Post-event survey for {event}',
     'Thanks for working with WPI Lens and Lights on {event}. How did it go? The survey takes about five minutes.'),
    ('report-reminder', '',
     "You still owe a crew chief report for **{event}**. It saves itself as you type, and a paragraph or two is plenty.\n\nReports tell next year's crew chiefs what worked and what to watch for, and tell billing what was used. Write it while you still remember."),
    ('bill', 'Invoice for LNL Services for {event}',
     "Dear {client},\n\nAttached is the invoice for {event}. Pay through Workday with the button below, or at {pay_link}. We can't take cash, checks or cards.\n\nQuestions? Reply to this email.\n\nThanks for having us.\n\n{treasurer}\nWPI Lens & Lights Treasurer"),
    ('multibill', 'Invoice for LNL Services: {bill}',
     "Dear {client},\n\nAttached is one invoice for {what}, for a total of {total}:\n{events}\n\n{itemized}\n\nTo pay through Workday, reply with the funding source and the worktag to charge (it looks like 1234-CC or 123-AG). We'll then send an Internal Service Delivery for you to approve in Workday. We can't take cash, checks or cards.\n\nQuestions? Reply to this email.\n\nThanks for having us.\n\n{treasurer}\nWPI Lens & Lights Treasurer"),
]


def seed(apps, schema_editor):
    Letter = apps.get_model('emails', 'Letter')
    for key, subject, body in LETTERS:
        Letter.objects.get_or_create(key=key, defaults={'subject': subject, 'body': body})


def unseed(apps, schema_editor):
    apps.get_model('emails', 'Letter').objects.filter(key__in=[row[0] for row in LETTERS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('emails', '0009_seed_letters'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
