"""The letters as the maintainer reworded them in the December 2026 review of every email: shorter welcome and meeting
notice, "CC report", "LNL services" in a bill's subject, and no first-time crew chief letter, which is no longer sent.
Each change is made only where a letter still has the words it replaces, so one an officer reworded is left alone.
The first-time crew chief letter is deleted whatever it says, and comes back with its first wording."""
from django.db import migrations

#: (key, field, old words, new words)
SWAPS = [
    ('welcome', 'body', 'https://lnl.wpi.edu/list. Add it to Outlook with the Subscribe button at the top of the page.',
     'https://lnl.wpi.edu/list.'),
    ('welcome', 'body', 'sends an email or a Slack message in', 'sends a Slack message in'),
    ('welcome', 'body', 'so they count towards becoming active.\n',
     'so they count towards becoming active.\n\n**Tech Bible**: want to learn what all the jargon means and how we do '
     'things? Look at the Tech Bible at https://lnl.wpi.edu/bible. Make sure to sign in with Microsoft!\n'),
    ('slack-welcome', 'body',
     "for the LNL Laptop.\n\n>To reach everyone in a channel, use @here; save @channel for what can't wait.",
     'for the LNL Laptop.'),
    ('meeting-notice', 'body', 'in {place}. Everyone is welcome.', 'in {place}.'),
    ('survey', 'body', 'The survey takes about five minutes.', 'The survey takes only a few minutes.'),
    ('report-reminder', 'body',
     "Your crew chief report for **{event}** isn't in yet. It saves itself as you type, and a paragraph or two is "
     "plenty.", "Your CC report for **{event}** isn't in yet."),
    ('report-reminder', 'body', 'and tell billing what was used.', 'and tell exec how to bill for what was used.'),
    ('bill', 'subject', 'Invoice for LNL Services for {event}', 'Invoice for LNL services for {event}'),
    ('multibill', 'subject', 'Invoice for LNL Services: {bill}', 'Invoice for LNL services: {bill}'),
]

FIRST_TIME_CHIEF = (
    'Congratulations on your first event as a crew chief. Where to get help:\n- Tech Bible: https://lnl.wpi.edu/bible\n'
    '- Technical Director: lnl-td@wpi.edu\n- Vice President: lnl-vp@wpi.edu\n- Head Projectionist, for a film: '
    'lnl-hp@wpi.edu\n- Events Office: 2nd floor of the Campus Center, next to the bookstore\n- 25Live: '
    'https://scheduling.wpi.edu (ask an officer if you need to book something in 25Live)')


def swap(backwards):
    def run(apps, schema_editor):
        letters = apps.get_model('emails', 'Letter').objects.using(schema_editor.connection.alias)
        for key, field, old, new in reversed(SWAPS) if backwards else SWAPS:
            if backwards:
                old, new = new, old
            for letter in letters.filter(key=key):
                words = getattr(letter, field)
                if old in words:
                    setattr(letter, field, words.replace(old, new, 1))
                    letter.save(update_fields=[field])
        if backwards:
            letters.get_or_create(key='crew-chief', defaults={'subject': '', 'body': FIRST_TIME_CHIEF})
        else:
            letters.filter(key='crew-chief').delete()
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('emails', '0013_report_reminder_not_in_yet'),
    ]

    operations = [migrations.RunPython(swap(False), swap(True))]
