"""The words of the letters officers edit on the site, and old meeting notice email records."""
import reversion
from django.conf import settings
from django.db import models


class MeetingNoticeMail(models.Model):
    """An old meeting notice record. Notices are ``meetings.MeetingAnnounce`` now; nothing writes this."""
    ts = models.DateTimeField(auto_now_add=True)

    place = models.CharField(max_length=32, default="AK219")
    time = models.TimeField(default="17:00")
    date = models.DateField()

    note = models.TextField()

    start_param = models.DateField()
    end_param = models.DateField()

    sent = models.BooleanField(default=False)


@reversion.register()
class Letter(models.Model):
    """The words of one letter officers edit on the site: its subject and body, with placeholders. The body is
    Markdown, or plain text for a bill's draft, and the subject is empty for a part of an email whose subject is written
    in code. Which letters there are, their placeholders and who may edit each are in ``emails/letters.py``. Every save
    through the editor is kept by django-reversion, so an older wording can be put back."""
    key = models.CharField(max_length=32, unique=True, editable=False)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   editable=False, related_name='+')
    changed = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.key
