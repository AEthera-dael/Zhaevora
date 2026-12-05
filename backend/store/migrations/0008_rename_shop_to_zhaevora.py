from django.db import migrations, models


def rename_default_shop(apps, schema_editor):
    ShopSettings = apps.get_model("store", "ShopSettings")
    ShopSettings.objects.filter(pk=1, name="Scentfolio").update(name="Zhaevora")


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0007_alter_product_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="shopsettings",
            name="name",
            field=models.CharField(default="Zhaevora", max_length=80),
        ),
        migrations.RunPython(rename_default_shop, migrations.RunPython.noop),
    ]
