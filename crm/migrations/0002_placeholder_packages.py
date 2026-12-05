from django.db import migrations

PLACEHOLDERS = [
    ("Starter Course (placeholder)", "Rename and price this in Team & packages.", 0),
    ("Pro Course + Coaching (placeholder)", "Rename and price this in Team & packages.", 1),
    ("Done-With-You Package (placeholder)", "Rename and price this in Team & packages.", 2),
]


def add(apps, schema_editor):
    Package = apps.get_model("crm", "Package")
    if not Package.objects.exists():
        for name, desc, order in PLACEHOLDERS:
            Package.objects.create(name=name, description=desc, sort_order=order)


class Migration(migrations.Migration):
    dependencies = [("crm", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
