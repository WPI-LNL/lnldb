"""
Helpers for the finance tests: seeded rows by slug, the base class for page
tests, a mixin that clears the cached table reads, and the events and bills the
billing tests build.

Spend categories, fund sources and revenue sources are rows now rather than
enum members, so tests look them up by slug. The rows themselves come from
finance/reference.json, which the test runner loads when the test database is
built.
"""
import datetime
import unittest
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.utils import timezone
from pypdf import PdfWriter
from weasyprint import HTML

from data.tests.util import ViewTestCase
from events.models import StatusChange
from events.tests.generators import Event2019Factory
from finance.models import (Billing, BillingEmail, Encumbrance, FundSource, MultiBilling, MultiBillingEmail,
                            RevenueSource, SpendCategory, WorkdayTransaction, reset_finance_cache)


def category(slug='consumables'):
    """ A seeded :class:`SpendCategory` by slug. """
    return SpendCategory.objects.get(slug=slug)


def fund(slug='legacy'):
    return FundSource.objects.get(slug=slug)


def revenue_source(slug='donations'):
    return RevenueSource.objects.get(slug=slug)


def encumbrance(description, logged_on):
    """
    An :class:`Encumbrance` logged on ``logged_on``, which its open lines are
    dated. ``created_on`` is set on create whatever is passed, so it is moved
    afterwards.
    """
    header = Encumbrance.objects.create(description=description)
    Encumbrance.objects.filter(pk=header.pk).update(
        created_on=timezone.make_aware(datetime.datetime.combine(logged_on, datetime.time(12))))
    header.refresh_from_db()
    return header


def clear_caches():
    """
    Drop the in-memory partition codes.

    A rollback at the end of a test does not fire the signals that normally
    invalidate that cache, so a test creating its own codes would otherwise
    leak them into the next one.
    """
    reset_finance_cache('codes')


def blank_page(html, pdf_file, **_):
    """ Stands in for ``write_weasyprint_pdf``: one blank page, 200 points square, so it can be told apart. WeasyPrint
    needs native libraries (pango) that CI installs and a developer's machine may not have. """
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf_file)
    return pdf_file


def _weasyprint_draws():
    """ Whether WeasyPrint can draw a page on this machine at all. """
    try:
        HTML(string='<p>LNL</p>').write_pdf()
    except (OSError, RuntimeError):
        return False
    return True


#: Whether the tests that read what WeasyPrint drew can run here; the rest swap it for ``blank_page``.
WEASYPRINT_DRAWS = _weasyprint_draws()


class CacheResetMixin:
    """ Cached table reads outlive a test's rollback; start each test clean. """

    def setUp(self):
        super().setUp()
        reset_finance_cache()


class FinanceViewTestCase(ViewTestCase):
    """ Base with helpers for granting the module's permissions. """

    def grant(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        # Permission caching is per-instance; drop it so the next check re-reads.
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.client.force_login(self.user)

    def revoke(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.remove(Permission.objects.get(codename=codename))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.client.force_login(self.user)

    def make_txn(self, op='OT-1', amount='-1200.00', org=None, date=None, memo='Test line'):
        """ ``org`` is the Student Organization worktag, which drives the partition. """
        worktags = {'ledger_account': '71100:Supplies', 'spend_category': 'Supplies'}
        if org:
            worktags['student_organization'] = org
        return WorkdayTransaction.objects.create(
            operational_transaction=op,
            accounting_date=date or datetime.date(2025, 9, 15),
            net_amount=Decimal(amount),
            supplier='B&H Photo',
            memo=memo,
            worktags_json=worktags)


TODAY = timezone.localdate()


def days_ago(days):
    return timezone.localdate() - datetime.timedelta(days=days)


def evening(day):
    """ 7pm on ``day``, local time, so it is that day wherever it is read. """
    return timezone.make_aware(datetime.datetime(day.year, day.month, day.day, 19, 0))


def setUpModule():
    """ ``TODAY`` is read once, so it stays today for a run that goes past midnight. Modules using it import this. """
    now, last = timezone.now, timezone.make_aware(datetime.datetime.combine(TODAY, datetime.time.max))
    unittest.enterModuleContext(mock.patch('django.utils.timezone.now', lambda: min(now(), last)))


def show(name, client=None, reviewed_days_ago=3, start=None, **extra):
    """ An event reviewed for billing ``reviewed_days_ago`` days ago, booked by ``client``. """
    event = Event2019Factory.create(event_name=name, reviewed=True, **extra)
    StatusChange.objects.create(event=event, at=evening(days_ago(reviewed_days_ago)), from_state='happened',
                                to_state='reviewed')
    if start is not None:
        event.datetime_start = evening(start)
        event.datetime_end = evening(start) + datetime.timedelta(hours=3)
        event.save()
    if client is not None:
        event.org.add(client)
    return event


def bill(event, amount='100.00', billed_days_ago=10, emailed_days_ago=None, paid_days_ago=None):
    """ A bill for ``event``, emailed and paid that many days ago when given. """
    made = Billing.objects.create(event=event, amount=Decimal(amount), date_billed=days_ago(billed_days_ago),
                                  date_paid=days_ago(paid_days_ago) if paid_days_ago is not None else None)
    if emailed_days_ago is not None:
        BillingEmail.objects.create(billing=made, subject='Bill', message='Bill',
                                    sent_at=evening(days_ago(emailed_days_ago)))
    return made


def multibill(events, org=None, emailed_days_ago=None, paid_days_ago=None, name='Fall films'):
    made = MultiBilling.objects.create(name=name, org=org, amount=Decimal('300.00'), date_billed=days_ago(20),
                                       date_paid=days_ago(paid_days_ago) if paid_days_ago is not None else None)
    made.events.set(events)
    if emailed_days_ago is not None:
        MultiBillingEmail.objects.create(multibilling=made, subject='Bill', message='Bill',
                                         sent_at=evening(days_ago(emailed_days_ago)))
    return made
