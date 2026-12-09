"""
Run ``manage.py dumpdata`` with two fixes for polymorphic models (events):
every row is read as stored, and many-to-many links to them are written as
plain ids. The first is explained where it is applied, below; the second,
here.

Why: Django serializes a many-to-many field by iterating the related manager.
For a link to events that manager is polymorphic, so it loads each event's real
subclass, and the event manager's built-in ``select_related`` then clashes with
the deferred loading Django asks for:

    FieldError: Field Event.lighting cannot be both deferred and traversed
    using select_related at the same time.

It first showed up on a production copy whose ``events_multibilling_events``
was not empty. Only the id is written for such a link anyway (events have no
natural key), so reading the ids straight from the link table changes nothing
in the output.

Run it from the folder of the code whose models match the data, with that
code's virtualenv, passing dumpdata's usual arguments:

    python <lnldb>/tools/devdata/dumpdata_polymorphic.py --natural-foreign \
        --natural-primary --exclude contenttypes ... -o prod.json
"""
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lnldb.settings')

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.core.serializers import python as python_serializer  # noqa: E402
from polymorphic.models import PolymorphicModel  # noqa: E402
from polymorphic.query import PolymorphicQuerySet  # noqa: E402

original_handle_m2m_field = python_serializer.Serializer.handle_m2m_field


def handle_m2m_field(self, obj, field):
    """ Plain ids for an auto-created link to a polymorphic model; Django's own code otherwise. """
    related = field.remote_field.model
    through = field.remote_field.through
    if not (issubclass(related, PolymorphicModel) and through._meta.auto_created):
        return original_handle_m2m_field(self, obj, field)
    source = field.m2m_field_name()
    target = field.m2m_reverse_field_name()
    self._current[field.name] = list(
        through.objects.filter(**{source: obj.pk})
        .order_by('pk').values_list(target, flat=True))


python_serializer.Serializer.handle_m2m_field = handle_m2m_field


# The second fix. dumpdata reads each model through its manager, and on events
# every manager (the base manager too, so --all does not help) is polymorphic:
# it hands back each row as its subclass, which serializes under the subclass's
# label with the subclass's fields. The export then has no events.baseevent
# rows at all (no names, dates or locations) and every events.event and
# events.event2019 row twice. With polymorphism off, each model's rows are read
# as stored, which is exactly what a copy needs.
original_queryset_init = PolymorphicQuerySet.__init__


def queryset_init(self, *args, **kwargs):
    original_queryset_init(self, *args, **kwargs)
    self.polymorphic_disabled = True


PolymorphicQuerySet.__init__ = queryset_init

if __name__ == '__main__':
    call_command('dumpdata', *sys.argv[1:])
