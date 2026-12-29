"""devdata's trainings (``data/devdata.py``): two past sessions of the reference training types, with trainees."""
from datetime import timedelta

from members.models import Trainee, Training, TrainingType


def make(made):
    officer = made.people['officer']
    for name, days, trainees in (('Lift Training', -40, ('active', 'projectionist')),
                                 ('Power Training', -10, ('active', 'associate'))):
        kind = TrainingType.objects.filter(name=name).first()
        if kind is None or Training.objects.filter(training_type=kind, trainer=officer).exists():
            continue
        training = Training.objects.create(training_type=kind, date=made.today + timedelta(days=days), trainer=officer,
                                           recorded_by=officer, expiration_date=made.today + timedelta(days=days + 730))
        for key in trainees:
            Trainee.objects.create(training=training, person=made.people[key],
                                   expiration_date=training.expiration_date)
