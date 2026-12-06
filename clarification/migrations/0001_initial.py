"""
Clarifications (roadmap OPS-1). Written by hand (no Python on the Windows host).
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('contest', '0012_ops_teams_and_ranks'),
        ('problem', '0015_problem_group'),
    ]

    operations = [
        migrations.CreateModel(
            name='Clarification',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('question', models.TextField()),
                ('answer', models.TextField(default='')),
                ('is_public', models.BooleanField(default=False)),
                ('create_time', models.DateTimeField(auto_now_add=True)),
                ('answer_time', models.DateTimeField(blank=True, null=True)),
                ('update_time', models.DateTimeField(auto_now=True, db_index=True)),
                ('answered_by', models.ForeignKey(blank=True, null=True,
                                                  on_delete=django.db.models.deletion.SET_NULL,
                                                  related_name='clarification_answers',
                                                  to=settings.AUTH_USER_MODEL)),
                ('author', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name='clarification_questions',
                                             to=settings.AUTH_USER_MODEL)),
                ('contest', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name='clarifications', to='contest.contest')),
                ('problem', models.ForeignKey(blank=True, null=True,
                                              on_delete=django.db.models.deletion.CASCADE,
                                              related_name='clarifications', to='problem.problem')),
            ],
            options={
                'db_table': 'clarification',
                'ordering': ('create_time',),
            },
        ),
    ]
