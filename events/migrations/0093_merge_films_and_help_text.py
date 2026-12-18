"""Joins the two 0091s: the films rename (0091 and 0092, claudes-plan) and the plainer help texts (docs-cleanup). Changes
nothing."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0091_help_text_wording'),
        ('events', '0092_movie_kind_is_film_rows'),
    ]

    operations = [
    ]
