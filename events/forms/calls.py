"""
Calls for crew chief interest, their cards, questions and answers, and the GBM slide decks.
"""
from crispy_forms.helper import FormHelper
from django import forms
from django.db import transaction
from django.db.models import Q
from easymde.widgets import EasyMDEEditor

from data.forms import LinesInlineFormSet
from data.images import a_picture_we_keep
from data.since_opened import LineSinceOpened
from events import calls
from events.models import CallChoice, CallOption, CallQuestion, Category, Service, CrewCall, DeckSlide, SlideDeck


class CrewCallForm(LineSinceOpened, forms.ModelForm):
    """A call for crew chief interest: its title, introduction and closing time."""
    closes = forms.SplitDateTimeField(required=False, label="Closes",
                                      help_text="Answers stop at this time. Leave it empty to close it by hand.")

    class Meta:
        model = CrewCall
        fields = ('title', 'intro', 'closes')
        widgets = {'intro': EasyMDEEditor()}
        help_texts = {'intro': "Shown above the events, for members. Markdown. A picture from another site doesn't show."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False


class CallOptionForm(LineSinceOpened, forms.ModelForm):
    """An event's or group's card in a call: where it comes, the services it shows, and the picture of its event or
    group (``item``), which its GBM slide shows too. Only services its events book are offered."""
    picture = forms.ImageField(required=False, help_text="The event's picture, or the group's. Its GBM slide shows it "
                                                         "too.")

    class Meta:
        model = CallOption
        fields = ('order', 'services')
        widgets = {'services': forms.CheckboxSelectMultiple}

    def __init__(self, *args, events=(), item=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.item = item
        if hasattr(item, 'picture'):
            self.initial['picture'] = item.picture
        else:
            del self.fields['picture']  # a 2012 event has none
        self.fields['services'].queryset = Service.objects.filter(
            Q(serviceinstance__event__in=[event.pk for event in events]) | Q(pk__in=self.instance.services.all())
        ).distinct().order_by('category__order', 'longname')
        self.fields['services'].help_text = "The services the card shows: all of them, or the core ones when the list " \
                                            "is long."
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False

    def clean_picture(self):
        picture = self.cleaned_data['picture']
        if picture and 'picture' in self.changed_data:
            self.item.picture = picture
            a_picture_we_keep(self.item.picture)
        return picture

    def save(self, commit=True):
        option = super().save(commit)
        if 'picture' in self.changed_data:
            self.item.picture = self.cleaned_data['picture'] or ''  # False when Clear is ticked
            self.item.save(update_fields=['picture'])
        return option


class CallChoiceForm(LineSinceOpened, forms.ModelForm):
    """One thing members tick on a card: a department, with a role when it is split, and its pitch."""

    class Meta:
        model = CallChoice
        fields = ('department', 'role', 'pitch')
        widgets = {'pitch': forms.Textarea(attrs={'rows': 2})}


class CallQuestionForm(LineSinceOpened, forms.ModelForm):
    """A question in a call, or on one card. Tick boxes need their list."""

    class Meta:
        model = CallQuestion
        fields = ('text', 'kind', 'choices', 'required')
        # A question is often a sentence or two, which one line of a table's column would cut off
        widgets = {'text': forms.Textarea(attrs={'rows': 2}), 'choices': forms.Textarea(attrs={'rows': 2})}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('kind') == CallQuestion.TICKS and not (cleaned.get('choices') or '').strip():
            self.add_error('choices', "List what can be ticked, one per line.")
        return cleaned


CallChoiceFormSet = forms.inlineformset_factory(CallOption, CallChoice, form=CallChoiceForm,
                                               formset=LinesInlineFormSet, extra=0)


OptionQuestionFormSet = forms.inlineformset_factory(CallOption, CallQuestion, form=CallQuestionForm, fk_name='option',
                                                   formset=LinesInlineFormSet, extra=0)


CallQuestionFormSet = forms.inlineformset_factory(CrewCall, CallQuestion, form=CallQuestionForm, fk_name='call',
                                                 formset=LinesInlineFormSet, extra=0)


def _question_field(question, required):
    """The box for one call question, by its kind."""
    if question.kind in (CallQuestion.TICKS, CallQuestion.DEPARTMENTS):
        return forms.MultipleChoiceField(label=question.text, required=required, widget=forms.CheckboxSelectMultiple,
                                         choices=[(choice, choice) for choice in question.choice_list])
    widget = forms.Textarea(attrs={'rows': 3}) if question.kind == CallQuestion.LONG else forms.TextInput
    return forms.CharField(label=question.text, required=required, widget=widget,
                           max_length=None if question.kind == CallQuestion.LONG else 255)


class CallAnswerForm(forms.Form):
    """A member's answer to a call: the call's questions, then for each card what they would chief and its own
    questions. ``options`` are the cards they see (``calls.shown``). A card's required questions are required only of someone who ticks something on it."""

    def __init__(self, *args, call, options, answer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.call, self.options, self.answer = call, options, answer
        replies = {reply.question_id: reply.text for reply in answer.replies.all()} if answer else {}
        picked = {each.option_id: each for each in answer.options.prefetch_related('choices')} if answer else {}

        def add(question, required):
            name = 'q%d' % question.pk
            self.fields[name] = _question_field(question, required)
            text = replies.get(question.pk, '')
            self.initial[name] = text.splitlines() if isinstance(self.fields[name], forms.MultipleChoiceField) else text

        for question in call.questions.all():
            add(question, question.required)
        for option in options:
            mine = picked.get(option.pk)
            self.fields['o%d' % option.pk] = forms.MultipleChoiceField(
                label="Crew chief for", required=False, widget=forms.CheckboxSelectMultiple,
                choices=[(choice.pk, str(choice)) for choice in calls.choices_of(option)],
                disabled=calls.is_off(option))  # a called-off card says Canceled, and takes no new ticks
            self.initial['o%d' % option.pk] = [choice.pk for choice in mine.choices.all()] if mine else []
            for question in option.questions.all():
                add(question, False)

    def ticks_of(self, option, choices):
        """Each tick box of a card beside the choice it is (the card's ``choices``, in the same order), for drawing
        the box by its pitch and services."""
        return list(zip(self['o%d' % option.pk].subwidgets, choices))

    def fields_of(self, option):
        """The bound boxes of one card's questions."""
        return [self['q%d' % question.pk] for question in option.questions.all()]

    def typed(self):
        """What was sent, in words, as (card or None for the call's own, [(question, answer)]), for an answer that came too
        late to keep."""
        def said(name):
            value, field = self[name].value(), self.fields[name]
            if isinstance(field, forms.MultipleChoiceField):
                labels = {str(key): label for key, label in field.choices}
                value = ', '.join(labels[each] for each in value or [] if each in labels)
            return field.label, (value or '').strip()
        found = [(None, [said('q%d' % question.pk) for question in self.call.questions.all()])]
        found += [(option, [said('o%d' % option.pk)] + [said('q%d' % question.pk) for question in option.questions.all()])
                  for option in self.options]
        found = [(card, [(label, text) for label, text in lines if text]) for card, lines in found]
        return [(card, lines) for card, lines in found if lines]

    def about_you(self):
        return [self['q%d' % question.pk] for question in self.call.questions.all()]

    def clean(self):
        cleaned = super().clean()
        for option in self.options:
            if cleaned.get('o%d' % option.pk):
                for question in option.questions.all():
                    if question.required and not cleaned.get('q%d' % question.pk):
                        self.add_error('q%d' % question.pk, "Answer this for %s, or untick it." % option)
        return cleaned

    def save(self, person):
        """Keep the answer: one per person and call, with a reply to every question and what they ticked on each card.
        A card with nothing ticked has none. A tick on something the card doesn't offer now (``calls.shown``) stays."""
        from events.models import CallAnswer, CallReply, OptionAnswer
        with transaction.atomic():
            answer, _ = CallAnswer.objects.get_or_create(call=self.call, person=person)
            answer.save()  # it was changed now
            questions = list(self.call.questions.all()) + [
                question for option in self.options for question in option.questions.all()]
            said = {reply.question_id: reply.text for reply in answer.replies.all()}
            for question in questions:
                value = self.cleaned_data.get('q%d' % question.pk) or ''
                text = '\n'.join(value) if isinstance(value, list) else value
                if said.get(question.pk) != text:
                    CallReply.objects.update_or_create(answer=answer, question=question, defaults={'text': text})
            for option in self.options:
                offered = [choice.pk for choice in calls.choices_of(option)]
                kept = option.choices.filter(answers__answer=answer).exclude(pk__in=offered)
                ticked = {*self.cleaned_data.get('o%d' % option.pk, []), *kept.values_list('pk', flat=True)}
                if not ticked:
                    OptionAnswer.objects.filter(answer=answer, option=option).delete()
                    continue
                mine, _ = OptionAnswer.objects.get_or_create(answer=answer, option=option)
                mine.choices.set(option.choices.filter(pk__in=ticked))
        return answer


class SlideDeckForm(LineSinceOpened, forms.ModelForm):
    """A GBM slide deck's title."""

    class Meta:
        model = SlideDeck
        fields = ('title',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False


class DeckSlideForm(LineSinceOpened, forms.ModelForm):
    """One slide of a deck: the VP's line, listing its parts, and the overrides, each replacing what the event says
    until cleared. ``departments`` are those the slide can show (``decks.departments_of``), each with a box for its
    chief line written by hand. ``parts`` says whether there is anything to list."""

    class Meta:
        model = DeckSlide
        fields = ('line', 'list_parts', 'title', 'when', 'where', 'picture', 'hide_picture', 'hide_pitches',
                  'hide_services', 'hidden_departments')
        labels = {'title': "Name", 'when': "When", 'where': "Where and for whom", 'picture': "Its own picture",
                  'hidden_departments': "Leave off"}
        widgets = {'hidden_departments': forms.CheckboxSelectMultiple}

    def __init__(self, *args, departments=(), parts=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.departments = list(departments)
        if not parts:
            del self.fields['list_parts']
        self.fields['hidden_departments'].queryset = Category.objects.filter(
            pk__in=[department.pk for department in self.departments])
        self.fields['hidden_departments'].help_text = "Departments left off the slide."
        written = self.instance.chief_lines or {}
        for department in self.departments:
            name = 'chief_%d' % department.pk
            self.fields[name] = forms.CharField(
                label="%s chief" % department, required=False, max_length=80, initial=written.get(str(department.pk)),
                help_text="Instead of the chiefs the crew list gives, such as Sam and Alex.")
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False

    def chief_fields(self):
        return [self['chief_%d' % department.pk] for department in self.departments]

    def save(self, commit=True):
        self.instance.chief_lines = {str(department.pk): self.cleaned_data['chief_%d' % department.pk].strip()
                                     for department in self.departments
                                     if self.cleaned_data.get('chief_%d' % department.pk, '').strip()}
        return super().save(commit)
