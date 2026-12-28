"""
The file picker for Workday exports, CSV or .xlsx, one file or several.
"""
from django import forms
from django.core.exceptions import ValidationError

from finance.forms.fields import finance_form_helper
from finance.importers import CSV_EXTENSIONS, XLSX_EXTENSIONS


class MultipleFileInput(forms.FileInput):
    """ A file picker that takes several files at once. """
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """ A file field whose cleaned value is a list of the files chosen, one or more. """

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            if not data:
                return [single(None, initial)]
            return [single(item, initial) for item in data]
        return [single(data, initial)]


class WorkdayCSVUploadForm(forms.Form):
    """
    The file picker at the top of the ingestion queue.

    Takes a journal export, Workday's Purchase Order Status report, or one of
    each at once. Validation here is only what can be judged from the file
    itself: extension and size. Whether the contents are really an export is
    the importer's call, and it can say something far more useful about a file
    that is not.
    """
    csv_file = MultipleFileField(
        label="Workday export",
        help_text='A .csv or .xlsx from Workday: the journal export, the Purchase Order Status report, or both. '
                  'Lines already imported are skipped.',
        widget=MultipleFileInput(attrs={
            'accept': ('.csv,.tsv,.txt,.xlsx,.xlsm,text/csv,'
                       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            'class': 'hidden-file-input'}))
    dry_run = forms.BooleanField(
        required=False, initial=False, label="Preview only",
        help_text='Check the file without saving anything.')

    def __init__(self, *args, **kwargs):
        """ Render without a ``<form>`` tag; the template supplies one. """
        super().__init__(*args, **kwargs)
        self.helper = finance_form_helper()

    def clean_csv_file(self):
        """
        Reject anything that is obviously not a Workday export, and more than two files.

        The size cap is a sanity check rather than a real limit: a year of
        journal lines is a few hundred kilobytes, so 15 MB means somebody
        picked the wrong file.
        """
        files = self.cleaned_data['csv_file']
        if len(files) > 2:
            raise ValidationError("Upload one journal export and one purchase order report at a time.")
        for f in files:
            name = (f.name or '').lower()
            if not name.endswith(CSV_EXTENSIONS + XLSX_EXTENSIONS):
                raise ValidationError(
                    "%s is neither a CSV nor an .xlsx workbook. Export it from Workday in either "
                    "format. (Old .xls files need saving as .xlsx first.)" % (f.name or "That file"))
            if f.size > 15 * 1024 * 1024:
                raise ValidationError("%s is larger than 15 MB. Check that it is a Workday export."
                                      % (f.name or "That file"))
        return files
