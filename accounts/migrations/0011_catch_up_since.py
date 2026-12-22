from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0010_seen_gmail_labels"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="catch_up_since",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
