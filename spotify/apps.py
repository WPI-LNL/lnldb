"""Spotify app setup (the feature was removed)."""
from django.apps import AppConfig


class SpotifyConfig(AppConfig):
    """Kept only so production can apply the migration that drops Spotify's tables."""

    name = 'spotify'
