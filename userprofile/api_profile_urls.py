from django.urls import path
from . import api_views

app_name = "userprofile_profile_api"

urlpatterns = [
    path("me/", api_views.api_profile_me, name="me"),
    path("avatar/", api_views.api_profile_avatar_delete, name="avatar_delete"),
    path("delete/", api_views.api_account_delete, name="account_delete"),
    path("<int:user_id>/", api_views.api_profile_public, name="public"),
]