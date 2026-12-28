"""Stops a save from undoing what someone else saved while the page was open.

A form takes it up in three places:

- The form: ``class MinutesForm(SinceOpened, forms.ModelForm)``, before Django's class. ``KEEP_OTHERS = True`` holds a
  save back only when two people changed the same box, and quietly keeps the other person's in the rest. Without it, any
  change to a box this save would write over holds it back, which suits a page that approves what is on it.
- The template: ``{% include 'partials/_since_opened.html' %}`` inside the form, which takes ``form`` and
  ``changed_since``. A crispy layout names the hidden box itself (``events.forms.EventReviewForm``).
- The view::

      form = MinutesForm(request.POST, instance=meeting).sent_by(request)
      if form.is_valid() and form.held_back():
          sent, form = form, MinutesForm(instance=Meeting.objects.get(pk=meeting.pk))  # read again, as it is saved
          changed_since = form.put_back(sent)  # draw the page with it, status 409, and save nothing
      elif form.is_valid():
          form.save()

A table of lines, or a page of several forms, uses ``LineSinceOpened`` instead, which needs nothing in the view.

``events.views.reports`` and ``events.views.mkedrm`` are examples."""
import datetime
import hashlib
import json
from decimal import Decimal

from ajax_select import registry
from django import forms
from django.core.exceptions import ValidationError
from django.core.files import File
from django.db.models import Model
from django.utils.crypto import get_random_string
from django.utils.functional import cached_property

from data.templatetags.lnldb_tags import when


