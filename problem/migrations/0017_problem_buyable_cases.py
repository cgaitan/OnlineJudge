"""
PTS-2 hints: the per-group points table replaces the per-problem reward (PTS-1, migration 0016),
and a problem lists its buyable test cases with their prices. Written by hand.
"""
import django.contrib.postgres.fields.jsonb
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('problem', '0016_problem_points_reward'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='problem',
            name='points_reward',
        ),
        migrations.AddField(
            model_name='problem',
            name='buyable_cases',
            field=django.contrib.postgres.fields.jsonb.JSONField(default=dict),
        ),
    ]
