"""
Logs that keep what happened: each check the Treasurer saved past, each
export or import of the books file, and reports kept as they stood.
"""
import reversion
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.db import models

from finance.kept import KeptCopy


# ---------------------------------------------------------------------------
# Overrides
#
# Most of finance's rules say how things normally go: SGA numbers a request
# A.27.16, a year has one budget, SGA doesn't approve less than LNL has spent.
# When things go differently the Treasurer can save anyway, saying why, and
# the books carry on without a code change. Each time is recorded here, so it
# can be found again. See finance.checks.
# ---------------------------------------------------------------------------

class RuleOverride(models.Model):
    """
    One check the Treasurer saved past: which record, which rule, what the
    page said, the value it was about, and why.

    A record keeps its override while the value it was about stays the same,
    so it is not asked again every time something else on it changes. When a
    later save no longer trips the check (the number was fixed, say) the
    override is marked as no longer needed, and kept.
    """
    icon = 'exclamation-triangle'

    content_type = models.ForeignKey('contenttypes.ContentType', on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    record = GenericForeignKey('content_type', 'object_id')
    rule = models.CharField(max_length=64, help_text="Which check, as finance.checks.RULES names it.")
    message = models.TextField(help_text="What the page said when it was overridden.")
    fingerprint = models.CharField(
        max_length=255, blank=True,
        help_text="The value the check was about. A different value asks again.")
    reason = models.TextField(help_text="Why it was saved anyway, in the words of whoever did.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='finance_overrides')
    created_on = models.DateTimeField(auto_now_add=True)
    cleared_on = models.DateTimeField(
        null=True, blank=True,
        help_text="When a later save stopped tripping the check, so the override was no longer "
                  "needed. Blank while it is in effect.")

    class Meta:
        ordering = ('-created_on', '-pk')
        verbose_name = "override"
        indexes = [models.Index(fields=('content_type', 'object_id'),
                                name='finance_override_record')]

    def __str__(self):
        return "%s: %s" % (self.rule, self.reason)

    @property
    def in_effect(self):
        return self.cleared_on is None


class BooksTransfer(models.Model):
    """
    One export or import of the books file (``finance/books/``): who, when, which file, and what was in it.

    An export changes no row, so this log is where it shows. The file itself is not kept on the server; its SHA-256
    says which one it was. ``transfer_books`` is the permission for both, and an import also needs a superuser.
    """
    EXPORT, IMPORT = 'export', 'import'

    direction = models.CharField(max_length=6, choices=((EXPORT, "Export"), (IMPORT, "Import")))
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                           related_name='+', help_text="Empty when it was run from the command line.")
    at = models.DateTimeField(auto_now_add=True)
    file_name = models.CharField(max_length=255)
    sha256 = models.CharField("SHA-256", max_length=64)
    format_version = models.PositiveSmallIntegerField()
    release = models.CharField(max_length=64, blank=True, help_text="The lnldb commit that ran it.")
    with_files = models.BooleanField(default=True, help_text="Whether receipts and kept invoices were in the file.")
    counts = models.JSONField(default=dict, blank=True, help_text="Rows in each CSV.")
    report = models.JSONField(default=dict, blank=True, help_text="For an import: what the check found.")
    decisions = models.JSONField(default=dict, blank=True, help_text="For an import: what was decided on the check page.")

    class Meta:
        verbose_name = 'books transfer'
        verbose_name_plural = 'books exports and imports'
        ordering = ('-at', '-pk')
        permissions = (
            ('transfer_books', 'Export the books file, or import one (with superuser)'),
        )

    def __str__(self):
        return '%s of %s' % (self.get_direction_display(), self.file_name)


@reversion.register()
class KeptReport(KeptCopy):
    """
    A report as it stood when somebody kept it on its page. A later entry, bill or correction doesn't change it, and
    nothing reads it to work a figure out. Every reader of finance's reports is shown the same tables, so any of them
    may open one, in the admin too.
    """
    SHAPED_BY = ('finance.view_subledger',)

    kept_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta(KeptCopy.Meta):
        abstract = False
