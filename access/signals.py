"""Reminds someone made crew chief of a coming event to ask for a temp ID, if they need one (``reminders.remind``)."""
from django.db.models.signals import post_save
from django.dispatch import receiver

from events.models import Position


@receiver(post_save, sender=Position)
def remind_new_chief(sender, instance, raw=False, **kwargs):
    """Once per person and event, as the crew notice is (``events.signals.remember_who_had_it`` decides it is new)."""
    from .reminders import remind
    event = instance.event
    if raw or instance.tier != Position.CHIEF or event is None or event.is_test \
            or not getattr(instance, '_new_person', False):
        return
    remind(instance)
