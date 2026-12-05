from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("username", models.TextField(null=True)),
                ("kind", models.TextField(db_index=True)),
                ("ip", models.TextField(null=True)),
                ("user_agent", models.TextField(default="")),
                ("data", models.JSONField(default=dict)),
                ("create_time", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("user", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                           to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "audit_event",
                "ordering": ("-create_time",),
            },
        ),
    ]
