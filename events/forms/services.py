"""
The services page: the services an event books, their extras and rentals, and repricing.
"""
import re

from crispy_forms.helper import FormHelper
from django import forms
from django.db.models import Q, prefetch_related_objects
from django.forms import ModelChoiceField

from data.since_opened import SinceOpened, mark
from events.fields import GroupedModelChoiceField
from events.forms.basics import limit_length, services_offered
from events.models import BaseEvent, Category, Extra, ExtraInstance, Rental, Service, ServiceAnswer, ServiceInstance
from helpers.util import curry_class


#: In an empty notes box. The notes are drawn with the "notes" markdown style, where a pasted link can be clicked.
NOTES_PLACEHOLDER = "Anything the crew should know. Paste a link to a plot or rider."


class ServicesForm(SinceOpened, forms.Form):
    """Everything about an event's services on one page (``views/lines.services``), one part per category: every
    category the price list offers something in, and any with something booked. A part has its booked services, each
    with the service itself, anything else the client said and the answers to its questions, in an order that can be
    dragged; a formset that adds services in that category (``new``, prefix ``new_<category>``); and the category's
    extras (those the price list offers, as a number or a tick).

    ``charges`` (``adjust_event_charges``) opens the services, their order and the extras; ``text``
    (``edit_event_text``) opens the notes and answers. Someone with only ``text`` sees the booked services as text.
    An extra belongs to its category, not to any one service.

    Two people have changed the same box when both dragged the services into another order, however few of them each
    moved, and when one removes a service the other changed (``touched``)."""
    KEEP_OTHERS = True

    def __init__(self, *args, event, charges, text, **kwargs):
        super().__init__(*args, **kwargs)
        self.event, self.charges, self.text = event, charges, text
        self.lines = list(event.serviceinstance_set.select_related('service__category').prefetch_related(
            'answers', 'service__prompts'))
        pricelist = event.pricelist
        services = services_offered(event)
        booked_extras = {}
        for booked in event.extrainstance_set.select_related('extra'):
            first = booked_extras.setdefault(booked.extra_id, booked)
            if first is not booked:
                first.quant += booked.quant  # an old event can hold one extra on two rows; the box says what is charged
        self.booked_extras = booked_extras
        offered = (pricelist.extras.all() if pricelist else Extra.objects.all()).filter(disappear=False)
        self.extras = list(Extra.objects.filter(Q(pk__in=offered) | Q(pk__in=booked_extras))
                           .select_related('category').order_by('category__order', 'category__name', 'name'))
        prices = {}
        if pricelist:
            prefetch_related_objects([pricelist], 'extraprice_set')  # each booked extra's price reads it too
            prices = {row.extra_id: row.cost for row in pricelist.extraprice_set.all()}

        lines_in, extras_in = {}, {}
        listed = {service.pk: service for service in services}
        every = sorted({**listed, **{line.service_id: line.service for line in self.lines}}.items())
        for line in self.lines:
            row = self._line(line, services)
            if row['service']:
                # What the field's queryset holds, without asking for it again on each line
                self.fields[row['service']].choices = [
                    (pk, str(service)) for pk, service in every
                    if pk == line.service_id or pk in listed and service.category_id == line.service.category_id]
            lines_in.setdefault(line.service.category_id, []).append(row)
        for extra in self.extras:
            extras_in.setdefault(extra.category_id, []).append(self._extra(extra, prices))
        offered_in = {service.category_id for service in listed.values()}
        self.groups, self.new_services = [], []
        for category in Category.objects.filter(pk__in=offered_in | set(lines_in) | set(extras_in)):
            extras = extras_in.get(category.pk, [])
            group = {'category': category, 'lines': lines_in.get(category.pk, []), 'extras': extras, 'new': None,
                     'booked_extras': sum(1 for extra in extras if extra['booked']),
                     'add_label': 'Add a %s service' % category.name.lower()}
            if charges and category.pk in offered_in:
                made = forms.inlineformset_factory(BaseEvent, ServiceInstance, extra=0, exclude=[])
                made.form = curry_class(NewServiceForm, event=event, category=category)
                group['new'] = made(*args, instance=event, queryset=ServiceInstance.objects.none(),
                                    prefix='new_%d' % category.pk)
                self.new_services.append(group['new'])
            self.groups.append(group)

    def _line(self, line, services):
        """The boxes for one booked service. Its service can only change to another in its category."""
        prefix = 'line_%d_' % line.pk
        row = {'line': line, 'service': None, 'remove': None, 'order': None, 'detail': None, 'answers': []}
        if self.charges:
            self.fields[prefix + 'service'] = ModelChoiceField(
                # By id: OR-ing the price list's services (joined through their prices) would list a service once
                # for every price list it is on, and choosing it would then find more than one
                queryset=Service.objects.filter(Q(pk__in=services.filter(category=line.service.category_id).values('pk'))
                                                | Q(pk=line.service_id)),
                initial=line.service_id, label="Service", widget=forms.Select(attrs={'class': 'form-select'}))
            self.fields[prefix + 'remove'] = forms.BooleanField(
                required=False, label="Remove", widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
            # Rewritten by line_order.js as the services are dragged
            self.fields[prefix + 'order'] = forms.IntegerField(
                required=False, initial=line.order, widget=forms.HiddenInput(attrs={'data-order': ''}),
                validators=ServiceInstance._meta.get_field('order').validators)  # no number the column can't hold
            row.update(service=prefix + 'service', remove=prefix + 'remove', order=prefix + 'order')
        answers = {answer.prompt_id: answer.text for answer in line.answers.all()}
        for prompt in line.service.prompts.all():
            if prompt.active or prompt.pk in answers:
                name = '%sanswer_%d' % (prefix, prompt.pk)
                self.fields[name] = forms.CharField(label=prompt.question, initial=answers.get(prompt.pk, ''),
                                                    required=False, max_length=255, disabled=not self.text)
                row['answers'].append((name, prompt))
        self.fields[prefix + 'detail'] = forms.CharField(
            label="Notes", initial=line.detail, required=False, disabled=not self.text,
            widget=forms.Textarea(attrs={'rows': 2, 'placeholder': NOTES_PLACEHOLDER}))
        if not self.charges:
            limit_length(self.fields[prefix + 'detail'], line.detail)
        row['detail'] = prefix + 'detail'
        if self.is_bound and prefix + ('service' if self.charges else 'detail') not in self.data:
            # Booked since the page was opened: it had no boxes on it, so it goes in as it is
            self.data = self.data.copy()
            self.data.update({name: self.get_initial_for_field(self.fields[name], name)
                              for name in (row['service'], row['order'], row['detail'], *(name for name, _ in row['answers']))
                              if name and name not in self.data})
        return row

    def touched(self, name):
        """The order is one box, and removing a service writes over every box it has."""
        if name.endswith('_order'):
            return any(SinceOpened.touched(self, each) for each in self.fields if each.endswith('_order') and each in self._opened)
        line = re.match(r'line_[0-9]+_', name)
        return super().touched(name) or bool(line and self.data.get(line[0] + 'remove'))

    @property
    def gone(self):
        """What was typed in boxes that are gone: their service was removed since, or swapped for one with other
        questions. Another service chosen on a removed one is an empty text here."""
        boxes = [(re.match(r'line_[0-9]+_(service|detail|answer)', name), name, text) for name, text in self.data.items()]
        return ['' if box[1] == 'service' else text for box, name, text in boxes
                if box and text and name not in self.fields and mark(text) != self._opened.get(name)]

    def _extra(self, extra, prices):
        """The box for one extra: a tick for a yes-or-no extra, else how many. Only for ``charges``."""
        name, booked = 'extra_%d' % extra.pk, self.booked_extras.get(extra.pk)
        price = booked.cost if booked is not None else prices.get(extra.pk, extra.cost)
        if extra.checkbox:
            field = forms.BooleanField(required=False, initial=booked is not None,
                                       widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
        else:
            field = forms.IntegerField(required=False, initial=booked.quant if booked else 0,
                                       validators=ExtraInstance._meta.get_field('quant').validators,
                                       widget=forms.NumberInput(attrs={'class': 'form-control lnl-qty', 'min': 0}))
        field.label, field.disabled = extra.name, not self.charges
        self.fields[name] = field
        return {'name': name, 'extra': extra, 'price': price, 'booked': booked}

    def is_valid(self):
        valid = super().is_valid()
        return all([formset.is_valid() for formset in self.new_services]) and valid

    def put_back(self, sent):
        """The services typed on ``sent`` too, each in its category."""
        added = {group['category']: group['new'] for group in sent.groups if group['new'] is not None}
        for group in self.groups:
            if group['new'] is not None:
                group['new'] = added.get(group['category'], group['new'])
        changed = super().put_back(sent)
        for group in self.groups:  # as this person dragged them, when they did
            group['lines'].sort(key=lambda row: self.initial.get(row['order'], row['line'].order) or 0)
        return changed

    def _typed(self):
        """The order whole, when any of it was changed."""
        typed = super()._typed()
        if any(name.endswith('_order') for name in typed):
            typed.update({name: self.cleaned_data[name] for name in self.fields if name.endswith('_order')})
        return typed

    def saved_as(self, name):
        label, value = super().saved_as(name)
        if name.endswith('_order'):
            return "The order", "changed"
        line = next((line for line in self.lines if name.startswith('line_%d_' % line.pk)), None)
        return "%s: %s" % (line.service, label) if line else label, value

    def _drawn(self, groups):
        def bound(name):
            return name and self[name]
        return [dict(group, lines=[dict(row, service=bound(row['service']), remove=bound(row['remove']),
                                        order=bound(row['order']), detail=self[row['detail']],
                                        answers=[self[name] for name, _ in row['answers']]) for row in group['lines']],
                     extras=[dict(extra, field=self[extra['name']]) for extra in group['extras']])
                for group in groups]

    def parts(self):
        """The categories, ready to draw: their services with their boxes, the box that adds one, and their extras. A
        part's extras start open when one of them has an error; ``errors`` counts its boxes that need fixing, for the
        list of categories beside the page."""
        drawn = self._drawn(self.groups)
        for group in drawn:
            group['extras_open'] = any(extra['field'].errors for extra in group['extras'])
            boxes = [box for row in group['lines'] for box in (row['service'], row['detail'], *row['answers']) if box]
            new = group['new'].forms if group['new'] is not None and group['new'].is_bound else []
            group['errors'] = (sum(1 for box in boxes if box.errors) + (1 if group['extras_open'] else 0)
                               + sum(1 for form in new if form.errors))
        return drawn

    def save(self):
        """Make the changes, and say whether anything changed and which services now have questions to answer: new ones,
        and those changed to another service."""
        changed, to_answer = False, []

        def asks(line):
            if line.service.prompts.filter(active=True).exists():
                to_answer.append(line)

        for line in self.lines:
            if self.charges and self.cleaned_data.get('line_%d_remove' % line.pk):
                line.delete()
                changed = True
                continue
            edited = self._read_line(line)
            if self._change_service(line):
                changed = True
                asks(line)
                continue
            if edited:
                line.save()
            if self._save_answers(line) or edited:
                changed = True
        if self.charges:
            for name in self.changed_data:
                if name.startswith('extra_'):
                    changed = True
                    self._save_extra(int(name[len('extra_'):]), self.cleaned_data[name])
            last = max([line.order for line in self.lines] + [0])
            for formset in self.new_services:
                for line in formset.save(commit=False):
                    last += 1
                    line.event, line.order = self.event, last
                    line.save()
                    changed = True
                    asks(line)
        return changed, to_answer

    def _read_line(self, line):
        """Put a booked service's notes and place on it, not saved yet, and say whether either changed."""
        prefix, edited = 'line_%d_' % line.pk, False
        # A line booked since the page was opened has no boxes on it, which isn't the same as emptied ones
        if self.text and prefix + 'detail' in self.data and prefix + 'detail' in self.changed_data:
            line.detail = self.cleaned_data[prefix + 'detail']
            edited = True
        order = self.cleaned_data.get(prefix + 'order')
        if self.charges and order is not None and order != line.order:
            line.order = order
            edited = True
        return edited

    def _change_service(self, line):
        """Swap a booked service for another in its category, if one was chosen, and save it. The old service's questions
        don't fit the new one, so what was said, as it is on the page now, moves into the notes."""
        new_service = self.cleaned_data.get('line_%d_service' % line.pk)
        if not self.charges or new_service is None or new_service.pk == line.service_id:
            return False
        said, kept = {answer.prompt_id: answer.text for answer in line.answers.all()}, []
        for prompt in line.service.prompts.all():
            name = 'line_%d_answer_%d' % (line.pk, prompt.pk)
            text = self.cleaned_data.get(name) if name in self.data else said.get(prompt.pk)
            if text:
                kept.append('%s %s' % (prompt, text))
        line.detail = '\n\n'.join(part for part in [line.detail, '\n'.join(kept)] if part)
        line.answers.all().delete()
        line.service = new_service
        line.save()
        return True

    def _save_answers(self, line):
        """Save the answers that changed to a booked service's questions, and say whether any did. An emptied one goes."""
        if not self.text:
            return False
        changed = [name for name in self.changed_data
                   if name.startswith('line_%d_answer_' % line.pk) and name in self.data]
        for name in changed:
            prompt_id = int(name.rsplit('_', 1)[1])
            if self.cleaned_data[name]:
                ServiceAnswer.objects.update_or_create(line=line, prompt_id=prompt_id,
                                                       defaults={'text': self.cleaned_data[name]})
            else:
                ServiceAnswer.objects.filter(line=line, prompt_id=prompt_id).delete()
        return bool(changed)

    def _save_extra(self, extra_id, value):
        """Book, change or take away one extra. A new one goes where the page lists it, and one on two lines becomes one."""
        quant = (1 if value else 0) if isinstance(value, bool) else (value or 0)
        booked = self.booked_extras.get(extra_id)
        if not quant:
            self.event.extrainstance_set.filter(extra_id=extra_id).delete()
        elif booked is None:
            listed = [extra.pk for extra in self.extras]
            ExtraInstance.objects.create(event=self.event, extra_id=extra_id, quant=quant,
                                         order=listed.index(extra_id) + 1 if extra_id in listed else 0)
        else:
            booked.quant = quant
            booked.save()
            self.event.extrainstance_set.filter(extra_id=extra_id).exclude(pk=booked.pk).delete()


class RepriceForm(forms.Form):
    """Why an event is being priced again."""
    reason = forms.CharField(max_length=255, help_text="Kept in the event's history.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False


class RentalForm(forms.ModelForm):
    """One sub-rental row: gear LNL hires in for the event."""

    class Meta:
        model = Rental
        fields = ('name', 'cost', 'quantity', 'rental_fee_applied')


class ExtraForm(forms.ModelForm):
    """One extra row in a 2012 event's extras formset. A 2019 event's extras are on its services page."""

    class Meta:
        model = ExtraInstance
        fields = ('extra', 'quant')

    extra = GroupedModelChoiceField(
        queryset=Extra.objects.filter(disappear=False),
        group_by_field="category",
        group_label=lambda group: group.name,
    )


class NewServiceForm(forms.ModelForm):
    """A service added on the services page under its category (``category``): the service, from those the event's price
    list has in that category, and a short note. Its questions come once it is saved."""

    def __init__(self, event, *args, category, **kwargs):
        self.event = event
        super().__init__(*args, **kwargs)
        self.fields['service'].queryset = Service.objects.filter(
            pk__in=services_offered(event).filter(category=category).values('pk'))

    def save(self, commit=True):
        line = super().save(commit=False)
        line.event = self.event
        if commit:
            line.save()
        return line

    class Meta:
        model = ServiceInstance
        fields = ('service', 'detail')
        widgets = {'detail': forms.Textarea(attrs={'rows': 2, 'class': 'form-control', 'placeholder': NOTES_PLACEHOLDER})}

    service = ModelChoiceField(queryset=Service.objects.none(), empty_label="Choose a service",
                               widget=forms.Select(attrs={'class': 'form-select'}))
