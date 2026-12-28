"""
Small helpers the event models share: reading a relation's loaded rows, a fund's name, the site's address, and the 2012 events' manager.
"""
from django.core.exceptions import ValidationError
from polymorphic.models import PolymorphicManager


def fund_name(record):
    """The Workday fund an event or a client pays from, in words. The funds are rows in the admin (``finance.WorkdayFund``),
    and records keep the number."""
    from finance.models import workday_fund_name
    return workday_fund_name(record.workday_fund)


def get_host():
    """The site's address, for links in calendar files and emails: what ``get_base_url`` gives an email's template."""
    from data.templatetags.lnldb_tags import get_base_url
    return get_base_url({})


def rows_of(relation, *related):
    """A relation's rows, such as ``event.positions``: those the page loaded with it (a prefetch), else one query that
    loads ``related`` too. For a property read both on one event and on a page of them."""
    return relation.all() if loaded(relation) is not None else relation.select_related(*related)


def loaded(relation):
    """The rows of a relation, such as ``event.positions``, that the page loaded with it (a prefetch), as a list. None
    when it didn't, so the caller can ask the database for just what it needs."""
    # Django keeps a prefetch here and offers no public way to ask, so this line is the only one that reads it
    return relation.all()._result_cache


def keep_last_purpose(row):
    """For ``clean`` on a row the site finds by its ``purpose``, whatever it is called: the last row with a purpose keeps
    it. Several may have the same one."""
    others = type(row).objects.exclude(pk=row.pk)
    had = type(row).objects.filter(pk=row.pk).values_list('purpose', flat=True).first()
    if had and had != row.purpose and not others.filter(purpose=had).exists():
        raise ValidationError({'purpose': 'One %s has to have "%s". Give it to another %s first.' % (
            row._meta.verbose_name, row.Purpose(had).label, row._meta.verbose_name)})


def has_row(relation, **values):
    """Whether a relation, such as ``event.positions``, has a row with these values (``person_id=user.pk``): answered
    from the rows the page loaded with it, else by asking the database for just that. A value of None matches nothing:
    it is somebody with no account, who must never be taken for a wanted row's missing person."""
    if None in values.values():
        return False
    rows = loaded(relation)
    if rows is None:
        return relation.filter(**values).exists()
    return any(all(getattr(row, name) == value for name, value in values.items()) for row in rows)


class OptimizedEventManager(PolymorphicManager):
    """``Event.objects``: loads the three 2012 service levels in the same query."""

    def get_queryset(self):
        return super().get_queryset()\
                                                 .select_related('lighting')\
                                                 .select_related('sound')\
                                                 .select_related('projection')
