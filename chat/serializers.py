from rest_framework import serializers

from .models import Conversation, Message


class ConversationSerializer(serializers.ModelSerializer):
    other_username = serializers.SerializerMethodField()
    item_name = serializers.CharField(source="item.name", read_only=True, default=None)
    last_message = serializers.CharField(read_only=True, allow_null=True)
    last_activity_at = serializers.DateTimeField(read_only=True)
    unread_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Conversation
        fields = (
            "id", "other_username", "item_name", "last_message",
            "last_activity_at", "unread_count",
        )

    def get_other_username(self, conversation):
        user = self.context["request"].user
        if conversation.participant_1_id == user.pk:
            return conversation.participant_2.username
        return conversation.participant_1.username


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ("id", "sender", "text", "created_at", "deleted_for_everyone")
        read_only_fields = ("id", "sender", "created_at", "deleted_for_everyone")
        extra_kwargs = {
            "text": {
                "error_messages": {
                    "blank": "Tulis pesan terlebih dahulu.",
                    "required": "Tulis pesan terlebih dahulu.",
                    "max_length": "Pesan maksimal {max_length} karakter.",
                },
            },
        }

    def to_representation(self, instance):
        result = super().to_representation(instance)
        if instance.deleted_for_everyone:
            result["text"] = ""
        return result
