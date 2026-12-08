from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Case, CharField, Count, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce, Substr
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from item.models import Item

from .models import Conversation, Message
from .serializers import ConversationSerializer, MessageSerializer


def user_conversations(user):
    return Conversation.objects.filter(Q(participant_1=user) | Q(participant_2=user))


def pair_conversations(first_id, second_id):
    return Conversation.objects.filter(
        Q(participant_1_id=first_id, participant_2_id=second_id)
        | Q(participant_1_id=second_id, participant_2_id=first_id)
    )


def inbox_conversations(user):
    visible = Message.objects.filter(conversation_id=OuterRef("pk")).exclude(hidden_for=user)
    latest = visible.order_by("-created_at", "-pk").annotate(
        preview=Case(
            When(deleted_for_everyone=True, then=Value("Pesan telah dihapus")),
            default=Substr("text", 1, 120),
            output_field=CharField(),
        ),
    )
    unread = (
        visible.filter(is_read=False, deleted_for_everyone=False)
        .exclude(sender=user).order_by().values("conversation_id")
        .annotate(total=Count("pk")).values("total")
    )
    return (
        user_conversations(user).select_related("item", "participant_1", "participant_2")
        .annotate(
            last_message=Subquery(latest.values("preview")[:1]),
            last_activity_at=Coalesce(Subquery(latest.values("created_at")[:1]), "created_at"),
            unread_count=Coalesce(Subquery(unread, output_field=IntegerField()), 0),
        )
        .order_by("-last_activity_at", "-pk")
    )


def success(message, *, status_code=status.HTTP_200_OK, **data):
    return Response({"status": True, "message": message, **data}, status=status_code)


def opened_conversation(request, conversation, created):
    data = ConversationSerializer(
        inbox_conversations(request.user).get(pk=conversation.pk),
        context={"request": request},
    ).data
    return success(
        "Percakapan dibuka.",
        conversation_id=conversation.pk,
        conversation=data,
        status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


class ChatAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        data = response.data
        # Keep the global handler's JSON envelope when available.
        if not (isinstance(data, dict) and data.get("status") is False and "message" in data):
            detail = data.get("detail") if isinstance(data, dict) else None
            response.data = {
                "status": False,
                "message": str(detail) if detail else "Periksa kembali isi permintaan.",
            }
            if response.status_code == status.HTTP_400_BAD_REQUEST and not detail:
                response.data["errors"] = data

        if isinstance(exc, (NotAuthenticated, AuthenticationFailed)):
            response.data["code"] = "not_authenticated"
            response.data["message"] = "Sesi berakhir. Masuk kembali untuk membuka chat."
        elif isinstance(exc, (NotFound, PermissionDenied)) and isinstance(exc.detail, str):
            response.data["message"] = str(exc.detail)
        elif isinstance(exc, Http404):
            response.data["message"] = "Percakapan, barang, atau pesan tidak ditemukan."
        return response


class ConversationList(ChatAPIView):
    def get(self, request):
        serializer = ConversationSerializer(
            inbox_conversations(request.user), many=True, context={"request": request},
        )
        return success("Percakapan dimuat.", conversations=serializer.data)


class ConversationStart(ChatAPIView):
    @transaction.atomic
    def post(self, request, item_id):
        item = get_object_or_404(Item, pk=item_id)
        if item.owner_id == request.user.pk:
            raise PermissionDenied("Kamu tidak bisa chat dengan diri sendiri.")

        conversation = (
            pair_conversations(request.user.pk, item.owner_id)
            .filter(item=item)
            .order_by("pk").first()
        )
        created = False
        if conversation is None:
            conversation, created = Conversation.objects.get_or_create(
                item=item, participant_1=request.user, participant_2_id=item.owner_id,
            )

        return opened_conversation(request, conversation, created)


class ConversationStartForUser(ChatAPIView):
    @transaction.atomic
    def post(self, request, user_id):
        if request.user.pk == user_id:
            raise PermissionDenied("Kamu tidak bisa chat dengan diri sendiri.")

        # Lock both users in the same order so simultaneous starts from either side reuse the room.
        participants = list(
            get_user_model().objects.select_for_update()
            .filter(pk__in=(request.user.pk, user_id), is_active=True)
            .order_by("pk").values_list("pk", flat=True)
        )
        if len(participants) != 2:
            raise NotFound("Profil tidak ditemukan atau akun sudah tidak aktif.")

        first_id, second_id = participants
        existing = (
            pair_conversations(first_id, second_id)
            .filter(item__isnull=True)
            .order_by("pk").first()
        )
        if existing is not None:
            return opened_conversation(request, existing, created=False)

        conversation = Conversation.objects.create(
            participant_1_id=first_id, participant_2_id=second_id,
        )
        return opened_conversation(request, conversation, created=True)


class ConversationMessages(ChatAPIView):
    def get(self, request, pk):
        conversation = get_object_or_404(user_conversations(request.user), pk=pk)
        visible = conversation.messages.exclude(hidden_for=request.user)
        messages = list(visible)
        unread_ids = [
            message.pk for message in messages
            if not message.is_read and not message.deleted_for_everyone
            and message.sender_id != request.user.pk
        ]
        if unread_ids:
            visible.filter(pk__in=unread_ids, is_read=False).update(is_read=True)
        return success("Pesan dimuat.", messages=MessageSerializer(messages, many=True).data)

    def post(self, request, pk):
        conversation = get_object_or_404(user_conversations(request.user), pk=pk)
        serializer = MessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(conversation=conversation, sender=request.user)
        return success("Pesan dikirim.", status_code=status.HTTP_201_CREATED, chat_message=serializer.data)


class MessageDetail(ChatAPIView):
    def own_message(self, user, pk):
        return get_object_or_404(
            Message.objects.select_for_update().filter(
                conversation__in=user_conversations(user),
                sender=user,
                deleted_for_everyone=False,
            ).exclude(hidden_for=user),
            pk=pk,
        )

    @transaction.atomic
    def put(self, request, pk):
        message = self.own_message(request.user, pk)
        serializer = MessageSerializer(message, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success("Pesan diperbarui.", chat_message=serializer.data)

    def patch(self, request, pk):
        # Pesan hanya punya satu field yang dapat diedit.
        return self.put(request, pk)

    @transaction.atomic
    def delete(self, request, pk):
        message = self.own_message(request.user, pk)
        message.text = ""
        message.deleted_for_everyone = True
        message.save(update_fields=["text", "deleted_for_everyone"])
        return success("Pesan dihapus.", chat_message=MessageSerializer(message).data)
