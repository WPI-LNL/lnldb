"""
The charge kinds, equipment types and rules a new install starts with. They are edited in the admin and on analytics'
pages afterwards.

The rules are the spreadsheet prototype's, in its order, except the ones that name a real event or client: those are
loaded from a private file by ``manage.py load_analytics_choices``. Each rule's note says what sort of line it is for.
"""
from decimal import Decimal

from django.db import migrations

#: ``(name, order, pass_through, takes_equipment_type, purpose)``
KINDS = [
    ('Rented in', 10, True, True, 'rented-in'),
    ('Rental transport', 20, True, True, ''),
    ('LNL rental fee', 30, False, False, 'rental-fee'),
    ('LNL gear rented out', 40, False, True, 'gear-out'),
    ('Fee or surcharge', 50, False, False, ''),
    ('Discount or credit', 60, False, False, ''),
    ('Content (film rights and media)', 70, True, False, ''),
    ('Other charge', 80, False, False, 'fallback'),
]

#: ``(name, purpose)``, in order.
TYPES = [
    ('Video wall', ''), ('Staging', ''), ('Projector and screen', ''), ('Lighting', ''),
    ('Wireless mics and IEMs', ''), ('Sound and backline', ''), ('Rigging, truss and drape', ''),
    ('Video switching', ''), ('Power and cable', ''), ('Tents', ''), ('Captioning (a service)', ''), ('Computer', ''),
    ('Production package (per day)', ''), ('Transport', ''), ('Mixed package', 'mixed'), ('Other', 'fallback'),
]
#: ``(priority, field, pattern, applies_to, max_value, kind, equipment type, collect, note)``. Kinds first, read in
#: order until one matches; then equipment types: a rule that isn't a word decides outright, and the words are gathered.
RULES = [
    (10, 'item', r'rental (fee|surcharge)', 'any', None, 'LNL rental fee', None, False,
     "LNL's own fee on hired gear, typed as a line before the fee was worked out for you"),
    (20, 'item', '', 'any', Decimal('-0.01'), 'Discount or credit', None, False, "Any line below zero"),
    (30, 'item', r'equipment usage|technical production period', 'any', None, 'LNL gear rented out', None, False,
     "LNL's gear charged by the day to another group"),
    (40, 'item', r'rights|blu-ray|swank', 'any', None, 'Content (film rights and media)', None, False,
     "Showing rights and discs for a film"),
    (50, 'item', r'transport|transit|shipping', 'any', None, 'Rental transport', None, False,
     "Getting hired gear to campus and back"),
    (60, 'item', '', 'rental', None, 'Rented in', None, False, "Every rental line is hired-in gear"),
    (70, 'item', r'rental|backline|caption|media player|tents', 'any', None, 'Rented in', None, False,
     "Hired gear typed as a one-off charge, before rental lines existed"),
    (80, 'item', r'surcharge|fee|late', 'any', None, 'Fee or surcharge', None, False, "Late booking and other fees"),

    (110, 'item', r'transport|transit|shipping', 'any', None, None, 'Transport', False, "A truck or shipping"),
    (120, 'item', r'caption', 'any', None, None, 'Captioning (a service)', False, "Live captioning, hired as a service"),
    (130, 'item', r'equipment usage|technical production period|daily pricing', 'any', None, None,
     'Production package (per day)', False, "A whole production charged by the day"),
    (140, 'item', r'backline', 'any', None, None, 'Sound and backline', False, "Band gear"),
    (150, 'item', r'touch screen', 'any', None, None, 'Lighting', False, "A lighting console's touch screen"),
    (160, 'item', r'^(?=.*(rigging|truss))(?=.*for .*light)', 'any', None, None, 'Rigging, truss and drape', False,
     "Truss hired to hang the lights from"),
    (170, 'item', r'macbook', 'any', None, None, 'Computer', False, "A laptop to run playback"),

    (210, 'item', r'video wall|media player', 'any', None, None, 'Video wall', True, "LED walls and their players"),
    (220, 'item', r'stage|staging|runway', 'any', None, None, 'Staging', True, "Stage decks and runways"),
    (230, 'item', r'projector|screen|lasor', 'any', None, None, 'Projector and screen', True, "Projectors and screens"),
    (240, 'item', r'light|lustr|gio|source 4|fader wing|moving spot|uplight|cmd_key|dmx|touch screen', 'any', None,
     None, 'Lighting', True, "Fixtures, consoles and their parts"),
    (250, 'item', r'iem|ulx|wireless|headset mic|microphone|antenna', 'any', None, None, 'Wireless mics and IEMs',
     True, "Radio mics and in-ear monitors"),
    (260, 'item', r'speaker|line array|sound|console|mixing|dm3|kw122|cable package|backline|ddj|usb di|xlr|mic stand|'
                  r'clear-com', 'any', None, None, 'Sound and backline', True, "Speakers, desks and their cable"),
    (270, 'item', r'rigging|truss|drape|curtain', 'any', None, None, 'Rigging, truss and drape', True,
     "Truss, motors, drape"),
    (280, 'item', r'switcher', 'any', None, None, 'Video switching', True, "Video switchers"),
    (290, 'item', r'power|edison|powercon', 'any', None, None, 'Power and cable', True, "Distribution and cable"),
    (300, 'item', r'tent', 'any', None, None, 'Tents', True, "Tents"),
]


def seed(apps, schema_editor):
    ChargeKind = apps.get_model('analytics', 'ChargeKind')
    EquipmentType = apps.get_model('analytics', 'EquipmentType')
    ClassificationRule = apps.get_model('analytics', 'ClassificationRule')
    for name, order, pass_through, takes, purpose in KINDS:
        ChargeKind.objects.get_or_create(name=name, defaults={
            'order': order, 'pass_through': pass_through, 'takes_equipment_type': takes, 'purpose': purpose})
    for index, (name, purpose) in enumerate(TYPES):
        EquipmentType.objects.get_or_create(name=name, defaults={'order': (index + 1) * 10, 'purpose': purpose})
    lighting = EquipmentType.objects.get(name='Lighting')
    lighting.goes_with.add(EquipmentType.objects.get(name='Power and cable'))
    if ClassificationRule.objects.exists():
        return
    for priority, field, pattern, applies_to, max_value, kind, kind_type, collect, note in RULES:
        ClassificationRule.objects.create(
            priority=priority, match_on=field, pattern=pattern, applies_to=applies_to, max_value=max_value,
            kind=ChargeKind.objects.get(name=kind) if kind else None,
            equipment_type=EquipmentType.objects.get(name=kind_type) if kind_type else None,
            collect=collect, notes=note)


def unseed(apps, schema_editor):
    """Take back what nothing uses. A kind or type a line was classified as stays."""
    ClassificationRule = apps.get_model('analytics', 'ClassificationRule')
    ClassificationRule.objects.filter(priority__in=[row[0] for row in RULES], lines__isnull=True).delete()
    apps.get_model('analytics', 'EquipmentType').objects.filter(
        name__in=[row[0] for row in TYPES], lines__isnull=True, splits__isnull=True, rules__isnull=True).delete()
    apps.get_model('analytics', 'ChargeKind').objects.filter(
        name__in=[row[0] for row in KINDS], lines__isnull=True, rules__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [('analytics', '0003_charges')]

    operations = [migrations.RunPython(seed, unseed)]
