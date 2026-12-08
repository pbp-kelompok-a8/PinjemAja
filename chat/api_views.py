from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Case, CharField, Count, IntegerField, Min, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce, Substr
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from item.serializers import ItemListSerializer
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
    rooms = user_conversations(user).annotate(
        other_id=Case(
            When(participant_1=user, then="participant_2_id"),
            default="participant_1_id",
            output_field=IntegerField(),
        ),
    )
    canonical = rooms.order_by().values("other_id").annotate(first=Min("pk")).values("first")
    visible = Message.objects.filter(
        Q(conversation__participant_1_id=OuterRef("participant_1_id"),
          conversation__participant_2_id=OuterRef("participant_2_id"))
        | Q(conversation__participant_1_id=OuterRef("participant_2_id"),
            conversation__participant_2_id=OuterRef("participant_1_id")),
    ).exclude(hidden_for=user)
    latest = visible.order_by("-created_at", "-pk").annotate(
        preview=Case(
            When(deleted_for_everyone=True, then=Value("Pesan telah dihapus")),
            default=Substr("text", 1, 120),
            output_field=CharField(),
        ),
    )
    unread = visible.filter(is_read=False, deleted_for_everyone=False).exclude(sender=user)
    unread = unread.order_by().annotate(group=Value(1)).values("group").annotate(total=Count("pk"))
    return (
        rooms.filter(pk__in=Subquery(canonical))
        .select_related("item", "participant_1", "participant_2")
        .annotate(
            last_message=Subquery(latest.values("preview")[:1]),
            last_activity_at=Coalesce(Subquery(latest.values("created_at")[:1]), "created_at"),
            unread_count=Coalesce(Subquery(unread.values("total")[:1], output_field=IntegerField()), 0),
        ).order_by("-last_activity_at", "-pk")
    )


def shared_messages(conversation, user):
    return Message.objects.filter(
        conversation__in=pair_conversations(conversation.participant_1_id, conversation.participant_2_id),
    ).exclude(hidden_for=user).select_related("conversation")


def open_pair(request, other_id, item=None):
    # Both entry points lock participants in a stable order before choosing the shared room.
    participants = list(
        get_user_model().objects.select_for_update()
        .filter(pk__in=(request.user.pk, other_id), is_active=True)
        .order_by("pk").values_list("pk", flat=True)
    )
    if len(participants) != 2:
        raise NotFound("Profil tidak ditemukan atau akun sudah tidak aktif.")
    first, second = participants
    room = pair_conversations(first, second).order_by("pk").first()
    created = room is None
    if created:
        room = Conversation.objects.create(participant_1_id=first, participant_2_id=second)
    response = opened_conversation(request, room, created)
    if item is not None:
        response.data["conversation"]["context_item"] = ItemListSerializer(
            item, context={"request": request},
        ).data
    return response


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

        return open_pair(request, item.owner_id, item)


class ConversationStartForUser(ChatAPIView):
    @transaction.atomic
    def post(self, request, user_id):
        if request.user.pk == user_id:
            raise PermissionDenied("Kamu tidak bisa chat dengan diri sendiri.")
        return open_pair(request, user_id)


class ConversationMessages(ChatAPIView):
    def get(self, request, pk):
        conversation = get_object_or_404(user_conversations(request.user), pk=pk)
        visible = shared_messages(conversation, request.user)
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
        context_item = {}
        item_id = request.data.get("item_id")
        if item_id:
            try:
                item = get_object_or_404(Item, pk=UUID(str(item_id)))
            except (ValueError, TypeError) as exc:
                raise ValidationError({"item_id": ["Barang tidak valid."]}) from exc
            if item.owner_id not in (conversation.participant_1_id, conversation.participant_2_id):
                raise ValidationError({"item_id": ["Barang bukan milik peserta percakapan."]})
            context_item = ItemListSerializer(item, context={"request": request}).data
        serializer.save(conversation=conversation, sender=request.user, context_item=context_item)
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
        serializer.save(edited_at=timezone.now())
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


class MessageHide(ChatAPIView):
    @transaction.atomic
    def post(self, request, pk):
        message = get_object_or_404(
            Message.objects.filter(conversation__in=user_conversations(request.user), sender=request.user), pk=pk,
        )
        message.hidden_for.add(request.user)
        return success("Pesan dihapus untuk saya.", message_id=message.pk)
