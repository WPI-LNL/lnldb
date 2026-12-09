from django.apps import AppConfig


class DataConfig(AppConfig):
    name = 'data'

    def ready(self):
        from helpers.widgets import use_native_date_widgets
        use_native_date_widgets()
