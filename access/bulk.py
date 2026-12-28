"""
Bulk requests to the Student Activities Office: making one from the access waiting to go in, writing it in the SAO's
spreadsheet layout, and settling each line as WPI answers.

The SAO's form has a row per person: WPI ID, names, end date, time period, the access level, then building, floor,
room and reader columns, and Notes. LNL's levels are set up in WPI's system, so only the level is given; the building
columns and the time period stay empty. A removal has no column of its own, so it is the same row with "Please remove
this access level" in red in Notes, and the day the request is made as its end date. The file copies the form's look (column widths, the bold gray heading row, the
narrow italic OR column, its date format), so it reads as the SAO's own.
"""
import io

import openpyxl
import reversion
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import prefetch_related_objects
from django.utils import timezone
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Font, PatternFill

from .models import Access, AccessRequest, RequestLine

HEADERS = ('9 Digit WPI ID# *', 'First Name *', 'Last Name *', 'Access End Date (required for students)',
           'Time Period (example: 24/7, M-F 8-5) *', 'Access List/Level (if known)', 'OR', 'Building *', 'Floor',
           'Room Number', 'Lab/Room Name (if applicable)', 'Course Number (if applicable)',
           'Card Reader Number (optional, but helpful)', 'Notes')
REMOVE = "Please remove this access level"
#: Statuses waiting to be sent, and what sending makes them.
SENDING = {Access.TO_REQUEST: Access.REQUESTED, Access.TO_REMOVE: Access.REMOVAL_REQUESTED}


def waiting():
    """Access waiting to be sent: to request or to remove."""
    return Access.objects.filter(status__in=SENDING).select_related('person', 'level').order_by(
        'level', 'person__last_name', 'person__first_name')


def red_stars(text):
    """``text`` with each * bold and red, as the form marks a required column."""
    pieces = []
    for n, part in enumerate(text.split('*')):
        if n:
            pieces.append(TextBlock(InlineFont(b=True, color='FFFF0000'), '*'))
        if part:
            pieces.append(part)
    return CellRichText(*pieces)


def spreadsheet(lines):
    """The SAO's form filled in with ``lines`` (``RequestLine``), as .xlsx bytes."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(('Columns marked with * are required.',))
    sheet.append(HEADERS)
    sheet['A1'].font = Font(bold=True)
    for cell in (sheet['A1'],) + sheet[2]:
        if '*' in cell.value:
            cell.value = red_stars(cell.value)
    sheet.row_dimensions[2].height = 45
    # The form's theme colors as it shows them (white 25% darker, and blue accent 1 60% lighter for the columns saying
    # where), written out since openpyxl's own theme has a different blue.
    gray, blue = PatternFill('solid', fgColor='FFBFBFBF'), PatternFill('solid', fgColor='FFB4C6E7')
    for cell in sheet[2]:
        letter = cell.column_letter
        cell.fill = blue if letter in 'FHIJKLM' else gray
        cell.font = Font(bold=True, italic=letter == 'G')
        cell.alignment = Alignment(wrap_text=letter in 'DEFGKLM', horizontal='center' if letter == 'G' else None)
        sheet.column_dimensions[letter].width = 3.86 if letter == 'G' else 20.43
    for line in lines:
        person = line.access.person
        sheet.append((person.student_id, person.first_name, person.last_name, line.ends, None, line.access.level.name)
                     + (None,) * 7 + (REMOVE if line.removal else None,))
        # A number, as people type it, kept to 9 digits so a leading 0 shows; text would get Excel's warning mark.
        sheet.cell(row=sheet.max_row, column=1).number_format = '000000000'
        # People type their own names, and openpyxl writes text starting with = as a formula: keep names as text.
        for column in (2, 3, 6):
            sheet.cell(row=sheet.max_row, column=column).data_type = 's'
        if line.ends:
            sheet.cell(row=sheet.max_row, column=4).number_format = 'mm-dd-yy'
        if line.removal:
            sheet.cell(row=sheet.max_row, column=len(HEADERS)).font = Font(color='FFFF0000')
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


@transaction.atomic
def make(rows, user):
    """Make a request of ``rows`` (``Access`` waiting to be sent, each with a WPI ID): its lines, its file, and each
    row moved on to requested or removal requested. Rows sent or changed meanwhile are left out. Returns the request,
    or None if nothing was left to send."""
    rows = [row for row in Access.objects.select_for_update().filter(
        pk__in=[row.pk for row in rows], status__in=SENDING).select_related('person', 'level')
        if row.person.student_id]
    if not rows:
        return None
    request = AccessRequest(made_by=user)
    today = timezone.localdate()
    lines = [RequestLine(access=row, removal=row.status == Access.TO_REMOVE,
                         ends=today if row.status == Access.TO_REMOVE else row.ends) for row in rows]
    request.file.save('request.xlsx', ContentFile(spreadsheet(lines)), save=False)
    request.save()
    for line in lines:
        line.request = request
    RequestLine.objects.bulk_create(lines)
    if reversion.is_active():  # saved before its lines were; its history holds them, so the admin can bring it back
        # Its history names each line's person and level: read them all at once
        prefetch_related_objects([request], 'lines__access__person', 'lines__access__level')
        reversion.add_to_revision(request)
    for row in rows:
        row.status = SENDING[row.status]
        row.save(update_fields=['status', 'changed'])
    return request


@transaction.atomic
def settle(line, outcome, note='', again=True):
    """Mark a waiting line done or refused, and move its access on. Done makes it active (or removed). Refused, with
    ``again``, sends it back to be requested (or removed) again; without, drops the request and puts the access back to
    what WPI's system has: active with WPI's end date, or removed if WPI never had it. Either way the access's note
    says what WPI refused and why. Access changed by hand since it was sent is left alone. Returns whether the access
    moved."""
    line.outcome, line.note = outcome, note
    line.save(update_fields=['outcome', 'note'])
    access = Access.objects.select_for_update().get(pk=line.access_id)
    sent = Access.REMOVAL_REQUESTED if line.removal else Access.REQUESTED
    if access.status != sent:
        return False
    if outcome == RequestLine.DONE:
        access.status = Access.REMOVED if line.removal else Access.ACTIVE
    else:
        what = ("to remove it" if line.removal else "a new end date of %s" % (line.ends or "never") if access.in_wpi
                else "it")
        said = "WPI refused %s%s%s" % (what, ": %s" % note if note else "", "" if again else "; dropped")
        access.add_note(said)
        if again:
            access.status = Access.TO_REMOVE if line.removal else Access.TO_REQUEST
        elif access.in_wpi:
            access.back_to_wpi()
        else:
            access.status = Access.REMOVED
    access.save(update_fields=['status', 'ends', 'in_wpi', 'wpi_ends', 'note', 'changed'])
    return True
