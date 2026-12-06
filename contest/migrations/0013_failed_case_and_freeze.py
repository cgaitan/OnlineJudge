"""
Task 0011: failed test case shown for ACM problems (per activity) and board freeze
(``freeze_minutes`` before the end). Written by hand (no Python on the Windows host).
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('contest', '0012_ops_teams_and_ranks'),
    ]

    operations = [
        migrations.AddField(
            model_name='contest',
            name='show_failed_case',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='contest',
            name='freeze_minutes',
            field=models.IntegerField(blank=True, null=True),
        ),
    ]
