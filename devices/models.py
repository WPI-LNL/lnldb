"""Shared LNL logins (laptops and other devices) and a log of who looked up their passwords."""
from django.conf import settings
from django.db import models


class Laptop(models.Model):
    """A shared LNL login (a laptop or set of devices) whose passwords members can look up"""
    name = models.CharField(max_length=20)
    description = models.TextField(blank=True)
    user_password = models.CharField(max_length=64)
    admin_password = models.CharField(max_length=64)
    retired = models.BooleanField(default=False)

    class Meta:
        permissions = (
            ('view_laptop_history', 'View password retrieval history for a laptop'),
            ('retrieve_user_password', 'Retrieve the user password for a laptop'),
            ('retrieve_admin_password', 'Retrieve the admin password for a laptop'),
        )

    def __str__(self):
        return self.name


class LaptopPasswordRetrieval(models.Model):
    """A log entry each time someone shows a laptop's user or admin password."""
    timestamp = models.DateTimeField(auto_now_add=True)
    laptop = models.ForeignKey(Laptop, on_delete=models.CASCADE, related_name='password_retrievals')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    admin = models.BooleanField()
