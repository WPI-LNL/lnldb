"""The data app: what the whole site shares (navigation, search, Home's quick links and sections, template tags)."""
from django.apps import AppConfig


class DataConfig(AppConfig):
    name = 'data'

    def ready(self):
        # Use the browser's own date and time pickers in every form (helpers/widgets.py).
        from helpers.widgets import use_native_date_widgets
        use_native_date_widgets()
