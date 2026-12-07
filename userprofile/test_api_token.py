from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient


class TokenAuthTests(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user("tokuser", "tok@example.com", "Pass12345!")

    def _login(self):
        return APIClient().post(
            "/api/auth/login/",
            {"username": "tokuser", "password": "Pass12345!"},
            format="json",
        )

    def test_login_returns_token(self):
        res = self._login()
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["token"])

    def test_token_authenticates_without_cookie(self):
        token = self._login().json()["token"]
        res = APIClient().get(
            "/api/profile/me/", HTTP_AUTHORIZATION=f"Token {token}"
        )
        self.assertEqual(res.status_code, 200)

    def test_invalid_token_is_401(self):
        res = APIClient().get(
            "/api/profile/me/", HTTP_AUTHORIZATION="Token salah"
        )
        self.assertEqual(res.status_code, 401)

    def test_logout_deletes_token(self):
        token = self._login().json()["token"]
        header = {"HTTP_AUTHORIZATION": f"Token {token}"}
        APIClient().post("/api/auth/logout/", **header)
        res = APIClient().get("/api/profile/me/", **header)
        self.assertEqual(res.status_code, 401)