def mark(value):
    """A short mark of what a box holds, the same whether it was read from the database or sent back by the browser."""
    if isinstance(value, datetime.datetime):
        value = value.astimezone(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M')
    elif isinstance(value, Decimal):
        value = format(value.normalize(), 'f')  # 10 and 10.00 are one amount
    elif isinstance(value, Model):
        value = value.pk
    elif isinstance(value, File):
        value = value.name  # reading through one would open it, and it may be gone
    elif value is not None and not isinstance(value, str) and hasattr(value, '__iter__'):
        value = sorted(str(getattr(each, 'pk', each)) for each in value)
    text = '' if value is None else str(value).replace('\r\n', '\n').strip()
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class SinceOpened:
    """The form's half (the module says how to use it).

    The page carries ``opened_with``, a mark of what each box held. When a save would write over something that changed
    since (``held_back``), the view makes the form again from what is saved now, puts back what this person typed
    (``put_back``) and saves nothing. That page carries new marks, so pressing Save again goes through. A page that sent
    no marks saves as if it was just opened."""

    #: Whether a box this person didn't touch quietly keeps what someone else saved in it.
    KEEP_OTHERS = False

    _session = None

    def sent_by(self, request):
        """Say whose browser sent the form, before it is checked. Returns the form."""
        self._session = request.session
        return self

    @property
    def _saved_here(self):
        """The marks of what this same page saved itself, for someone who goes Back to it to mend a word."""
        last, mine = (self._session or {}).get('saved_from', (None, {}))
        return mine if last == self._opened.get('page') else {}

    def full_clean(self):
        if self.is_bound and self.KEEP_OTHERS and self._opened:
            self._keep_others()
        super().full_clean()

    def _keep_others(self):
        """Put what is saved now in each box that changed since and wasn't touched here, or that wasn't on the page."""
        changed = {name: now for name, now in self._marks.items()
                   if now != self._opened.get(name) and now != self._saved_here.get(name)}
        kept = [name for name in changed if name not in self._opened or not self.touched(name)]
        if not kept:
            return
        self.data = self.data.copy()
        for name in kept:
            self._opened[name] = changed[name]
            self._fill(name)
        self.opened_with = json.dumps(self._opened)  # sent back with something to fix, the page holds these now

    def touched(self, name):
        """Whether this person changed a box, going by what the page held."""
        value, before = self[name].data, self._opened.get(name)
        if mark(value) == before:
            return False
        try:
            return mark(self.fields[name].clean(value)) != before
        except ValidationError:
            return True

    def _fill(self, name):
        """Send a box as the browser would with what is saved in it."""
        field, key = self.fields[name], self.add_prefix(name)
        value = self.get_initial_for_field(field, name)
        if isinstance(field.widget, forms.MultiWidget):
            parts = [(key + suffix, widget.format_value(part)) for suffix, widget, part in zip(
                field.widget.widgets_names, field.widget.widgets, field.widget.decompress(value))]
        else:
            if isinstance(value, (list, tuple)) or hasattr(value, 'values_list'):
                value = [getattr(each, 'pk', each) for each in value]
                if hasattr(field, 'channel'):  # a people or client picker sends |1|2|
                    value = '|%s|' % '|'.join(map(str, value)) if value else ''
            elif isinstance(value, Model):
                value = value.pk
            parts = [(key, value)]
        for each, held in parts:
            if held is None or held is False:
                self.data.pop(each, None)
            else:
                self.data.setlist(each, held if isinstance(held, list) else [held])

    @property
    def _marks(self):
        return {name: mark(self.get_initial_for_field(field, name)) for name, field in self.fields.items()
                if not field.disabled}

    @cached_property
    def opened_with(self):
        """What the page's hidden box holds. A page sent back with something to fix still says what it was opened with."""
        return self.data.get('opened', '') if self.is_bound else json.dumps({**self._marks, 'page': get_random_string(8)})

    @cached_property
    def _opened(self):
        try:
            opened = json.loads(self.opened_with or '{}')
        except (ValueError, RecursionError):
            return {}
        return opened if isinstance(opened, dict) else {}

    def held_back(self):
        """Whether a valid form has to wait, because it would write over boxes that changed since the page was opened
        (``overtaken``). What the same page saved itself doesn't count. ``sent_by`` comes first."""
        opened, page, mine = self._opened, self._opened.get('page'), self._saved_here
        sent = {name: mark(self.cleaned_data.get(name)) for name in self.changed_data}
        self.overtaken = [name for name, now in self._marks.items()
                          if sent.get(name, now) != now != opened.get(name, now) and mine.get(name) != now]
        if page and not self.overtaken:
            self._session['saved_from'] = [page, {**mine, **sent}]
        return bool(self.overtaken)

    def _typed(self):
        """What this person changed on the page, by box, as an unsent form takes it. For a form that is valid."""
        typed = {name: self.cleaned_data.get(name) for name in self.changed_data}
        return {name: value.pk if isinstance(value, Model) else value for name, value in typed.items()
                if mark(value) != self._opened.get(name)}

    def put_back(self, sent):
        """On a form just made from what is saved now: put back what was typed on ``sent``, and say what had changed, as
        ``(box, what it holds now, whether theirs is in the box instead)``."""
        may = json.loads(self.opened_with)  # the marks of what is saved, before the boxes take what was typed
        typed = {name: value for name, value in sent._typed().items() if name in may}
        changed = {self.saved_as(name): name in typed for name in sent.overtaken if name in may}
        self.initial.update(typed)
        return [(*saved, theirs) for saved, theirs in changed.items()]

    def saved_as(self, name):
        """A box's label and what it holds, in words."""
        field, value = self.fields[name], self.get_initial_for_field(self.fields[name], name)
        if hasattr(field, 'channel') or isinstance(field, forms.ModelChoiceField):
            keys = [getattr(each, 'pk', each) for each in (value if isinstance(value, (list, tuple)) else [value]) if each]
            found = registry.get(field.channel).get_objects(keys) if hasattr(field, 'channel') \
                else field.queryset.filter(pk__in=keys)
            value = ', '.join(str(each) for each in found)
        elif isinstance(field, forms.ChoiceField):
            value = dict(field.choices).get(value, value)
        elif isinstance(field, forms.BooleanField):
            value = "ticked" if value else "not ticked"
        return str(self[name].label), when(value)


class LineSinceOpened(SinceOpened):
    """``SinceOpened`` for a page of several forms, such as a table of lines: each carries its own marks, and one that
    would write over what someone else saved in the same box says so at the box. Saving again keeps this person's. The
    template gives each saved one a hidden box named ``<prefix>-opened`` (``opened`` without a prefix) holding
    ``opened_with``, as ``partials/_formset_row.html`` does."""
    KEEP_OTHERS = True

    @property
    def _marks(self):
        # Not an upload: an empty box keeps the file there is, and a page sent back can't hold the one that was chosen
        return {name: now for name, now in super()._marks.items() if not isinstance(self.fields[name], forms.FileField)}

    @cached_property
    def opened_with(self):
        return self.data.get(self.add_prefix('opened'), '') if self.is_bound else json.dumps(self._marks)

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and self._opened and self.held_back():
            for name in self.overtaken:
                self.add_error(name, "Changed while you had the page open. It is now: %s. Save again to keep yours."
                               % (self.saved_as(name)[1] or "empty"))
                self._opened[name] = self._marks[name]
            self.opened_with = json.dumps(self._opened)
        return cleaned
