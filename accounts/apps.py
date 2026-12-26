"""Accounts app setup."""
from django.apps import AppConfig


class AcctConfig(AppConfig):
    name = 'accounts'
    verbose_name = "Accounts"

    def ready(self):
        from django.contrib.auth.models import Group
        from django.db.models.signals import post_delete, post_save

        from helpers.challenges import forget_roles

        from . import acting  # noqa: F401  (logs acting as someone)
        from .models import GroupRole

        post_save.connect(GroupRole.take_up, sender=Group)
        for model in (Group, GroupRole):
            post_save.connect(forget_roles, sender=model)
            post_delete.connect(forget_roles, sender=model)
