"""A page of settings: a model with one row, edited in the admin, such as ``data.ClubDetails`` and ``events.EventRules``."""
import threading
from contextlib import contextmanager

from django.core.signals import request_finished, request_started
from django.db import DatabaseError, models
from django.dispatch import receiver

#: ``rows`` is what this request or scheduled job has read. Outside one there is none, so the row is read each time.
_kept = threading.local()


@receiver(request_started)
def _start(**kwargs):
    _kept.rows = {}


@receiver(request_finished)
def _finish(**kwargs):
    _kept.rows = None


@contextmanager
def read_once():
    """Read each row once in here, as in a request, for a scheduled job that sends many emails."""
    before, _kept.rows = getattr(_kept, 'rows', None), {}
    try:
        yield
    finally:
        _kept.rows = before


class SettingsRow(models.Model):
    """One row of settings. ``load`` gives it. What the fields default to is what a site with no row goes by."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        """Always row 1, so there is never a second."""
        self.pk = 1
        kwargs.pop('force_insert', None)
        super().save(*args, **kwargs)
        (getattr(_kept, 'rows', None) or {}).pop(type(self), None)

    @classmethod
    def load(cls):
        """The row, read once a request or scheduled job, or the defaults when it or its table isn't there. Pages for
        when something is wrong read it too, so a database that doesn't answer gives the defaults as well."""
        kept = getattr(_kept, 'rows', None)
        if kept is not None and cls in kept:
            return kept[cls]
        try:
            row = cls.objects.filter(pk=1).first() or cls()
        except DatabaseError:
            return cls()
        if kept is not None:
            kept[cls] = row
        return row
