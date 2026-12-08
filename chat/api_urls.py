from django.urls import path

from .api_views import (
    ConversationList, ConversationMessages, ConversationStart, ConversationStartForUser, MessageDetail, MessageHide,
)

app_name = "chat_api"

urlpatterns = [
    path("conversations/", ConversationList.as_view(), name="conversations"),
    path("start/<uuid:item_id>/", ConversationStart.as_view(), name="start"),
    path("start/user/<int:user_id>/", ConversationStartForUser.as_view(), name="start_for_user"),
    path("conversations/<int:pk>/messages/", ConversationMessages.as_view(), name="messages"),
    path("messages/<int:pk>/hide/", MessageHide.as_view(), name="message_hide"),
    path("messages/<int:pk>/", MessageDetail.as_view(), name="message_detail"),
]
