"""The guard on forms two people have open (``data/since_opened.py``). ``events/tests/test_stale_pages.py`` tests it on
the site's own pages."""
from decimal import Decimal
from types import SimpleNamespace

from django import forms
from django.http import QueryDict
from django.test import SimpleTestCase
from django.utils.http import urlencode

from data.since_opened import SinceOpened


class CostForm(SinceOpened, forms.Form):
    KEEP_OTHERS = True
    cost = forms.DecimalField()


class MarkTests(SimpleTestCase):
    def test_an_amount_typed_another_way_is_not_a_change(self):
        opened = CostForm(initial={'cost': Decimal('10.00')}).opened_with
        for typed, kept in (('10', '12.50'), ('10.0', '12.50'), ('11', None)):
            with self.subTest(typed=typed):
                sent = QueryDict(urlencode({'cost': typed, 'opened': opened}))
                form = CostForm(sent, initial={'cost': Decimal('12.50')}).sent_by(SimpleNamespace(session={}))
                self.assertTrue(form.is_valid())
                self.assertEqual(form.held_back(), kept is None)
                self.assertEqual(form.cleaned_data['cost'], Decimal(kept or typed))
