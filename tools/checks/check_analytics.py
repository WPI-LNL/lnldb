"""Check event analytics' figures against figures someone already trusts, on a copy of a database.

Works on a scratch copy only. Run it from the top of the repository with your virtualenv's Python:

    python tools/checks/check_analytics.py --db <database to copy> --expect <expected figures.json> \\
        [--choices <choices.json>] [--today YYYY-MM-DD]

It copies the database into runtime/checks/, migrates the copy to this branch, loads the choices file (client types,
events left out and rules that name something real; see load_analytics_choices) and classifies every charge line, then
works out each fiscal year's headline figures and compares them with the expected ones, printing each difference.

The expected file holds the years and their figures, and the day the figures were measured on (``today``) and whether
events not confirmed yet were counted (``include_not_confirmed``):

    {"today": "2026-12-08", "include_not_confirmed": true,
     "years": {"2025": {"events": 12, "full_price": "1234.56", ...}}}

The figures are those of analytics.metrics.year_figures. Neither file belongs in the repository when it holds real
figures or names: keep both in runtime/, which git ignores. The exit code is 1 if a figure differs.
"""
import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from scratch import (HERE, ROOT, CheckError, copy_sqlite, default_database, django_env, last_lines, run_django,
                     scratch_folder, sqlite_url)


def manage(env, *args):
    result = run_django([ROOT / 'manage.py', *args, '--settings=scratch_settings'], env)
    if result.returncode:
        raise CheckError('manage.py %s failed:\n%s' % (args[0], last_lines(result.stderr)))
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--db', help="The SQLite database to copy. Default: your runtime/lnldb.db.")
    parser.add_argument('--expect', required=True, help="The expected figures, as JSON.")
    parser.add_argument('--choices', help="A choices file for load_analytics_choices.")
    parser.add_argument('--today', help="The day to measure as of. Default: the expected file's, else today.")
    options = parser.parse_args()
    try:
        expected = json.loads(Path(options.expect).read_text(encoding='utf8'))
        source = Path(options.db) if options.db else default_database()
        if source is None:
            raise CheckError('There is no database to copy. Give --db.')
        with scratch_folder() as folder:
            copy = folder / 'analytics.db'
            copy_sqlite(source, copy)
            env = django_env(folder, sqlite_url(copy))
            print('Migrating a copy of %s ...' % source)
            manage(env, 'migrate', '--noinput')
            if options.choices:
                print(manage(env, 'load_analytics_choices', str(Path(options.choices).resolve())).strip().splitlines()[-1])
            print(manage(env, 'classify_charges').strip().splitlines()[-1])
            out = folder / 'figures.json'
            today = options.today or expected.get('today', '')
            result = run_django([HERE / 'analytics_worker.py', out, today,
                                 '1' if expected.get('include_not_confirmed') else '0',
                                 *sorted(expected['years'])], env)
            if result.returncode:
                raise CheckError(last_lines(result.stderr))
            found = json.loads(out.read_text(encoding='utf8'))
    except CheckError as problem:
        print(problem, file=sys.stderr)
        return 1
    return compare(expected['years'], found)


def compare(expected, found):
    differ = 0
    for year in sorted(expected):
        for figure, want in expected[year].items():
            got = found.get(year, {}).get(figure)
            same = got is not None and Decimal(str(got)) == Decimal(str(want))
            differ += not same
            word = 'ok' if same else 'DIFFERS'
            print('%-8s FY%s %-18s expected %-12s found %s' % (word, year[-2:], figure, want, got))
    plural = '' if differ == 1 else 's'
    print('\n%s' % ('Every figure matches.' if not differ else '%s figure%s differ.' % (differ, plural)))
    return 1 if differ else 0


if __name__ == '__main__':
    sys.exit(main())
