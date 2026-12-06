"""
Clarifications: no public answers (the answer goes only to the asker) and read marks for
the asker and for the admins. Written by hand (no Python on the Windows host).
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('clarification', '0001_initial'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='clarification',
            name='is_public',
        ),
        migrations.AddField(
            model_name='clarification',
            name='author_read',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='clarification',
            name='admin_read',
            field=models.BooleanField(default=False),
        ),
    ]
