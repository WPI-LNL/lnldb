"""
The books file from the command line: the same export, check and import as the admin's *Books exports and imports* page
(``finance/books/``). For a rehearsal on a copy, and for a file too big for the web server::

    python manage.py finance_books export                          # lnl-books-<today>.zip here
    python manage.py finance_books export --output /safe/place.zip
    python manage.py finance_books export --without-files          # leave the receipts out
    python manage.py finance_books export --without-history        # leave each record's history out

    python manage.py finance_books check lnl-books-2026-12-11.zip  # what an import would do; changes nothing
    python manage.py finance_books import lnl-books-2026-12-11.zip --as webmaster
    python manage.py finance_books import FILE --people blank      # or --people credit --credit-to USERNAME
    python manage.py finance_books import FILE --replace           # clear the books here first
    python manage.py finance_books import FILE --take-billing      # the move: the file's billing wins

An import runs the check first and stops on anything it finds. ``--replace`` is the deliberate way past books that are
not empty; the admin asks for typed words instead.
"""
import os

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from finance.books.export import file_name, write_books
from finance.books.load import Options, check, load


class Command(BaseCommand):
    help = "Export, check or import the books file (a zip of CSV files)."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest='action', required=True)
        export = actions.add_parser('export', help="Write the books file.")
        export.add_argument('--output', help="Where to write it. Default: lnl-books-<today>.zip in this folder.")
        export.add_argument('--without-files', action='store_true', help="Leave the receipts and kept invoices out.")
        export.add_argument('--without-history', action='store_true', help="Leave each record's history out.")
        export.add_argument('--as', dest='username', help="The username to log it under.")
        for name, about in (('check', "Say what importing a books file would do, and change nothing."),
                            ('import', "Import a books file into empty books.")):
            action = actions.add_parser(name, help=about)
            action.add_argument('file')
            action.add_argument('--people', choices=('stop', 'blank', 'credit'), default='stop',
                                help="What to do with usernames this database does not have.")
            action.add_argument('--credit-to', default='', help="The username to credit them to, with --people credit.")
            action.add_argument('--replace', action='store_true', help="Clear the books here first.")
            action.add_argument('--take-billing', action='store_true',
                                help="Write the file's bills, No bill needed and event billing over the ones here "
                                     "(the move off the laptop).")
            action.add_argument('--as', dest='username', help="The username to log it under.")

    def handle(self, *args, **options):
        by = None
        if options.get('username'):
            by = User.objects.filter(username=options['username']).first()
            if by is None:
                raise CommandError("No one has the username %s." % options['username'])
        if options['action'] == 'export':
            return self.export(by, options)
        choices = Options(people=options['people'], credit_to=options['credit_to'], replace=options['replace'],
                          take_billing=options['take_billing'])
        try:
            books = open(options['file'], 'rb')
        except OSError as error:
            raise CommandError(str(error)) from error
        with books:
            if options['action'] == 'check':
                report, log = check(books, choices), None
            else:
                report, log = load(books, choices, by=by, file_name=os.path.basename(options['file']))
        self.show(report)
        if not report.ok:
            raise CommandError("Stopped: nothing was changed.")
        if log is not None:
            self.stdout.write(self.style.SUCCESS("Imported: %s rows. Logged as books transfer %s." % (
                sum(report.counts.values()), log.pk)))
        else:
            self.stdout.write(self.style.SUCCESS("Nothing stops this import. Nothing was changed."))

    def export(self, by, options):
        output = options['output'] or file_name()
        if os.path.exists(output):
            raise CommandError("%s is already there. Move it, or name another file with --output." % output)
        # The file is the books, so only the account that made it can read it.
        made = os.open(output, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
        with os.fdopen(made, 'w+b') as out:
            done = write_books(out, by=by, with_files=not options['without_files'], name=os.path.basename(output),
                               with_history=not options['without_history'])
        self.stdout.write("Wrote %s: %s rows in %s files. SHA-256 %s." % (
            output, sum(done.counts.values()), len(done.counts), done.sha256))
        missing = done.report.get('missing_files')
        if missing:
            self.stdout.write(self.style.WARNING("Not found in storage, so not in the file: %s" % ', '.join(missing)))

    def show(self, report):
        """The report, as plain lines."""
        out = self.stdout.write
        for problem in report.problems:
            out(self.style.ERROR("Stops it: %s" % problem))
        for event in report.events:
            out(self.style.ERROR("Event not found here: %(id)s, %(name)s, %(start)s" % event))
        for client in report.clients:
            out(self.style.ERROR("Client not found here: %(id)s, %(name)s" % client))
        for name in report.people:
            out(self.style.ERROR("Person not found here: %s" % name))
        for bill in report.multibills:
            out(self.style.ERROR("Multi-bill not found here: %(id)s, %(name)s" % bill))
        for figure in report.figures:
            out(self.style.ERROR("Figure would not match: %(figure)s of %(of)s, %(file)s in the file, %(here)s here" %
                                 figure))
        for warning in report.warnings:
            out(self.style.WARNING(warning))
        for note in report.notes:
            out(note)
        for row in report.balances:
            out("Balances differ: %(what)s, %(file)s in the file, %(here)s here" % row)
        if report.counts:
            out("Rows: " + ', '.join('%s %s' % (n, c) for n, c in report.counts.items()))
        if report.renumbered:
            out("Given a new id: " + ', '.join('%s %s' % (n, c) for n, c in report.renumbered.items()))
