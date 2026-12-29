"""devdata's people: one invented account for each role (``data/devdata.py``), all with the same password."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from data.devdata import PASSWORD
from helpers.challenges import Role

#: Each account: its role in ``Made.people``, then the username, first and last name and the role of its group (none
#: for the superuser, who needs none, and the client's contact, who is no member).
PEOPLE = (
    ('superuser', 'sample-superuser', 'Sam', 'Admin', None),
    ('officer', 'sample-officer', 'Olive', 'Officer', Role.OFFICER),
    ('active', 'sample-active', 'Avery', 'Active', Role.ACTIVE),
    ('associate', 'sample-associate', 'Ash', 'Associate', Role.ASSOCIATE),
    ('alumni', 'sample-alumni', 'Alex', 'Alumni', Role.ALUMNI),
    ('away', 'sample-away', 'Wren', 'Away', Role.AWAY),
    ('inactive', 'sample-inactive', 'Ivy', 'Inactive', Role.INACTIVE),
    ('projectionist', 'sample-projectionist', 'Parker', 'Projectionist', Role.ACTIVE),
    ('client', 'sample-client', 'Casey', 'Client', None),
)
USERNAMES = [username for _, username, *_ in PEOPLE]

#: The exec position the sample Officer holds, if the reference files gave this database one.
OFFICER_TITLE = 'Vice President'


def make(made):
    for key, username, first, last, role in PEOPLE:
        person, created = get_user_model().objects.get_or_create(username=username, defaults=dict(
            first_name=first, last_name=last, email='%s@example.com' % username, onboarded=True,
            is_superuser=key == 'superuser', is_staff=key in ('superuser', 'officer'),
            class_year=None if key == 'client' else made.today.year + (-3 if key == 'alumni' else 1)))
        if created:
            person.set_password(PASSWORD)
            person.save()
        group = role and Group.objects.filter(roles__role=role).first()
        if group:
            person.groups.add(group)
        made.people[key] = person
    if made.people['away'].away_exp is None:
        made.people['away'].away_exp = made.today + timedelta(days=365)
        made.people['away'].save()
    from accounts.models import Officer, UserPreferences
    position = Officer.objects.filter(title=OFFICER_TITLE).first()
    if position and position.user_id is None:
        position.user = made.people['officer']
        position.save()
    radios(made)
    for person in made.people.values():
        UserPreferences.objects.get_or_create(user=person)


def radios(made):
    """A member's own radio waiting for approval, and one of LNL's checked out by the superuser, who may use any."""
    from accounts import radios
    from accounts.models import Radio, RadioMove
    member, superuser = made.people['active'], made.people['superuser']
    for person in (member, superuser):
        if not person.repeater_ok:
            radios.record_agreement(person, person.AGREED)
    if not Radio.objects.filter(owner=member).exists():
        radios.add(Radio(name="Avery's radio", manufacturer='Sample Radio Co.', radio_model='SR-1', serial='SR1-0001'),
                   member)
    lnl, created = Radio.objects.get_or_create(name='Sample Spare 1', owner=None, defaults={'checkout': True})
    if created:
        radios.move(lnl, RadioMove.OUT, superuser, in_charger=radios.expected_in_charger(lnl))
