"""Comments on django-reversion revisions, so an object's history says what happened."""
import reversion

def changed_labels(form):
    """The fields a bound form changed, by the words people see on the form."""
    return [str(form[name].label) for name in form.changed_data]


def make_changes_string(form):
    """"Fields changed: Name, Starts" for a bound form, or None."""
    if not form:
        return None
    return "Fields changed: " + ", ".join(changed_labels(form)) if form.changed_data else ""

def set_revision_comment(comment, form):
    """Set the comment on the revision being saved, with the changed fields after it. The history page shows it."""
    changes_string = make_changes_string(form)
    if changes_string:
        reversion.set_comment(comment + " - " + changes_string)
    else:
        reversion.set_comment(comment)
