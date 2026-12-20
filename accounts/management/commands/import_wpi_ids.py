"""Fills in WPI IDs from a list of users exported from Microsoft Entra (Users, *Download users*, as a CSV), once, for
the accounts made before logins filled them in (``accounts.graph.fill_wpi_id``).

A row is matched to an account by the part of its user principal name (or its mail) before the @, which is the
LNLDB's username, or else by the whole email address. Its ``employeeId`` is the WPI ID. Nothing is saved without
``--save``; without it, the command only says what it would do. An account that already has a different ID keeps it
unless ``--replace`` is given. An ID that another account already has is never given to a second one, since a card
swipe finds people by it.

The file holds every person's WPI ID: copy it to the server only to run this, and delete it afterwards.
"""
import csv

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.graph import wpi_id

USERNAME_COLUMNS = ('userprincipalname', 'mail', 'mailnickname')
ID_COLUMNS = ('employeeid', 'employee id')


def _column(header, names):
    """The first of ``names`` in the file's header, whatever its case and spaces, or None."""
    found = {name.strip().lower(): name for name in header}
    return next((found[name] for name in names if name in found), None)


class Command(BaseCommand):
    help = "Fill in WPI IDs from Microsoft Entra's list of users (a CSV). Says what it would do unless --save is given."

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--save', action='store_true', help="Save the changes (without it, nothing is saved).")
        parser.add_argument('--replace', action='store_true',
                            help="Also change an ID an account already has when the file's is different.")

    def handle(self, *args, file, save, replace, **options):
        try:
            with open(file, newline='', encoding='utf-8-sig') as opened:  # Entra and Excel start with a BOM
                rows = list(csv.DictReader(opened))
        except OSError as error:
            raise CommandError(error)
        header = list(rows[0]) if rows else []
        id_column = _column(header, ID_COLUMNS)
        name_columns = [column for column in (_column(header, (name,)) for name in USERNAME_COLUMNS) if column]
        if not id_column or not name_columns:
            raise CommandError("The file needs an employeeId column and a userPrincipalName or mail column. "
                               "In Entra's Download users, include employeeId.")

        users = get_user_model().objects.all()
        by_username = {user.username.lower(): user for user in users}
        by_email = {user.email.lower(): user for user in users if user.email}
        holder = {user.student_id: user for user in users if user.student_id}

        counts = {'filled': 0, 'same': 0, 'replaced': 0, 'kept': 0, 'no account': 0, 'no ID': 0, 'taken': 0}
        changed, kept, clashes = [], [], []
        seen = set()
        for row in rows:
            number = wpi_id(row.get(id_column))
            if number is None:
                counts['no ID'] += 1
                continue
            user = None
            for column in name_columns:
                value = (row.get(column) or '').strip().lower()
                user = by_username.get(value.split('@')[0]) or by_email.get(value)
                if user:
                    break
            if user is None:
                counts['no account'] += 1
                continue
            if user.pk in seen:
                continue
            seen.add(user.pk)
            if user.student_id == number:
                counts['same'] += 1
                continue
            other = holder.get(number)
            if other is not None and other.pk != user.pk:
                counts['taken'] += 1
                clashes.append('%s (already on %s)' % (user.username, other.username))
                continue
            if user.student_id and not replace:
                counts['kept'] += 1
                kept.append(user.username)
                continue
            counts['replaced' if user.student_id else 'filled'] += 1
            if user.student_id:
                holder.pop(user.student_id, None)
            user.student_id = number
            holder[number] = user
            changed.append(user)

        if save:
            with transaction.atomic():
                get_user_model().objects.bulk_update(changed, ['student_id'], batch_size=500)
        self.stdout.write(', '.join('%s %d' % (what, count) for what, count in counts.items()))
        if kept:
            self.stdout.write("Kept their own ID, which differs from the file's (use --replace to change): "
                              + ', '.join(sorted(kept)))
        if clashes:
            self.stdout.write("Left alone, the file's ID is another account's: " + ', '.join(sorted(clashes)))
        self.stdout.write('Saved.' if save else 'Nothing saved. Run again with --save to save.')
