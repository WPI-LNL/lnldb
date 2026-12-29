"""devdata's shared laptops (``data/devdata.py``), with invented passwords."""
from devices.models import Laptop


def make(made):
    for number in (1, 2):
        Laptop.objects.get_or_create(name='Sample Laptop %d' % number, defaults={
            'description': 'An invented laptop.', 'user_password': 'sample-user-%d' % number,
            'admin_password': 'sample-admin-%d' % number})
