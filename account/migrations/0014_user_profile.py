from django.db import migrations, models


def fill_profiles(apps, schema_editor):
    # Same mapping as account.profiles.profile_for_legacy, inlined so the migration
    # does not depend on code that may change later.
    User = apps.get_model("account", "User")
    User.objects.filter(admin_type="Super Admin").update(profile="admin")
    User.objects.filter(admin_type="Admin").update(profile="professor")
    User.objects.filter(admin_type="Regular User", copy_paste_enabled=False).update(profile="student")
    User.objects.filter(admin_type="Regular User", copy_paste_enabled=True).update(profile="competitor")


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0013_user_copy_paste_enabled"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="profile",
            field=models.TextField(default="competitor"),
        ),
        migrations.RunPython(fill_profiles, migrations.RunPython.noop),
    ]
