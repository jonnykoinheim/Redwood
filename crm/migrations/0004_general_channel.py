from django.db import migrations


def add(apps, schema_editor):
    Conversation = apps.get_model("crm", "Conversation")
    if not Conversation.objects.filter(kind="channel").exists():
        Conversation.objects.create(kind="channel", name="general", description="Whole-team chat. Everyone can read and post here.")


class Migration(migrations.Migration):
    dependencies = [("crm", "0003_team_chat")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
