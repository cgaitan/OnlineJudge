"""
Contest operations (roadmap OPS-2): team mode, and rank rows that belong to a team.
Written by hand (no Python on the Windows host). Rank rows keep one row per student
(user, team NULL) and get one row per team in team mode (team set, user NULL).
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('team', '0001_initial'),
        ('contest', '0011_activities'),
    ]

    operations = [
        migrations.AddField(
            model_name='contest',
            name='team_mode',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='acmcontestrank',
            name='user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='oicontestrank',
            name='user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='acmcontestrank',
            name='team',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to='team.team'),
        ),
        migrations.AddField(
            model_name='oicontestrank',
            name='team',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to='team.team'),
        ),
        migrations.AlterUniqueTogether(
            name='acmcontestrank',
            unique_together=set(),
        ),
        migrations.AlterUniqueTogether(
            name='oicontestrank',
            unique_together=set(),
        ),
        migrations.AddConstraint(
            model_name='acmcontestrank',
            constraint=models.UniqueConstraint(condition=models.Q(team__isnull=True), fields=('user', 'contest'),
                                               name='acm_rank_user_contest'),
        ),
        migrations.AddConstraint(
            model_name='acmcontestrank',
            constraint=models.UniqueConstraint(condition=models.Q(team__isnull=False), fields=('team', 'contest'),
                                               name='acm_rank_team_contest'),
        ),
        migrations.AddConstraint(
            model_name='oicontestrank',
            constraint=models.UniqueConstraint(condition=models.Q(team__isnull=True), fields=('user', 'contest'),
                                               name='oi_rank_user_contest'),
        ),
        migrations.AddConstraint(
            model_name='oicontestrank',
            constraint=models.UniqueConstraint(condition=models.Q(team__isnull=False), fields=('team', 'contest'),
                                               name='oi_rank_team_contest'),
        ),
    ]
