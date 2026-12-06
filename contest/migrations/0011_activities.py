"""
Activities (roadmap ACT-1, ACT-2, ACT-5, ACT-6): kind, participant groups, shuffle and
the per-student codes. Written by hand (no Python on the Windows host); only the new
fields are here, the older drift in this app is not touched.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import utils.models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('group', '0001_initial'),
        ('contest', '0010_auto_20190326_0201'),
    ]

    operations = [
        migrations.AddField(
            model_name='contest',
            name='kind',
            field=models.TextField(default='contest'),
        ),
        migrations.AddField(
            model_name='contest',
            name='shuffle_problems',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='contest',
            name='participant_groups',
            field=models.ManyToManyField(blank=True, related_name='activities', to='group.Group'),
        ),
        migrations.CreateModel(
            name='ActivityParticipant',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('access_code_hash', models.TextField(default='')),
                ('result_code_hashes', utils.models.JSONField(default=list)),
                ('printed_at', models.DateTimeField(null=True)),
                ('contest', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name='participants', to='contest.Contest')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name='activity_participations', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'activity_participant',
                'unique_together': {('contest', 'user')},
            },
        ),
    ]
