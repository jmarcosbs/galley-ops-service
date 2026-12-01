from django.db import migrations, models
from django.db.models import F


def mark_existing_bar_dispatches(apps, schema_editor):
    OrderDispatch = apps.get_model("orders", "OrderDispatch")
    OrderDispatch.objects.update(bar_enqueued=F("kitchen_enqueued"))


class Migration(migrations.Migration):
    dependencies = [("orders", "0024_ticketclosedraft")]

    operations = [
        migrations.RenameField(
            model_name="orderdispatch",
            old_name="printing_enqueued",
            new_name="kitchen_enqueued",
        ),
        migrations.AddField(
            model_name="orderdispatch",
            name="bar_enqueued",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(mark_existing_bar_dispatches, migrations.RunPython.noop),
    ]
