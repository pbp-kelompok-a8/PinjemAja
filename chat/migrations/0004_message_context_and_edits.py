import django.db.models.deletion
from django.db import migrations, models


def preserve_item_context(apps, schema_editor):
    Conversation = apps.get_model("chat", "Conversation")
    Message = apps.get_model("chat", "Message")
    for room in Conversation.objects.using(schema_editor.connection.alias).filter(
        item__isnull=False,
    ).select_related("item").iterator():
        first = Message.objects.using(schema_editor.connection.alias).filter(
            conversation_id=room.pk, deleted_for_everyone=False,
        ).order_by("created_at", "pk").first()
        if first is not None:
            first.context_item = {
                "id": str(room.item_id), "name": room.item.name,
                "price": int(room.item.price), "owner_id": room.item.owner_id,
                "image_url": None,
            }
            first.save(update_fields=["context_item"])


class Migration(migrations.Migration):
    dependencies = [("chat", "0003_message_deleted_for_everyone")]
    operations = [
        migrations.AddField(
            model_name="message", name="edited_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="message", name="context_item",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name="conversation", name="item",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="conversations", to="item.item",
            ),
        ),
        migrations.RunPython(preserve_item_context, migrations.RunPython.noop),
    ]

