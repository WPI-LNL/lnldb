"""Seed the post-event survey's questions: the ones it has asked so far, with three reworded.

Old answers stay where they are (``PostEventSurvey``). Each question names the column its earlier answers are in, so the
dashboard counts both. The questions about the old workorder tool are kept for their answers and no longer asked. The one
about the price no longer goes to a client who pays nothing, and lighting and sound are only asked about when booked.
"""
from django.db import migrations

QUESTIONS = [
    # old column, type, area, what the charts call it, text, extra
    ('services_quality', 'rating', 'overall', 'Services quality',
     'How would you rate what Lens and Lights did for your event overall?', {}),
    ('lighting_quality', 'rating', 'crew', 'Lighting quality', 'How satisfied were you with the lighting?',
     {'category': 'Lighting'}),
    ('sound_quality', 'rating', 'crew', 'Sound quality', 'How satisfied were you with the sound?',
     {'category': 'Sound'}),
    ('communication_responsiveness', 'agreement', 'vp', 'Communication responsiveness',
     'Lens and Lights was responsive to my communications.', {}),
    ('pricelist_ux', 'agreement', 'pricelist', 'Choosing services',
     'It was easy to work out which services to ask for.', {}),
    ('setup_on_time', 'agreement', 'crew', 'Setup on time',
     'My event was set up and the crew was ready on time.', {}),
    ('crew_respectfulness', 'agreement', 'crew', 'Crew was helpful',
     'When interacting with the crew, they were helpful and respectful.', {}),
    ('price_appropriate', 'agreement', 'pricelist', 'Price appropriate',
     'The price matched what I was quoted and was fair for what was provided.', {'skip_if_free': True}),
    ('customer_would_return', 'agreement', 'overall', 'Client would return',
     'I would use Lens and Lights in the future.', {}),
    ('comments', 'text', '', 'Comments', 'Is there anything else you would like us to know, good or bad?', {}),
    ('work_order_method', 'choice', '', 'How it was requested', 'How did you submit the workorder?',
     {'active': False, 'choices': 'Via the website at lnl.wpi.edu/workorder\nEmailed lnl@wpi.edu\n'
                                  'Emailed an LNL representative directly\nBy phone\nIn person\nOther'}),
    ('work_order_experience', 'rating', '', 'Workorder tool',
     'How would you rate your overall experience using the workorder tool?', {'active': False}),
    ('work_order_ease', 'rating', '', 'Workorder ease',
     "How would you rate the workorder tool's clarity and ease of use?", {'active': False}),
    ('work_order_comments', 'text', '', 'Workorder comments', 'Is there anything about the workorder tool you would '
     'like to see us improve?', {'active': False}),
]


def seed(apps, schema_editor):
    SurveyQuestion = apps.get_model('events', 'SurveyQuestion')
    Category = apps.get_model('events', 'Category')
    for index, (column, kind, area, label, text, extra) in enumerate(QUESTIONS, 1):
        extra = dict(extra)
        if 'category' in extra:
            # On a new database the categories come later, from a fixture; the question is then asked of everyone.
            extra['category'] = Category.objects.filter(name=extra['category']).first()
        SurveyQuestion.objects.get_or_create(old_field=column, defaults=dict(
            extra, type=kind, area=area, short_label=label, text=text, order=index * 10))


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0031_survey_questions'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
