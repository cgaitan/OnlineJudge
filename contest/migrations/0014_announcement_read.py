"""
Activity announcements: one read mark per user (the red dot in the activity menu).
Written by hand (no Python on the Windows host).
"""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('contest', '0013_failed_case_and_freeze'),
    ]

    operations = [
        migrations.CreateModel(
            name='ContestAnnouncementRead',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('read_time', models.DateTimeField(auto_now_add=True)),
                ('announcement', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                   related_name='reads', to='contest.ContestAnnouncement')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name='announcement_reads', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'contest_announcement_read',
                'unique_together': {('announcement', 'user')},
            },
        ),
    ]
