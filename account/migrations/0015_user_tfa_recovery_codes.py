from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0014_user_profile"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="tfa_recovery_codes",
            field=models.JSONField(default=list),
        ),
    ]
