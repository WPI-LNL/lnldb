"""
The service colors go (the maintainer, 2026-12-28): nothing has drawn with them since the service-mix chart moved to
analytics, which has colors of its own. Reversing brings the table back empty.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0033_drop_service_color_permissions'),
    ]

    operations = [
        migrations.DeleteModel(
            name='ServiceColor',
        ),
    ]
