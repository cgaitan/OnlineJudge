"""
Points per group (PTS-1 rework), hints (PTS-2) and the professor's redemptions. Written by hand.
Rows written by the PTS-1 prototype keep group NULL and count for no group.
"""
import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ('group', '0001_initial'),
        ('problem', '0017_problem_buyable_cases'),
        ('points', '0001_initial'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='pointtransaction',
            name='points_one_first_accepted',
        ),
        migrations.AddField(
            model_name='pointtransaction',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='point_transactions', to='group.group'),
        ),
        migrations.AddField(
            model_name='pointtransaction',
            name='test_case_name',
            field=models.TextField(null=True),
        ),
        migrations.AddField(
            model_name='pointtransaction',
            name='actor_id',
            field=models.IntegerField(null=True),
        ),
        migrations.AddField(
            model_name='pointtransaction',
            name='note',
            field=models.TextField(default=''),
        ),
        migrations.AddConstraint(
            model_name='pointtransaction',
            constraint=models.UniqueConstraint(condition=Q(('reason', 'first_accepted')),
                                               fields=('user', 'problem_id', 'group', 'reason'),
                                               name='points_one_first_accepted_per_group'),
        ),
        migrations.AddConstraint(
            model_name='pointtransaction',
            constraint=models.UniqueConstraint(condition=Q(('reason', 'test_case_unlock')),
                                               fields=('user', 'problem_id', 'test_case_name'),
                                               name='points_one_unlock_per_case'),
        ),
        migrations.CreateModel(
            name='GroupPointRule',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('difficulty', models.TextField()),
                ('points', models.IntegerField()),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name='point_rules', to='group.group')),
            ],
            options={
                'db_table': 'points_group_rule',
                'unique_together': {('group', 'difficulty')},
            },
        ),
        migrations.CreateModel(
            name='GroupProblem',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('points_override', models.IntegerField(blank=True, null=True)),
                ('create_time', models.DateTimeField(auto_now_add=True)),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name='practice_problems', to='group.group')),
                ('problem', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name='practice_groups', to='problem.problem')),
            ],
            options={
                'db_table': 'points_group_problem',
                'unique_together': {('group', 'problem')},
            },
        ),
    ]
