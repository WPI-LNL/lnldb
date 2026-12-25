"""The data app: what the whole site shares (navigation, search, Home's quick links and sections, template tags)."""
from django.apps import AppConfig
from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def private_files_are_private(app_configs, **kwargs):
    """Warn when private uploads sit in the folder the web server hands out (``data/storage.py``)."""
    if not getattr(settings, 'MEDIA_ROOT', ''):
        return []  # on S3
    from data.storage import inside_public
    if inside_public(settings.PRIVATE_MEDIA_ROOT or settings.MEDIA_ROOT):
        return [Warning('Private uploads are kept in the public media folder.',
                        hint='Set PRIVATE_MEDIA_ROOT; see "Private files" in docs/develop/deploy.rst.',
                        id='data.W001')]
    return []


class DataConfig(AppConfig):
    name = 'data'

    def ready(self):
        # Use the browser's own date and time pickers in every form (helpers/widgets.py).
        from helpers.widgets import use_native_date_widgets
        use_native_date_widgets()
        # A name picker reads only ids from what was sent (helpers/widgets.py).
        from helpers.widgets import pickers_take_only_row_ids
        pickers_take_only_row_ids()
        # Search forgets the rows it keeps when a searched record changes (data/search.py).
        from data.search import listen
        listen()
