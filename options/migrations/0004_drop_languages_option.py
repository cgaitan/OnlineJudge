from django.db import migrations


class Migration(migrations.Migration):
    """
    Programming languages are no longer stored as a system option: SysOptions.languages
    reads judge/languages.py directly. Drop the stale copy saved on first start.
    """

    dependencies = [
        ("options", "0003_migrate_languages_options"),
    ]

    operations = [
        migrations.RunSQL("DELETE FROM options_sysoptions WHERE key = 'languages';", migrations.RunSQL.noop),
    ]
