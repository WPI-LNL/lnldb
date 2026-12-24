"""The kinds of charge, equipment types and rules a new install starts with. They are edited in the admin afterwards.

The rules go by words any club would use. None names an event or a client.
"""
from django.db import migrations

#: ``(name, is gear, what the site uses it for)``, in order.
KINDS = (
    ('Hired in', True, 'hired'),
    ('Rental transport', True, ''),
    ("LNL's rental fee", False, 'rental-fee'),
    ("LNL's gear rented out", True, 'own-gear'),
    ('Fee or surcharge', False, ''),
    ('Discount or credit', False, ''),
    ('Film rights', False, ''),
    ('Not placed', False, 'unknown'),
)
#: ``(name, what the site uses it for)``, in order.
TYPES = (
    ('Video wall', ''),
    ('Staging', ''),
    ('Projector and screen', ''),
    ('Lighting', ''),
    ('Wireless mics and IEMs', ''),
    ('Sound and backline', ''),
    ('Rigging, truss and drape', ''),
    ('Video switching', ''),
    ('Power and cable', ''),
    ('Tents', ''),
    ('Captioning', ''),
    ('Computer', ''),
    ('Production by the day', ''),
    ('Transport', ''),
    ('Mixed package', 'mixed'),
    ('Not placed', 'unknown'),
)
#: ``(order, name has, only on, only below zero, kind, equipment type, one word of several, note)``. The kinds first,
#: then the types that decide alone, then the words that are gathered.
RULES = (
    (10, 'rental (fee|surcharge)', '', False, "LNL's rental fee", None, False,
     "LNL's own fee on hired gear, typed as a line before the fee was worked out for you"),
    (20, '', '', True, 'Discount or credit', None, False,
     'Any line below zero'),
    (30, 'equipment usage|technical production period', '', False, "LNL's gear rented out", None, False,
     "LNL's gear charged by the day to another group"),
    (40, 'rights|blu-ray|swank', '', False, 'Film rights', None, False,
     'Showing rights and discs for a film'),
    (50, 'transport|transit|shipping', '', False, 'Rental transport', None, False,
     'Getting hired gear to campus and back'),
    (60, '', 'rental', False, 'Hired in', None, False,
     'Every rental line is hired-in gear'),
    (70, 'rental|backline|caption|media player|tents', '', False, 'Hired in', None, False,
     'Hired gear typed as a one-off charge, before rental lines existed'),
    (80, 'surcharge|fee|late', '', False, 'Fee or surcharge', None, False,
     'Late booking and other fees'),
    (110, 'transport|transit|shipping', '', False, None, 'Transport', False,
     'A truck or shipping'),
    (120, 'caption', '', False, None, 'Captioning', False,
     'Live captioning, hired as a service'),
    (130, 'equipment usage|technical production period|daily pricing', '', False, None, 'Production by the day', False,
     'A whole production charged by the day'),
    (140, 'backline', '', False, None, 'Sound and backline', False,
     'Band gear'),
    (150, 'touch screen', '', False, None, 'Lighting', False,
     "A lighting console's touch screen"),
    (160, '^(?=.*(rigging|truss))(?=.*for .*light)', '', False, None, 'Rigging, truss and drape', False,
     'Truss hired to hang the lights from'),
    (170, 'macbook', '', False, None, 'Computer', False,
     'A laptop to run playback'),
    (210, 'video wall|media player', '', False, None, 'Video wall', True,
     'LED walls and their players'),
    (220, 'stage|staging|runway', '', False, None, 'Staging', True,
     'Stage decks and runways'),
    (230, 'projector|screen|lasor', '', False, None, 'Projector and screen', True,
     'Projectors and screens'),
    (240, 'light|lustr|gio|source 4|fader wing|moving spot|uplight|cmd_key|dmx|touch screen', '', False, None, 'Lighting', True,
     'Fixtures, consoles and their parts'),
    (250, 'iem|ulx|wireless|headset mic|microphone|antenna', '', False, None, 'Wireless mics and IEMs', True,
     'Radio mics and in-ear monitors'),
    (260, 'speaker|line array|sound|console|mixing|dm3|kw122|cable package|backline|ddj|usb di|xlr|mic stand|clear-com', '', False, None, 'Sound and backline', True,
     'Speakers, desks and their cable'),
    (270, 'rigging|truss|drape|curtain', '', False, None, 'Rigging, truss and drape', True,
     'Truss, motors, drape'),
    (280, 'switcher', '', False, None, 'Video switching', True,
     'Video switchers'),
    (290, 'power|edison|powercon', '', False, None, 'Power and cable', True,
     'Distribution and cable'),
    (300, 'tent', '', False, None, 'Tents', True,
     'Tents'),
)


def seed(apps, schema_editor):
    ChargeKind, EquipmentType, ChargeRule = (apps.get_model('analytics', name)
                                             for name in ('ChargeKind', 'EquipmentType', 'ChargeRule'))
    kinds, types = {}, {}
    for index, (name, gear, purpose) in enumerate(KINDS, 1):
        kinds[name], _ = ChargeKind.objects.get_or_create(name=name, defaults={
            'order': index * 10, 'takes_equipment': gear, 'purpose': purpose})
    for index, (name, purpose) in enumerate(TYPES, 1):
        types[name], _ = EquipmentType.objects.get_or_create(name=name, defaults={'order': index * 10,
                                                                                  'purpose': purpose})
    types['Lighting'].goes_with.add(types['Power and cable'])
    if ChargeRule.objects.exists():
        return
    for order, pattern, source, credit, kind, equipment, is_word, notes in RULES:
        ChargeRule.objects.create(order=order, pattern=pattern, source=source, credit=credit, kind=kinds.get(kind),
                                  equipment=types.get(equipment), is_word=is_word, notes=notes)


class Migration(migrations.Migration):
    # Rolling back needs nothing taken out: the tables go with 0004.

    dependencies = [('analytics', '0004_charges')]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
