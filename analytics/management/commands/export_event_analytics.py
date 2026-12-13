"""Write the event analytics workbook to a file, as the Trends page's download does."""
from django.core.management.base import BaseCommand, CommandError

from analytics import spreadsheet
from analytics.facts import build_facts, charge_lines
from analytics.metrics import Options


def fiscal_year(value):
    """``27`` or ``2027`` as 2027."""
    year = int(value)
    return year + 2000 if year < 100 else year


class Command(BaseCommand):
    help = "Write the event analytics workbook (Trends, Rentals & ROI, the data sheets and Read me) to an .xlsx file."

    def add_arguments(self, parser):
        parser.add_argument('--from', dest='first', type=fiscal_year, required=True, help="First fiscal year: 25 or 2025.")
        parser.add_argument('--to', dest='last', type=fiscal_year, required=True, help="Last fiscal year.")
        parser.add_argument('--out', required=True, help="The file to write.")
        parser.add_argument('--not-confirmed', action='store_true', help="Count events not confirmed yet.")
        parser.add_argument('--without-lnl-own', action='store_true', help="Leave LNL's own events out.")

    def handle(self, *args, **options):
        if options['first'] > options['last']:
            raise CommandError('--from comes after --to.')
        settings = Options(first_fy=options['first'], last_fy=options['last'],
                           include_not_confirmed=options['not_confirmed'],
                           include_lnl_own=not options['without_lnl_own'])
        facts = build_facts(settings.first_fy, settings.last_fy)
        data = spreadsheet.build(facts, charge_lines(facts), settings)
        with open(options['out'], 'wb') as handle:
            handle.write(data)
        self.stdout.write('Wrote %s (%s events).' % (options['out'], len(facts)))
