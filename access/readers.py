"""
Reading the card access report: one row per reader and level, with the columns Category (the level, as WPI names it),
Building, Card Reader (its code, then where it is) and Access Level (when it opens). A level named in the file gets
exactly the file's readers; rows for a level the site doesn't have are skipped, and counted.
"""
import openpyxl
from django.db import transaction

from .models import AccessLevel, Reader

COLUMNS = ('category', 'building', 'card reader', 'access level')


class ReportError(ValueError):
    """The file isn't a card access report this can read."""


def read_rows(upload):
    """Each row of the report as (level name, building, reader, schedule). Raises ``ReportError``."""
    try:
        sheet = openpyxl.load_workbook(upload, read_only=True, data_only=True).active
    except Exception as error:
        raise ReportError("That isn't a spreadsheet this can open (%s)." % error)
    rows = sheet.iter_rows(values_only=True)
    for row in rows:
        names = [str(cell or '').strip().lower() for cell in row]
        if all(column in names for column in COLUMNS):
            at = [names.index(column) for column in COLUMNS]
            break
    else:
        raise ReportError("No header row with the columns %s." % ', '.join(c.title() for c in COLUMNS))
    for row in rows:
        values = [str(row[i]).strip() if i < len(row) and row[i] is not None else '' for i in at]
        if values[0] and values[2]:
            yield tuple(values)


@transaction.atomic
def load(upload):
    """Load the report. Returns (readers saved, levels updated, the names of levels skipped with their row counts)."""
    levels = {level.name: level for level in AccessLevel.objects.all()}
    wanted, skipped, saved = {}, {}, set()
    for level_name, building, reader, schedule in read_rows(upload):
        level = levels.get(level_name)
        if level is None:
            skipped[level_name] = skipped.get(level_name, 0) + 1
            continue
        code, _, name = reader.partition(' ')
        row, _ = Reader.objects.update_or_create(code=code, defaults={
            'name': name.strip(), 'building': building, 'schedule': schedule})
        wanted.setdefault(level, set()).add(row.pk)
        saved.add(row.pk)
    for level, readers in wanted.items():
        level.readers.set(readers)
    return len(saved), len(wanted), skipped
