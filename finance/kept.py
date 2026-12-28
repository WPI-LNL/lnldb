"""Reports kept as they stood: what finance's Reports tab and analytics' share.

A copy is a report's figures as the CSV it downloaded as that day, so nothing changed later changes it. Each app has a
table of its own for them (``KeptReport``), and nothing reads one to work a figure out.
"""
import csv
import io
import re
from collections import namedtuple
from itertools import groupby

from django.db import models
from django.urls import reverse
from django.utils import timezone

# ``finance.reports`` is imported where it is used: it imports the models, and they import this.

#: One table of a copy: its title, '' for a report of one table, its column names, which hold only figures, and its rows.
Table = namedtuple('Table', 'title header rows')
_FIGURE = re.compile(r'-?\d+(\.\d+)?$')
_MONEY = re.compile(r'-?\d+\.\d\d$')


class KeptCopy(models.Model):
    """What every kept copy has. The concrete models add ``kept_by``: the docs build can't take a relation declared here."""
    #: The permissions that change what a report shows its reader. Somebody else's copy opens only for a reader with all.
    SHAPED_BY = ()

    slug = models.SlugField(max_length=40, help_text="Which report it is.")
    title = models.CharField(max_length=120)
    period = models.CharField(max_length=120, help_text="What it covers, in words.")
    address = models.CharField(max_length=500, blank=True, help_text="The choices it was made with.")
    filename = models.CharField(max_length=160)
    figures = models.TextField(help_text="The report's tables, as CSV.")
    note = models.CharField(max_length=120, blank=True, help_text="What it was kept for.")
    kept_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True
        ordering = ('-kept_on', '-pk')

    def __str__(self):
        return '%s, %s' % (self.title, self.period)

    def may_read(self, user):
        return self.kept_by_id == user.pk or user.has_perms(self.SHAPED_BY)

    def may_delete(self, user):
        """Its keeper, or somebody who may delete any copy and may read this one."""
        return self.kept_by_id == user.pk or (
            user.has_perm('%s.delete_%s' % (self._meta.app_label, self._meta.model_name)) and self.may_read(user))

    @classmethod
    def keep(cls, request, report, covers, address):
        """Keep ``report`` (a ``finance.reports.Report``) as it stands now."""
        from finance.reports import as_csv
        return cls.objects.create(
            slug=report.slug, title=report.title, period=covers[:120], address=address[:500], filename=report.filename,
            figures=as_csv(report), note=request.POST.get('note', '').strip()[:120], kept_by=request.user)

    @property
    def saved_as(self):
        """The file's name, with the day it was kept."""
        name, _, ending = self.filename.rpartition('.')
        return '%s-kept-%s.%s' % (name, timezone.localtime(self.kept_on).date().isoformat(), ending)

    def tables(self):
        return tables(self.figures)

    def notice(self):
        return notice(self.figures)


def listed(copies, user):
    """The copies this person may read, each with where its page, its report as it is today and its Delete button lead
    (None when they may not delete it)."""
    found = [copy for copy in copies if copy.may_read(user)]
    for copy in found:
        area = copy._meta.app_label
        copy.url = reverse(area + ':kept', args=[copy.pk])
        copy.today_url = reverse(area + ':report', args=[copy.slug]) + ('?' + copy.address if copy.address else '')
        copy.delete_url = reverse(area + ':delete-kept', args=[copy.pk]) if copy.may_delete(user) else None
    return found


def tables(text):
    """A copy's CSV as the tables ``finance.reports.as_csv`` made it from. A cell is ``(words, whether it is a figure)``."""
    rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    if [] in rows:
        blocks = [list(block) for blank, block in groupby(rows, key=lambda row: not row) if not blank]
        return [_table(block[0][0], block[1], block[2:]) for block in blocks if len(block) > 1]
    if not rows:
        return []
    header, rows = rows[0], rows[1:]
    if header[0] == 'Section' and rows:
        return [_table(title, header[1:], [row[1:] for row in part]) for title, part in groupby(rows, key=lambda row: row[0])]
    # A report whose sections were all empty still shows its columns, and that there was nothing in it.
    return [_table('', header[header[0] == 'Section':], rows)]


def notice(text):
    """What a copy's report opened with (``Report.notice``), which its CSV has on a line of its own first, or ''."""
    rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    return _words(rows[0][0]) if len(rows) > 1 and len(rows[0]) == 1 and not rows[1] else ''


def _table(title, header, rows):
    """A column is one of figures when everything in it is a number, but for the first, which names the row."""
    figures = [place > 0 and any(row[place:place + 1] != [''] for row in rows)
               and all(_FIGURE.match(cell) for row in rows for cell in row[place:place + 1] if cell)
               for place in range(len(header))]
    return Table(_words(title), [(_words(name), figure) for name, figure in zip(header, figures)],
                 [[(_figure(cell) if figure else _words(cell), figure) for cell, figure in zip(row, figures)] for row in rows])


def _words(cell):
    """Without the apostrophe ``csv_cell`` put in front for Excel."""
    from finance.reports import FORMULA_STARTS
    return cell[1:] if cell[:1] == "'" and cell[1:].startswith(FORMULA_STARTS) else cell


def _figure(cell):
    """A figure as the site writes one: thousands apart, and in parentheses below zero. The file doesn't say which are
    dollars, so there is no sign on them."""
    if not _MONEY.match(cell):
        return cell
    whole, cents = cell.lstrip('-').split('.')
    written = '%s.%s' % (format(int(whole), ','), cents)
    return '(%s)' % written if cell.startswith('-') and written != '0.00' else written
