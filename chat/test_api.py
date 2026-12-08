from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from item.models import Item

from .models import Conversation, Message


class ChatApiTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.borrower = users.objects.create_user(username="api_borrower", password="ChatTestPass123")
        self.owner = users.objects.create_user(username="api_owner")
        self.outsider = users.objects.create_user(username="api_outsider")
        self.item = Item.objects.create(
            name="Kamera", description="Kamera untuk dipinjam", owner=self.owner, price=10000,
        )
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.borrower)
        self.inbox_url = reverse("chat_api:conversations")
        self.start_url = reverse("chat_api:start", args=[self.item.pk])

    def test_session_chat_round_trip_with_website_data(self):
        self.client.logout()
        login = self.client.post("/api/auth/login/", {
            "username": "api_borrower", "password": "ChatTestPass123",
        })
        self.assertEqual(login.status_code, 200, login.data)

        first = self.client.post(self.start_url)
        self.assertEqual(first.status_code, 201, first.data)
        thread = first.data["conversation"]
        self.assertEqual(first.data["conversation_id"], thread["id"])
        self.assertEqual(thread["context_item"]["name"], "Kamera")
        self.assertEqual(thread["other_username"], self.owner.username)
        self.assertIsNone(thread["last_message"])

        second = self.client.post(self.start_url)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["conversation"]["id"], thread["id"])
        self.assertEqual(Conversation.objects.count(), 1)

        messages_url = reverse("chat_api:messages", args=[thread["id"]])
        sent = self.client.post(messages_url, {"text": "  Halo 📷  ", "sender": self.outsider.pk}, format="json")
        self.assertEqual(sent.status_code, 201, sent.data)
        message = sent.data["chat_message"]
        self.assertEqual(message["sender"], self.borrower.pk)
        self.assertEqual(message["text"], "Halo 📷")

        detail_url = reverse("chat_api:message_detail", args=[message["id"]])
        edited = self.client.patch(detail_url, {"text": "Kamera masih tersedia?"}, format="json")
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(Message.objects.get(pk=message["id"]).text, "Kamera masih tersedia?")

        self.client.force_login(self.owner)
        preview = self.client.get(self.inbox_url).data["conversations"][0]
        self.assertEqual(preview["last_message"], "Kamera masih tersedia?")
        self.assertEqual(preview["unread_count"], 1)
        self.assertEqual(preview["other_username"], self.borrower.username)
        self.assertEqual(self.client.get(messages_url).data["messages"], [edited.data["chat_message"]])
        self.assertTrue(Message.objects.get(pk=message["id"]).is_read)
        self.assertEqual(self.client.get(self.inbox_url).data["conversations"][0]["unread_count"], 0)

        self.client.force_login(self.borrower)
        deleted = self.client.delete(detail_url)
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.data["chat_message"]["deleted_for_everyone"])
        self.assertEqual(deleted.data["chat_message"]["text"], "")
        self.client.force_login(self.owner)
        self.assertTrue(self.client.get(messages_url).data["messages"][0]["deleted_for_everyone"])
        self.assertEqual(self.client.get(self.inbox_url).data["conversations"][0]["last_message"], "Pesan telah dihapus")

    def test_private_conversations_validation_and_message_ownership(self):
        conversation = Conversation.objects.create(
            item=self.item, participant_1=self.owner, participant_2=self.borrower,
        )
        message = Message.objects.create(conversation=conversation, sender=self.borrower, text="Pesan lama")
        messages_url = reverse("chat_api:messages", args=[conversation.pk])
        detail_url = reverse("chat_api:message_detail", args=[message.pk])
        self.assertEqual(self.client.post(self.start_url).data["conversation"]["id"], conversation.pk)
        for body in ({}, {"text": "    "}, {"text": "a" * 2001}):
            with self.subTest(body_length=len(body.get("text", ""))):
                for response in (
                    self.client.post(messages_url, body, format="json"),
                    self.client.patch(detail_url, body, format="json"),
                ):
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(set(response.data["errors"]), {"text"})
                    self.assertIsInstance(response.data["errors"]["text"], list)

        message.hidden_for.add(self.owner)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.start_url).status_code, 403)
        self.assertEqual(self.client.get(messages_url).data["messages"], [])
        self.assertIsNone(self.client.get(self.inbox_url).data["conversations"][0]["last_message"])
        self.assertEqual(self.client.delete(detail_url).status_code, 404)

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.inbox_url).data["conversations"], [])
        self.assertEqual(self.client.get(messages_url).status_code, 404)
        self.assertEqual(self.client.post(messages_url, {"text": "Halo"}, format="json").status_code, 404)
        self.assertEqual(self.client.patch(detail_url, {"text": "Halo"}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(detail_url).status_code, 404)
        self.client.logout()
        response = self.client.get(self.inbox_url)
        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(response.data["status"])
        self.assertEqual(response.data["code"], "not_authenticated")
        self.assertIn("Masuk kembali", response.data["message"])

    def test_profile_and_item_chat_share_history_and_keep_item_context(self):
        item_room = self.client.post(self.start_url).data
        room_id = item_room["conversation_id"]
        messages_url = reverse("chat_api:messages", args=[room_id])
        sent = self.client.post(messages_url, {
            "text": "Untuk kamera", "item_id": str(self.item.pk),
        }, format="json")
        self.assertEqual(sent.status_code, 201, sent.data)
        self.assertEqual(sent.data["chat_message"]["context_item"]["name"], "Kamera")
        profile_url = reverse("chat_api:start_for_user", args=[self.owner.pk])
        opened = self.client.post(profile_url)
        self.assertEqual(opened.status_code, 200)
        self.assertEqual(opened.data["conversation_id"], room_id)
        self.assertEqual(opened.data["conversation"]["other_user_id"], self.owner.pk)
        self.assertNotIn("context_item", opened.data["conversation"])
        self.client.post(messages_url, {"text": "Halo dari profil"}, format="json")
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual([m["text"] for m in self.client.get(messages_url).data["messages"]],
                         ["Untuk kamera", "Halo dari profil"])

        self.client.force_login(self.owner)
        reopened = self.client.post(reverse("chat_api:start_for_user", args=[self.borrower.pk]))
        self.assertEqual(reopened.data["conversation_id"], room_id)
        self.assertEqual(self.client.get(self.inbox_url).data["conversations"][0]["unread_count"], 2)
        self.assertEqual(len(self.client.get(messages_url).data["messages"]), 2)
        self.assertEqual(self.client.get(self.inbox_url).data["conversations"][0]["unread_count"], 0)

    def test_legacy_rooms_are_grouped_per_person_and_hidden_messages_stay_private(self):
        room = Conversation.objects.create(
            participant_1=self.owner, participant_2=self.borrower, item=self.item,
        )
        other_room = Conversation.objects.create(
            participant_1=self.borrower, participant_2=self.owner,
        )
        first = Message.objects.create(conversation=room, sender=self.owner, text="Barang")
        Message.objects.create(conversation=other_room, sender=self.owner, text="Umum")
        outsider_room = Conversation.objects.create(
            participant_1=self.borrower, participant_2=self.outsider,
        )
        Message.objects.create(conversation=outsider_room, sender=self.outsider, text="Orang lain")
        inbox = self.client.get(self.inbox_url).data["conversations"]
        self.assertEqual(len(inbox), 2)
        owner_room = next(row for row in inbox if row["other_user_id"] == self.owner.pk)
        self.assertEqual(owner_room["unread_count"], 2)
        self.assertEqual(owner_room["last_message"], "Umum")
        self.assertEqual(self.client.post(self.start_url).data["conversation_id"], room.pk)

        hide = reverse("chat_api:message_hide", args=[first.pk])
        # Recipients cannot delete or hide another person's message.
        self.assertEqual(self.client.post(hide).status_code, 404)
        message_url = reverse("chat_api:messages", args=[other_room.pk])
        self.assertEqual(len(self.client.get(message_url).data["messages"]), 2)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(hide).status_code, 200)
        self.assertEqual(self.client.post(hide).status_code, 200)
        visible = self.client.get(message_url).data["messages"]
        self.assertEqual([m["text"] for m in visible], ["Umum"])
        self.client.force_login(self.borrower)
        self.assertEqual(len(self.client.get(message_url).data["messages"]), 2)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.post(hide).status_code, 404)
        self.assertEqual(self.client.get(message_url).status_code, 404)

    def test_edit_timestamp_context_validation_and_history_after_item_deletion(self):
        room_id = self.client.post(self.start_url).data["conversation_id"]
        messages_url = reverse("chat_api:messages", args=[room_id])
        for bad_id in ("bad-uuid", str(self.item.pk)):
            if bad_id != "bad-uuid":
                self.item.owner = self.outsider
                self.item.save(update_fields=["owner"])
            response = self.client.post(messages_url, {"text": "Halo", "item_id": bad_id}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.item.owner = self.owner
        self.item.save(update_fields=["owner"])
        sent = self.client.post(messages_url, {
            "text": "Halo", "item_id": str(self.item.pk),
            "edited_at": "2000-01-01T00:00:00Z", "context_item": {"name": "Palsu"},
        }, format="json").data["chat_message"]
        self.assertIsNone(sent["edited_at"])
        detail = reverse("chat_api:message_detail", args=[sent["id"]])
        edited = self.client.patch(detail, {"text": "Halo baru"}, format="json")
        self.assertIsNotNone(edited.data["chat_message"]["edited_at"])
        self.assertEqual(edited.data["chat_message"]["context_item"]["name"], "Kamera")
        self.item.delete()
        self.assertTrue(Conversation.objects.filter(pk=room_id).exists())
        self.assertEqual(self.client.get(messages_url).data["messages"][0]["context_item"]["name"], "Kamera")

    def test_profile_chat_requires_login_and_an_active_other_user(self):
        profile_url = reverse("chat_api:start_for_user", args=[self.owner.pk])
        self_url = reverse("chat_api:start_for_user", args=[self.borrower.pk])
        forbidden = self.client.post(self_url)
        self.assertEqual(forbidden.status_code, 403)
        self.assertNotEqual(forbidden.data.get("code"), "not_authenticated")

        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.assertEqual(self.client.post(profile_url).status_code, 404)
        self.client.logout()
        self.assertIn(self.client.post(profile_url).status_code, (401, 403))
        self.assertFalse(Conversation.objects.exists())
