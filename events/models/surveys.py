"""
The client's survey after an event: the questions, the answers, and the old fixed survey.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from events.models.event import BaseEvent, EventGroup


AGREEMENT_CHOICES = (
    (-1, 'Not applicable'),
    (0, 'Strongly disagree'),
    (1, 'Disagree'),
    (2, 'Neither agree nor disagree'),
    (3, 'Agree'),
    (4, 'Strongly agree'),
)


EXCELLENCE_CHOICES = (
    (-1, 'Not applicable'),
    (0, 'Poor'),
    (1, 'Fair'),
    (2, 'Good'),
    (3, 'Very good'),
    (4, 'Excellent'),
)


class SurveyQuestion(models.Model):
    """One question on the post-event survey (``events/surveys.py``), edited in the admin.

    Once someone has answered a question its wording is fixed, so old answers keep meaning what they did: untick it and
    add a new one instead."""
    class Type(models.TextChoices):
        RATING = 'rating', 'Rating, Poor to Excellent'
        AGREEMENT = 'agreement', 'Agreement, Strongly disagree to Strongly agree'
        CHOICE = 'choice', 'Pick one from a list'
        TEXT = 'text', 'Written answer'

    class Area(models.TextChoices):
        VP = 'vp', 'VP'
        CREW = 'crew', 'Crew'
        PRICELIST = 'pricelist', 'Price list'
        OVERALL = 'overall', 'LNL'

    text = models.CharField(max_length=255)
    short_label = models.CharField(max_length=40, help_text="What the dashboard's charts call it.")
    type = models.CharField(max_length=10, choices=Type.choices)
    choices = models.TextField(blank=True, help_text="For a list to pick from: one choice on each line.")
    area = models.CharField(max_length=10, choices=Area.choices, blank=True,
                            help_text="Which of the dashboard's scores a rating counts towards.")
    category = models.ForeignKey('Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                 help_text="Only asked when the event has this kind of service.")
    skip_if_free = models.BooleanField(default=False, help_text="Not asked when the client pays nothing.")
    active = models.BooleanField(default=True, help_text="Asked from now on. Untick to retire a question.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")
    old_field = models.CharField(max_length=40, blank=True, editable=False,
                                 help_text="The PostEventSurvey column with the earlier answers to this question.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.text

    @property
    def is_rating(self):
        return self.type in (self.Type.RATING, self.Type.AGREEMENT)

    @property
    def options(self):
        """The answers offered, as a form field wants them."""
        if self.type == self.Type.RATING:
            return EXCELLENCE_CHOICES
        if self.type == self.Type.AGREEMENT:
            return AGREEMENT_CHOICES
        return [(line.strip(), line.strip()) for line in self.choices.splitlines() if line.strip()]

    def clean(self):
        if self.type == self.Type.CHOICE and len(self.options) < 2:
            raise ValidationError({'choices': "List at least two choices, one on each line."})
        if self.area and not self.is_rating:
            raise ValidationError({'area': "Only a rating can count towards a score."})


class SurveyResponse(models.Model):
    """One person's answers about one event, or with ``group`` about all of a group's events: those are kept on the
    group's last event, so whatever counts answers by event counts the group once."""
    event = models.ForeignKey(BaseEvent, on_delete=models.PROTECT, related_name='survey_responses')
    group = models.ForeignKey(EventGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='survey_responses',
                              help_text="Answered for the whole group, on its one survey.")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='survey_responses')
    submitted_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['event', 'person']
        constraints = [models.UniqueConstraint(fields=['event', 'person'], name='one_survey_per_person_and_event')]

    def __str__(self):
        return '%s by %s' % (self.event, self.person)


class SurveyAnswer(models.Model):
    """One answer. A rating is in ``score``, where -1 is "Not applicable"; anything else is in ``text``."""
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(SurveyQuestion, on_delete=models.PROTECT, related_name='answers')
    score = models.SmallIntegerField(null=True, blank=True)
    text = models.TextField(blank=True)

    class Meta:
        ordering = ['question__order', 'pk']

    def __str__(self):
        return '%s: %s' % (self.question, self.text if self.score is None else self.score)


class PostEventSurvey(models.Model):
    """Answers to the post-event survey from before its questions were rows. Only read now, by ``events/surveys.py``; new
    answers are ``SurveyResponse`` and ``SurveyAnswer``."""
    event = models.ForeignKey(BaseEvent, on_delete=models.PROTECT, related_name="surveys")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='surveys')

    # Rating questions (Poor to Excellent).
    services_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES,
        verbose_name='Please rate the overall quality of the services Lens and Lights provided.'
    )
    lighting_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How satisfied were you with the lighting?'
    )
    sound_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How satisfied were you with the sound system?'
    )
    work_order_method = models.IntegerField(choices=(
        (None, 'Please select...'),
        (1, 'Via the website at lnl.wpi.edu/workorder'),
        (2, 'Emailed lnl@wpi.edu'),
        (3, 'Emailed an LNL representative directly'),
        (4, 'By phone'),
        (5, 'In person'),
        (0, 'Other'),
        (-1, 'I don\'t know')
    ), verbose_name='How did you submit the workorder?')
    work_order_experience = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How would you rate your overall experience using the workorder tool?',
        null=True, blank=True, default=-1
    )
    work_order_ease = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How would you rate the workorder tool\'s clarity and ease of use?',
        null=True, blank=True, default=-1
    )
    work_order_comments = models.TextField(
        blank=True,
        verbose_name="Please provide any additional comments you may have regarding your experience with the workorder "
                     "tool. Is there anything you would like to see us improve?"
    )

    # Agreement questions (Strongly disagree to Strongly agree).
    communication_responsiveness = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='Lens and Lights was responsive to my communications.'
    )
    pricelist_ux = models.IntegerField(
        choices=AGREEMENT_CHOICES,
        verbose_name='It was easy to determine which services to request and I had no problem finding what I needed.'
    )
    setup_on_time = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='My event was set up and the crew was ready on time.'
    )
    crew_respectfulness = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='When interacting with the crew, they were helpful and respectful.'
    )
    price_appropriate = models.IntegerField(
        choices=AGREEMENT_CHOICES,
        verbose_name='The price quoted for the event matched my expectations and was appropriate for the services provided.'
    )
    customer_would_return = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='I would use Lens and Lights in the future.'
    )

    comments = models.TextField(blank=True, verbose_name='Please use this area to provide any additional feedback you '
                                                         'may have about your event.')

    def __str__(self):
        return 'Post-event survey for {} by {}'.format(self.event, self.person)

    class Meta:
        verbose_name = 'old survey response'
        permissions = (
            ("view_posteventsurveyresults", "View post-event survey results"),
        )
        ordering = ['event', 'person']
