from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('problem', '0015_problem_group'),
    ]

    operations = [
        migrations.AddField(
            model_name='problem',
            name='points_reward',
            field=models.IntegerField(default=0),
        ),
    ]
