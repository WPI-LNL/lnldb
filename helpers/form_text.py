"""Help lines shown under form fields (Markdown and @ links)."""
from crispy_forms.layout import HTML

markdown_at_msgs = HTML(
    '<div class="form-text"><i class="bi bi-chevron-up" aria-hidden="true"></i>'
    ' This field supports <a href="https://daringfireball.net/projects/markdown/basics">Markdown</a>'
    ' and Twitter style @username @eventid linking</div>')
