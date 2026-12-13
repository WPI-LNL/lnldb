"""The half of check_analytics that runs inside Django, on a scratch database.

    analytics_worker.py <out.json> <today YYYY-MM-DD or ''> <1 to count events not confirmed> <year> ...
"""
import datetime
import json
import sys

import django

django.setup()

from analytics.facts import build_facts, charge_lines  # noqa: E402
from analytics.metrics import Options, year_figures  # noqa: E402


def main(out, today, not_confirmed, *years):
    years = sorted(int(year) for year in years)
    options = Options(first_fy=years[0], last_fy=years[-1], include_not_confirmed=not_confirmed == '1',
                      today=datetime.date.fromisoformat(today) if today else datetime.date.today())
    facts = build_facts(years[0], years[-1])
    figures = year_figures(facts, charge_lines(facts), options)
    with open(out, 'w', encoding='utf8') as handle:
        json.dump({str(year): {name: str(value) for name, value in values.items()}
                   for year, values in figures.items()}, handle)


if __name__ == '__main__':
    main(*sys.argv[1:])
