"""Fills in WPI IDs from WPI's Microsoft directory (Graph API), once, for the accounts made before new accounts got
theirs at their first login (``accounts.graph.fill_wpi_id``). Run it on the server, which has the Graph app's secret.

It reads the whole directory and matches each account to one person, only when the match is plain:

- the account's username is the person's ``onPremisesSamAccountName`` (a WPI login's username), ignoring case, and
  the account's email isn't another person's ``mail``; or
- no person has the username, and the account's email is the ``mail`` of exactly one person, and no other account has
  that email;
- and, either way, the last names agree when both are known, so an old account holding a username WPI gave to someone
  new isn't taken for them.

Anything else is listed as doubtful and left for an officer: a username or email that finds two people, a person two
accounts reach, or a last name that differs. An ID another account already has is left alone too, and listed apart.
The person's ``employeeId`` is the WPI ID. Nothing is saved without ``--save``; without it the command lists each ID
it would fill in or replace (username and the directory's address, never the ID) so they can be checked first. An
account that already has a different ID keeps it unless ``--replace`` is given.
"""
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import graph


def _key(value):
    return (value or '').strip().casefold()


def _index(people, field):
    found = defaultdict(list)
    for person in people:
        if _key(person.get(field)):
            found[_key(person.get(field))].append(person)
    return found


def _address(person):
    return person.get('mail') or person.get('onPremisesSamAccountName') or '?'


def match(users, people):
    """Each account's one person in the directory, or why there isn't one: ``(matched, doubtful, unmatched)``, where
    ``matched`` is a list of ``(account, person)``, ``doubtful`` of ``(account, reason)`` and ``unmatched`` of the
    accounts that find nobody."""
    by_name, by_mail = _index(people, 'onPremisesSamAccountName'), _index(people, 'mail')
    emails = defaultdict(int)
    for user in users:
        emails[_key(user.email)] += 1

    found, doubtful, unmatched = [], [], []
    for user in users:
        named, mailed = by_name.get(_key(user.username), []), by_mail.get(_key(user.email), [])
        if len(named) > 1 or (not named and len(mailed) > 1):
            doubtful.append((user, 'finds more than one person in the directory'))
            continue
        if named:
            person = named[0]
            if mailed and mailed[0] is not person:
                doubtful.append((user, "the username is %s's, but the email is %s's" % (
                    _address(person), _address(mailed[0]))))
                continue
        elif mailed and emails[_key(user.email)] == 1:
            person = mailed[0]
        elif mailed:
            doubtful.append((user, 'another account has the same email'))
            continue
        else:
            unmatched.append(user)
            continue
        if _key(user.last_name) and _key(person.get('surname')) and _key(user.last_name) != _key(person.get('surname')):
            doubtful.append((user, 'last name differs from %s' % _address(person)))
            continue
        found.append((user, person))

    reached = defaultdict(list)
    for user, person in found:
        reached[id(person)].append(user)
    matched = []
    for user, person in found:
        if len(reached[id(person)]) > 1:
            doubtful.append((user, '%s is reached by more than one account' % _address(person)))
        else:
            matched.append((user, person))
    return matched, doubtful, unmatched


def decide(matched, users, replace):
    """What becomes of each matched account's ID, as lists by outcome: ``filled`` and ``replaced`` (the account's
    ``student_id`` is set here, not saved) and ``kept`` (it has a different one, and ``replace`` is off) hold
    ``(account, person)``; ``taken`` holds ``(account, the account that has the ID)``; ``same`` and ``no_id`` hold
    accounts. ``changed`` is every account to save. An ID one account gives up is free for a later one."""
    holder = {user.student_id: user for user in users if user.student_id}
    ids = {name: [] for name in ('filled', 'replaced', 'same', 'kept', 'no_id', 'taken', 'changed')}
    for user, person in matched:
        number = graph.wpi_id(person.get('employeeId'))
        if number is None:
            ids['no_id'].append(user)
        elif user.student_id == number:
            ids['same'].append(user)
        elif holder.get(number) not in (None, user):
            ids['taken'].append((user, holder[number]))
        elif user.student_id and not replace:
            ids['kept'].append((user, person))
        else:
            ids['replaced' if user.student_id else 'filled'].append((user, person))
            holder.pop(user.student_id, None)
            user.student_id = number
            holder[number] = user
            ids['changed'].append(user)
    return ids


def picker_made(unmatched, people):
    """The accounts whose username is someone's ``mailNickname`` but nobody's login username: the people pickers made
    them before they used the login's username, and each may be a second account for someone."""
    logins = {_key(person.get('onPremisesSamAccountName')) for person in people}
    nicknames = {_key(person.get('mailNickname')) for person in people} - logins
    return [user for user in unmatched if _key(user.username) in nicknames]


class Command(BaseCommand):
    help = ("Fill in WPI IDs from WPI's Microsoft directory. Lists what it would do; saves only with --save. "
            "Run it on the server.")

    def add_arguments(self, parser):
        parser.add_argument('--save', action='store_true', help="Save the changes (without it, nothing is saved).")
        parser.add_argument('--replace', action='store_true',
                            help="Also change an ID an account already has when the directory's is different.")

    def handle(self, *args, save, replace, **options):
        try:
            people = graph.everyone()
        except Exception as error:  # the directory, the network or a refusal: nothing is changed
            raise CommandError("WPI's directory could not be read: %s" % error) from error
        users = list(get_user_model().objects.order_by('username'))
        matched, doubtful, unmatched = match(users, people)
        ids = decide(matched, users, replace)

        write = self.stdout.write
        if not save:
            for what, rows in (('Would fill', ids['filled']), ('Would replace', ids['replaced'])):
                for user, person in rows:
                    write('%s: %s -> %s' % (what, user.username, _address(person)))
        for user, person in ids['kept']:
            write("Kept, differs from %s (--replace to change): %s" % (_address(person), user.username))
        for user, other in ids['taken']:
            write('Left alone, its ID is already on %s: %s' % (other.username, user.username))
        for user, reason in doubtful:
            write('Doubtful, %s: %s' % (reason, user.username))
        for user in picker_made(unmatched, people):
            write("Not matched, the username is a directory nickname, not a login name: %s" % user.username)
        write('Directory: %d people. Accounts: %d. Filled %d, replaced %d, same %d, kept %d, no ID in the directory %d, '
              'ID on another account %d, doubtful %d, not in the directory %d.' % (
                  len(people), len(users), *(len(ids[name]) for name in (
                      'filled', 'replaced', 'same', 'kept', 'no_id', 'taken')), len(doubtful), len(unmatched)))
        if save:
            with transaction.atomic():
                get_user_model().objects.bulk_update(ids['changed'], ['student_id'], batch_size=500)
            write('Saved.')
        else:
            write('Nothing saved. Run again with --save to save.')
