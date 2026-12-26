"""Admin for the letters: a list of those whose words officers change, each leading to its page on the site."""
from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from helpers.admin import ReadOnlyAdmin

from .letters import KINDS
from .models import Letter


@admin.register(Letter)
class LetterAdmin(ReadOnlyAdmin):
    """The letters, to find here and change on their own page, which previews one and keeps its old wordings."""
    list_display = ('letter', 'subject', 'changed', 'changed_by')
    list_display_links = None
    list_select_related = ('changed_by',)
    search_fields = ('key', 'subject', 'body')
    ordering = ('key',)

    @admin.display(description='Letter', ordering='key')
    def letter(self, letter):
        kind = KINDS.get(letter.key)
        return format_html('<a href="{}">{}</a>', reverse('emails:letter-edit', args=[letter.key]), kind.label) \
            if kind else letter.key
