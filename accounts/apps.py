"""Accounts app setup: registers people with django-watson, which nothing searches through any more (site search
is ``data/search.py``)."""
from django.apps import AppConfig

try:
    from watson import search
except:
    import watson as search


class AcctConfig(AppConfig):
    name = 'accounts'
    verbose_name = "Account Module"

    def ready(self):
        search.register(self.get_model("User"), UserSearchAdapter, fields=('id', 'email', 'name', 'mdc', 'phone',
                                                                           'group_str', 'owns', 'orgs'))


class UserSearchAdapter(search.SearchAdapter):
    """Titles people by full name in the watson index."""

    def get_title(self, obj):
        return obj.name
