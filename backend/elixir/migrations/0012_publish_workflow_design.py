from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('elixir', '0011_resource_request_context')]

    operations = [
        migrations.AddField(
            model_name='workflowdesign',
            name='published',
            field=models.BooleanField(db_index=True, default=False),
        ),
    ]
