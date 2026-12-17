"""
Export the books file from the command line, the same file the admin's *Books transfers* page makes
(``finance/books/``). For a rehearsal on a copy, and for a file too big for the web server::

    python manage.py finance_books export                          # lnl-books-<today>.zip here
    python manage.py finance_books export --output /safe/place.zip
    python manage.py finance_books export --without-files          # leave the receipts out

Checking and importing a file come in the plan's next phase (``docs/plans/finance-books-transfer.md``).
"""
import os

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from finance.books.export import file_name, write_books


class Command(BaseCommand):
    help = "Export the books file (a zip of CSV files)."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest='action', required=True)
        export = actions.add_parser('export', help="Write the books file.")
        export.add_argument('--output', help="Where to write it. Default: lnl-books-<today>.zip in this folder.")
        export.add_argument('--without-files', action='store_true', help="Leave the receipts and kept invoices out.")
        export.add_argument('--as', dest='username', help="The username to log it under.")

    def handle(self, *args, **options):
        by = None
        if options['username']:
            by = User.objects.filter(username=options['username']).first()
            if by is None:
                raise CommandError("No one has the username %s." % options['username'])
        output = options['output'] or file_name()
        if os.path.exists(output):
            raise CommandError("%s is already there. Move it, or name another file with --output." % output)
        with open(output, 'w+b') as out:
            done = write_books(out, by=by, with_files=not options['without_files'], name=os.path.basename(output))
        self.stdout.write("Wrote %s: %s rows in %s files. SHA-256 %s." % (
            output, sum(done.counts.values()), len(done.counts), done.sha256))
        missing = done.report.get('missing_files')
        if missing:
            self.stdout.write(self.style.WARNING("Not found in storage, so not in the file: %s" % ', '.join(missing)))
