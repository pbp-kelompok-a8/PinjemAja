from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APITestCase

ME = "/api/profile/me/"
DELETE = "/api/profile/delete/"
PASSWORD = "RahasiaKuat123"
LOGIN = "/api/auth/login/"

class ProfileApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            "tester", "tester@mail.com", PASSWORD
        )

    def _login(self):
        self.client.force_login(self.user)

    # ---------- akses ----------
    def test_me_requires_login(self):
        res = self.client.get(ME)
        self.assertEqual(res.status_code, 401)
        self.assertFalse(res.json()["status"])
        self.assertNotIn("detail", res.json())

    def test_me_returns_own_profile(self):
        self._login()
        res = self.client.get(ME)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["profile"]["username"], "tester")

    # ---------- profil publik ----------
    def test_public_profile_hides_private_fields(self):
        p = self.user.profile
        p.phone_number = "081234567890"
        p.street_address = "Jl. Rahasia 1"
        p.payment_provider = "BCA"
        p.payment_number = "1234567890"
        p.payment_holder = "Tester Satu"
        p.save()

        res = self.client.get(f"/api/profile/{self.user.id}/")
        self.assertEqual(res.status_code, 200)
        data = res.json()["profile"]
        for key in ("email", "phone_number", "street_address",
                    "payment_provider", "payment_number", "payment_holder"):
            self.assertNotIn(key, data)

    def test_public_profile_inactive_user_404(self):
        self.user.is_active = False
        self.user.save()
        res = self.client.get(f"/api/profile/{self.user.id}/")
        self.assertEqual(res.status_code, 404)

    # ---------- validasi pembayaran ----------
    def test_payment_incomplete_rejected(self):
        self._login()
        res = self.client.patch(ME, {"payment_provider": "BCA"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_ewallet_requires_phone_format(self):
        self._login()
        res = self.client.patch(ME, {
            "payment_provider": "OVO",
            "payment_number": "123",
            "payment_holder": "Tester Satu",
        }, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("payment_number", res.json()["errors"])

    def test_valid_payment_saved(self):
        self._login()
        res = self.client.patch(ME, {
            "payment_provider": "BCA",
            "payment_number": "1234567890",
            "payment_holder": "Tester Satu",
        }, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["profile"]["has_payment_info"])

    def test_duplicate_email_rejected(self):
        User.objects.create_user("other", "other@mail.com", PASSWORD)
        self._login()
        res = self.client.patch(ME, {"email": "other@mail.com"}, format="json")
        self.assertEqual(res.status_code, 400)

    # ---------- avatar ----------
    def test_delete_avatar_when_none_is_ok(self):
        self._login()
        res = self.client.delete("/api/profile/avatar/")
        self.assertEqual(res.status_code, 200)

    # ---------- hapus akun ----------
    def test_delete_requires_login(self):
        res = self.client.post(DELETE, {"password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 401)

    def test_delete_wrong_password(self):
        self._login()
        res = self.client.post(DELETE, {"password": "salah"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_delete_non_string_password_is_400_not_500(self):
        self._login()
        res = self.client.post(DELETE, {"password": [1, 2]}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_delete_invalid_permanent_rejected(self):
        self._login()
        res = self.client.post(
            DELETE, {"password": PASSWORD, "permanent": "tru"}, format="json"
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("permanent", res.json()["errors"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_soft_delete_deactivates(self):
        self._login()
        res = self.client.post(
            DELETE, {"password": PASSWORD, "permanent": False}, format="json"
        )
        self.assertEqual(res.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_permanent_delete_removes_user(self):
        self._login()
        res = self.client.post(
            DELETE, {"password": PASSWORD, "permanent": True}, format="json"
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())

    # ---------- format error global & throttle ----------
    def test_not_found_uses_standard_format(self):
        res = self.client.get("/api/profile/999999/")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json(), {"status": False, "message": "Data tidak ditemukan."})

    def test_method_not_allowed_uses_standard_format(self):
        res = self.client.get(LOGIN)
        self.assertEqual(res.status_code, 405)
        self.assertFalse(res.json()["status"])

    def test_login_is_throttled_per_username(self):
        bad = {"username": "tester", "password": "salah"}
        for _ in range(10):
            self.assertEqual(self.client.post(LOGIN, bad, format="json").status_code, 401)
        res = self.client.post(LOGIN, bad, format="json")
        self.assertEqual(res.status_code, 429)
        self.assertFalse(res.json()["status"])
        self.assertIn("retry_after", res.json())
        # username lain tidak ikut terkunci
        other = self.client.post(LOGIN, {"username": "lain", "password": "x"}, format="json")
        self.assertEqual(other.status_code, 401)

    def test_other_client_cannot_lock_username(self):
        bad = {"username": "tester", "password": "salah"}
        for _ in range(10):
            self.client.post(LOGIN, bad, format="json", REMOTE_ADDR="1.1.1.1")
        res = self.client.post(LOGIN, bad, format="json", REMOTE_ADDR="1.1.1.1")
        self.assertEqual(res.status_code, 429)

        ok = self.client.post(
            LOGIN,
            {"username": "tester", "password": PASSWORD},
            format="json",
            REMOTE_ADDR="2.2.2.2",
        )
        self.assertEqual(ok.status_code, 200)