"""Reads each film's typed format across to a Projection service: a gauge (16mm, 35 mm) to the service of that gauge,
anything else (DCP, Blu-ray, digital) to the Projection service that isn't a gauge. Back, each film gets its service's
name as text."""
import re

from django.db import migrations

GAUGE = re.compile(r'(\d+)\s?mm', re.I)


def to_services(apps, schema_editor):
    Film, Service = apps.get_model('projection', 'Film'), apps.get_model('events', 'Service')
    offered = list(Service.objects.filter(category__is_projection=True, enabled_event2019=True).order_by('pk'))
    gauges = {GAUGE.fullmatch(s.longname.strip()).group(1): s for s in offered if GAUGE.fullmatch(s.longname.strip())}
    other = next((s for s in offered if not GAUGE.fullmatch(s.longname.strip())), None)
    for film in Film.objects.exclude(format_text=''):
        gauge = GAUGE.search(film.format_text)
        film.format = gauges.get(gauge.group(1)) if gauge else other
        film.save(update_fields=['format'])


def to_text(apps, schema_editor):
    Film = apps.get_model('projection', 'Film')
    for film in Film.objects.filter(format__isnull=False).select_related('format'):
        film.format_text = film.format.longname[:32]
        film.save(update_fields=['format_text'])


class Migration(migrations.Migration):

    dependencies = [
        ('projection', '0011_film_format_service'),
    ]

    operations = [
        migrations.RunPython(to_services, to_text),
    ]
